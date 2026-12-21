# derived_attributes.py
"""
Attributs dérivés : calculés APRÈS l'extraction de l'étape 2 (boucle V3 de 2_2),
en combinant des colonnes déjà présentes dans step2_features.

Convention
----------
Dans attributs_info, un attribut dérivé a how_<territoire> = "derived".
La boucle V3 le saute ; la section « Attributs dérivés » de 2_2 appelle la
fonction enregistrée sous son nom dans DERIVED_ATTRIBUTES.

Signature d'une fonction dérivée :
    f(features: pd.DataFrame, ctx: dict) -> pd.DataFrame
- features : step2_features (une ligne par segment, colonne 'segment_id')
- ctx      : contexte fourni par le notebook (colname(), vitesse par segment…)
- retour   : DataFrame aligné sur features.index, colonnes à ajouter
             (la première colonne est la valeur de l'attribut dérivé)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from config import OPERATION_CRS

# ============================================================================
# Traversées
# ============================================================================
# Classes de vitesse : bornes droites incluses
SPEED_BINS   = [-np.inf, 10, 30, 50, np.inf]
SPEED_LABELS = ["no_car", "slow_cars", "normal", "intense"]

# Besoin de traversées par classe (0 = aucun besoin, 1 = besoin maximal)
BESOIN_BY_CLASS = {"no_car": 0.0, "slow_cars": 0.3, "normal": 0.7, "intense": 1.0}

# Attributs de comptage (lignes de attributs_info, how = count_rectangle)
CROSSING_COUNT_ATTR = "n_traversees"
CROSSING_SIGNAL_COUNT_ATTR = "n_traversees_feux"


# ============================================================================
# Coupures (vélo) : paramètres
# Méthode détaillée : attribut_coupure.md (racine du dépôt)
# ============================================================================
# Couche de hiérarchie routière (relative à config.INPUT_ROOT), champ de classe et conversion
COUPURE_HIERARCHIE_FILE = "network_agreg/AGGLO_HIERARCHIE_ROUTE.gpkg"
COUPURE_CLASS_FIELD = "classe"
COUPURE_CLASS_MAP = {"primaire": 1, "secondaire": 2, "tertiaire": 3}   # autoroute, bretelle, vide -> ignorés
COUPURE_HORS_HIERARCHIE = 4        # classe du cycliste sans route colinéaire (path, footway...)
COUPURE_MAX_ECART = 3              # écart maximal possible : 4 - 1
COUPURE_HALF_WIDTH_M = 10.0        # demi-largeur du rectangle (défaut si buffer_size vide dans l'Excel)
COUPURE_EXTEND_M = 10.0            # prolongement du segment à chaque bout (défaut si extend_m vide dans l'Excel)
COUPURE_COLINEAR_MIN = 0.8         # |cos| >= seuil : candidat « route du cycliste » ; < seuil : coupure possible
COUPURE_MIN_PIECE_M = 2.0          # morceaux de route plus courts ignorés (coins de rectangle, orientation instable)
COUPURE_N_SCALE = 2.0              # f(n_eff) = 1 / (1 + n_eff / COUPURE_N_SCALE)
# Poids des branches : poids d'une branche de croisement dans n_eff,
# selon (classe du cycliste, classe de la route croisée). 1 primaire, 2 secondaire, 3 tertiaire, 4 hors hiérarchie.
#   sous la diagonale (route croisée plus intense, écart > 0) : 1 (comme avant le 25.11)
#   diagonale (même classe) : croisement d'égal à égal, plus fort pour les grands axes
#   au-dessus (route croisée moins intense) : petit poids, un carrefour reste un carrefour
# Mettre la diagonale et le dessus à 0 redonne le calcul du 24.11 (seules les coupures par une route plus intense).
COUPURE_POIDS_BRANCHE = {
    #  croisée :  1     2     3
    1: {1: 0.50, 2: 0.30, 3: 0.15},   # cycliste sur une primaire
    2: {1: 1.00, 2: 0.35, 3: 0.15},   # cycliste sur une secondaire
    3: {1: 1.00, 2: 1.00, 3: 0.20},   # cycliste sur une tertiaire
    4: {1: 1.00, 2: 1.00, 3: 1.00},   # cycliste hors hiérarchie
}
COUPURE_GIRATOIRE_ATTR = "giratoire"   # segments avec giratoire_<buffer> > 0 -> coupure = NaN
COUPURE_CRS = OPERATION_CRS   # depuis config.py


# Tunnels et feux
# Tunnels : un segment vélo dans un tunnel OSM (highway=* + tunnel=yes) ne croise
#   aucune route -> intensité 0. Un segment est « en tunnel » si au moins
#   COUPURE_TUNNEL_MIN_SHARE de sa longueur est à moins de COUPURE_TUNNEL_BUFFER_M
#   du tunnel ET s'il est orienté comme lui (angle <= COUPURE_TUNNEL_MAX_ANGLE),
#   pour écarter les rues qui passent au-dessus.
# Feux : pour chaque branche de croisement, point de croisement = point du morceau de
#   route le plus proche du segment vélo. Un nœud OSM avec feux (highway=traffic_signals,
#   crossing=traffic_signals ou crossing:signals=yes) à moins de COUPURE_FEU_RAYON_M
#   d'un de ces points -> intensité × COUPURE_FEU_FACTEUR (une seule fois par segment).
# L'extrait OSM lu est run.osm_path("network") ; les caches vont dans run.cache_dir.
COUPURE_OUVRAGES_CACHE = "osm_ouvrages_ponts_tunnels.parquet"  # partagé avec la pente (1_1)
COUPURE_FEUX_CACHE = "osm_feux.parquet"
COUPURE_TUNNEL_VALUES = {"yes"}
COUPURE_TUNNEL_BUFFER_M = 1.5
COUPURE_TUNNEL_MIN_SHARE = 0.5
COUPURE_TUNNEL_MAX_ANGLE = 15.0
COUPURE_TUNNEL_TANGENT_M = 2.0   # demi-longueur de la tangente du tunnel pour mesurer l'angle
COUPURE_FEU_RAYON_M = 10.0
COUPURE_FEU_FACTEUR = 0.75


# ============================================================================
# Traversées : fonctions
# ============================================================================


def speed_class(speed_kph) -> pd.Series:
    """Classe de vitesse (catégorielle) ; vitesse manquante -> NaN."""
    return pd.cut(pd.Series(speed_kph), bins=SPEED_BINS, labels=SPEED_LABELS, right=True)


# Score traversées : c'est ici que se règle la logique du score
def compute_crossing_score(vitesse_classe, n_traversees, n_traversees_feux,
                           besoin_by_class=BESOIN_BY_CLASS):
    """
    score = 1 - besoin × (1 - offre)

    besoin : selon la classe de vitesse (besoin_by_class)
    offre  :
      - no_car, slow_cars : 1 dès qu'il y a une traversée, sinon 0 (pas de bonus feux)
      - normal, intense   : 1 si au moins une traversée à feux,
                            0.5 si traversée(s) sans feux uniquement,
                            0 si aucune traversée
    Classe inconnue (vitesse manquante) -> NaN.
    """
    cls = pd.Series(vitesse_classe).astype("object")
    n = pd.Series(n_traversees, index=cls.index)
    n_sig = pd.Series(n_traversees_feux, index=cls.index)

    besoin = cls.map(besoin_by_class).astype(float)

    has_any = n > 0
    has_sig = n_sig > 0
    car_heavy = cls.isin(["normal", "intense"])

    offre = np.where(
        car_heavy,
        np.where(has_sig, 1.0, np.where(has_any, 0.5, 0.0)),
        np.where(has_any, 1.0, 0.0),
    )
    offre = pd.Series(offre, index=cls.index).where(besoin.notna())

    score = 1 - besoin * (1 - offre)
    return besoin, offre, score


def crossing_score_table(speed_kph, n_traversees, n_traversees_feux,
                         besoin_by_class=BESOIN_BY_CLASS) -> pd.DataFrame:
    """Vitesse + comptages -> classe, besoin, offre, score (même index que speed_kph)."""
    speed = pd.Series(speed_kph)
    cls = speed_class(speed)
    cls.index = speed.index
    besoin, offre, score = compute_crossing_score(cls, n_traversees, n_traversees_feux, besoin_by_class)
    return pd.DataFrame({
        "vitesse_classe": cls.astype("object"),
        "besoin": besoin,
        "offre": offre,
        "score": score,
    }, index=speed.index)


def derive_traversees(features: pd.DataFrame, ctx: dict) -> pd.DataFrame:
    """
    Score traversées à partir des comptages de l'étape 2 et d'une vitesse par segment.

    ctx attendu :
      - colname(attr) -> nom de colonne step2 d'un attribut (ex. 'n_traversees_10')
      - segment_speed : pd.Series vitesse (km/h) indexée par segment_id
      - out_name      : nom de la colonne de score (ex. 'traversees_10')
    """
    n_col = ctx["colname"](CROSSING_COUNT_ATTR)
    sig_col = ctx["colname"](CROSSING_SIGNAL_COUNT_ATTR)
    missing = [c for c in (n_col, sig_col) if c not in features.columns]
    if missing:
        raise KeyError(f"Colonnes de comptage absentes de step2_features : {missing} "
                       f"(lignes {CROSSING_COUNT_ATTR} / {CROSSING_SIGNAL_COUNT_ATTR} calculées dans la boucle V3 ?)")

    speed = features["segment_id"].map(ctx["segment_speed"])
    tab = crossing_score_table(speed, features[n_col], features[sig_col])

    out_name = ctx["out_name"]
    return pd.DataFrame({
        out_name: tab["score"],                       # valeur de l'attribut (NaN si vitesse inconnue)
        f"{out_name}_offre": tab["offre"],
        f"{out_name}_besoin": tab["besoin"],
        f"{out_name}_vitesse_classe": tab["vitesse_classe"],
    }, index=features.index)


# ============================================================================
# Coupures (vélo) : fonctions
# ============================================================================


def _load_ouvrages_osm(run):
    """Ponts / tunnels OSM (même extraction et même cache que la pente en 1_1)."""
    import geopandas as gpd
    from lib.network_slope import load_osm_structures
    cache = run.cache_dir / COUPURE_OUVRAGES_CACHE
    if cache.exists():
        gdf = gpd.read_parquet(cache)
        print(f"  Ouvrages OSM (cache) : {len(gdf):,} ways")
        return gdf
    return load_osm_structures(str(run.osm_path("network")), str(cache))


def load_osm_signals(osm_path, cache_path=None, *, force=False, verbose=True):
    """Nœuds OSM avec feux : highway=traffic_signals, crossing=traffic_signals ou
    crossing:signals=yes. Lecture en streaming des seuls nœuds. Colonnes : osm_id,
    type_feu, geometry (EPSG:4326). Mis en cache (parquet) si cache_path est donné."""
    import os
    import xml.etree.ElementTree as ET
    import geopandas as gpd
    from shapely.geometry import Point
    if cache_path is not None and not force and os.path.exists(cache_path):
        gdf = gpd.read_parquet(cache_path)
        if verbose:
            print(f"  Feux OSM (cache) : {len(gdf):,} nœuds")
        return gdf
    recs, geoms = [], []
    context = ET.iterparse(osm_path, events=("start", "end"))
    _, root = next(context)
    for event, elem in context:
        if event == "start":
            if elem.tag == "way":
                break
            continue
        if elem.tag == "node":
            tags = {t.get("k"): t.get("v") for t in elem.findall("tag")}
            kinds = []
            if tags.get("highway") == "traffic_signals":
                kinds.append("highway=traffic_signals")
            if tags.get("crossing") == "traffic_signals":
                kinds.append("crossing=traffic_signals")
            if tags.get("crossing:signals") == "yes":
                kinds.append("crossing:signals=yes")
            if kinds:
                recs.append({"osm_id": int(elem.get("id")), "type_feu": ";".join(kinds)})
                geoms.append(Point(float(elem.get("lon")), float(elem.get("lat"))))
            root.clear()
    gdf = gpd.GeoDataFrame(recs, geometry=geoms, crs="EPSG:4326")
    if verbose:
        print(f"  Feux OSM extraits : {len(gdf):,} nœuds")
    if cache_path is not None:
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        gdf.to_parquet(cache_path)
        if verbose:
            print(f"  Cache écrit : {cache_path}")
    return gdf


def _segments_en_tunnel(seg_geoms, d_seg, tunnels):
    """Booléen par segment : au moins COUPURE_TUNNEL_MIN_SHARE de la longueur près d'un tunnel,
    orienté comme lui."""
    import shapely
    n = len(seg_geoms)
    out = np.zeros(n, dtype=bool)
    if len(tunnels) == 0:
        return out
    t_geoms = np.asarray(tunnels.geometry.values)
    i_seg, i_t = shapely.STRtree(t_geoms).query(seg_geoms, predicate="dwithin", distance=COUPURE_TUNNEL_BUFFER_M)
    if len(i_seg) == 0:
        return out
    # orientation : tangente du tunnel au droit du milieu du segment
    mid = shapely.line_interpolate_point(seg_geoms[i_seg], 0.5, normalized=True)
    tg = t_geoms[i_t]
    proj = shapely.line_locate_point(tg, mid)
    q0 = shapely.line_interpolate_point(tg, np.maximum(proj - COUPURE_TUNNEL_TANGENT_M, 0.0))
    q1 = shapely.line_interpolate_point(tg, np.minimum(proj + COUPURE_TUNNEL_TANGENT_M, shapely.length(tg)))
    v = shapely.get_coordinates(q1) - shapely.get_coordinates(q0)
    nv = np.linalg.norm(v, axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        cos = np.abs((v * d_seg[i_seg]).sum(axis=1)) / nv
    par = np.nan_to_num(cos, nan=0.0) >= np.cos(np.radians(COUPURE_TUNNEL_MAX_ANGLE))
    i_seg, i_t = i_seg[par], i_t[par]
    if len(i_seg) == 0:
        return out
    inside = shapely.length(shapely.intersection(seg_geoms[i_seg], shapely.buffer(t_geoms[i_t], COUPURE_TUNNEL_BUFFER_M)))
    share = pd.Series(inside).groupby(i_seg).sum()
    L = shapely.length(seg_geoms[share.index.to_numpy()])
    ok = share.to_numpy() >= COUPURE_TUNNEL_MIN_SHARE * L
    out[share.index.to_numpy()[ok]] = True
    return out


def compute_coupure_intensity(classe_cycliste, n_coupures, ecart_max,
                              max_ecart=COUPURE_MAX_ECART, n_scale=COUPURE_N_SCALE):
    """Intensité de coupure (attribut défavorable, inversé dans 3_1) :
    1 - (1 - écart_max / max_ecart) / (1 + n_eff / n_scale). 0 = aucune coupure.
    n_coupures = n_eff, somme pondérée des branches (COUPURE_POIDS_BRANCHE)."""
    good = (1 - np.asarray(ecart_max, dtype=float) / max_ecart) / (1 + np.asarray(n_coupures, dtype=float) / n_scale)
    return 1 - good


def derive_coupure(features: pd.DataFrame, ctx: dict) -> pd.DataFrame:
    """
    Coupures de l'itinéraire cyclable par des routes plus intenses (hiérarchie routière).

    Pour chaque segment vélo : rectangle (demi-largeur, segment prolongé aux deux bouts),
    morceaux de route découpés par le rectangle, colinéarité locale |cos θ| de chaque morceau.
      - route du cycliste : morceau le plus colinéaire parmi |cos| >= COUPURE_COLINEAR_MIN
        (égalité -> classe la plus intense) ; aucun -> hors hiérarchie (4)
      - branches de croisement : morceaux |cos| < COUPURE_COLINEAR_MIN, pondérés par
        COUPURE_POIDS_BRANCHE[classe cycliste][classe croisée] -> n_eff (25.11)
      - écart_max : branches de classe plus intense que celle du cycliste
      - intensité = 1 - (1 - écart_max / 3) / (1 + n_eff / 2)   (0 = aucune coupure)
    Segments avec giratoire à proximité (giratoire_<buffer> > 0) : intensité NaN.

    ctx attendu : colname(attr), out_name, row (ligne Excel), run (config.Run).
    """
    import geopandas as gpd
    import shapely
    from lib.feature_to_network import segment_rectangles

    row = ctx.get("row", {})
    def _num(key, default):
        v = row.get(key, np.nan) if hasattr(row, "get") else np.nan
        try:
            v = float(v)
        except (TypeError, ValueError):
            return default
        return default if np.isnan(v) else v
    run = ctx["run"]
    half_width = _num(run.col("buffer_size"), COUPURE_HALF_WIDTH_M)
    extend = _num(run.col("extend_m"), COUPURE_EXTEND_M)
    out_name = ctx["out_name"]

    # --- Segments vélo -------------------------------------------------------
    if not isinstance(features, gpd.GeoDataFrame) or features.geometry is None:
        raise TypeError("derive_coupure : features doit être un GeoDataFrame (step2_features avec géométrie)")
    seg = features.geometry.to_crs(COUPURE_CRS)
    seg_geoms = np.asarray(seg.values)
    n_seg = len(seg_geoms)
    rect = np.asarray(segment_rectangles(seg, half_width, extend).values)
    c0, c1 = shapely.get_point(seg_geoms, 0), shapely.get_point(seg_geoms, -1)
    d_seg = np.c_[shapely.get_x(c1) - shapely.get_x(c0), shapely.get_y(c1) - shapely.get_y(c0)]
    nrm = np.linalg.norm(d_seg, axis=1, keepdims=True)
    d_seg = np.divide(d_seg, nrm, out=np.full_like(d_seg, np.nan), where=nrm > 0)

    # --- Hiérarchie routière -------------------------------------------------
    path = run.input_path(COUPURE_HIERARCHIE_FILE)
    roads = gpd.read_file(path).to_crs(COUPURE_CRS)
    roads["classe_num"] = roads[COUPURE_CLASS_FIELD].map(COUPURE_CLASS_MAP)
    n_ignored = int(roads["classe_num"].isna().sum())
    roads = roads[roads["classe_num"].notna() & roads.geometry.notna()]
    roads = roads.set_geometry(shapely.force_2d(roads.geometry.values)).explode(index_parts=False, ignore_index=True)
    road_geoms = np.asarray(roads.geometry.values)
    road_cls = roads["classe_num"].to_numpy(dtype=float)
    print(f"  Hiérarchie routière : {len(roads):,} lignes retenues ({n_ignored:,} ignorées : autoroute, bretelle, sans classe)")

    # --- Morceaux de route dans les rectangles -------------------------------
    i_seg, i_road = shapely.STRtree(road_geoms).query(rect, predicate="intersects")
    pieces = shapely.intersection(rect[i_seg], road_geoms[i_road])
    parts, i_pair = shapely.get_parts(pieces, return_index=True)
    is_line = shapely.get_type_id(parts) == 1
    parts, i_pair = parts[is_line], i_pair[is_line]
    keep = shapely.length(parts) >= COUPURE_MIN_PIECE_M
    parts, i_pair = parts[keep], i_pair[keep]
    s_idx, cls = i_seg[i_pair], road_cls[i_road[i_pair]]

    p0, p1 = shapely.get_point(parts, 0), shapely.get_point(parts, -1)
    d_p = np.c_[shapely.get_x(p1) - shapely.get_x(p0), shapely.get_y(p1) - shapely.get_y(p0)]
    nrm = np.linalg.norm(d_p, axis=1, keepdims=True)
    d_p = np.divide(d_p, nrm, out=np.full_like(d_p, np.nan), where=nrm > 0)
    cos = np.abs((d_p * d_seg[s_idx]).sum(axis=1)).round(3)
    ok = ~np.isnan(cos)
    s_idx, cls, cos = s_idx[ok], cls[ok], cos[ok]
    piece_idx = np.flatnonzero(ok)                               # indice du morceau dans parts
    pdf = pd.DataFrame({"seg": s_idx, "cls": cls, "cos": cos, "piece": piece_idx})

    # --- Route du cycliste : plus colinéaire, puis plus intense ---------------
    cand = pdf[pdf["cos"] >= COUPURE_COLINEAR_MIN].sort_values(["seg", "cos", "cls"], ascending=[True, False, True])
    own = cand.drop_duplicates("seg").set_index("seg")
    classe_cyc = np.full(n_seg, float(COUPURE_HORS_HIERARCHIE))
    classe_cyc[own.index.to_numpy()] = own["cls"].to_numpy()
    cos_cyc = np.full(n_seg, np.nan)
    cos_cyc[own.index.to_numpy()] = own["cos"].to_numpy()

    # --- Croisements : toutes les branches non colinéaires, pondérées (25.11) --
    cross = pdf[pdf["cos"] < COUPURE_COLINEAR_MIN].copy()
    cut = cross.copy()
    own_cut = classe_cyc[cut["seg"].to_numpy()].astype(int)
    cut["w"] = [COUPURE_POIDS_BRANCHE.get(o, {}).get(int(k), 0.0) for o, k in zip(own_cut, cut["cls"].to_numpy())]
    cut = cut[cut["w"] > 0]
    n_branch = np.zeros(n_seg)
    n_eff = np.zeros(n_seg)
    if len(cut):
        gb = cut.groupby("seg")["w"]
        n_branch[gb.size().index.to_numpy()] = gb.size().to_numpy()
        n_eff[gb.sum().index.to_numpy()] = gb.sum().to_numpy()
    # écart : toutes les branches plus intenses que la route du cycliste, indépendamment des poids (inchangé)
    cut = cross[cross["cls"].to_numpy() < classe_cyc[cross["seg"].to_numpy()]]
    n_cut = np.zeros(n_seg)
    ecart = np.zeros(n_seg)
    if len(cut):
        g = cut.groupby("seg")["cls"]
        n_cut[g.size().index.to_numpy()] = g.size().to_numpy()
        mins = g.min()
        ecart[mins.index.to_numpy()] = classe_cyc[mins.index.to_numpy()] - mins.to_numpy()

    intensity = compute_coupure_intensity(classe_cyc, n_eff, ecart)

    # Segments sans géométrie exploitable
    bad = ~shapely.is_valid(seg_geoms) | shapely.is_empty(seg_geoms) | np.isnan(d_seg).any(axis=1)
    intensity[bad] = np.nan

    # --- Giratoires : déjà comptés par l'attribut giratoire -> NaN ------------
    n_gir = 0
    try:
        gcol = ctx["colname"](COUPURE_GIRATOIRE_ATTR)
    except KeyError:
        gcol = None
    if gcol and gcol in features.columns:
        gir = (pd.to_numeric(features[gcol], errors="coerce") > 0).to_numpy()
        intensity[gir] = np.nan
        n_gir = int(gir.sum())
    else:
        print(f"  ⚠️ colonne giratoire absente : pas de NaN près des giratoires")
    print(f"  {len(pdf):,} morceaux de route dans les rectangles | {n_gir:,} segments près d'un giratoire -> NaN")

    # Tunnels et feux
    intensity_sans_feu = intensity.copy()
    osm_path = str(run.osm_path("network"))

    # Feux : point de croisement de chaque branche = point du morceau le plus proche du segment
    feu = np.zeros(n_seg, dtype=bool)
    if len(cross):
        feux = load_osm_signals(osm_path, str(run.cache_dir / COUPURE_FEUX_CACHE))
        if len(feux):
            feux_geoms = np.asarray(feux.to_crs(COUPURE_CRS).geometry.values)
            cs = cross["seg"].to_numpy()
            near = shapely.shortest_line(parts[cross["piece"].to_numpy()], seg_geoms[cs])
            x_pts = shapely.get_point(near, 0)                    # point de croisement, sur la route croisée
            i_x, _ = shapely.STRtree(feux_geoms).query(x_pts, predicate="dwithin", distance=COUPURE_FEU_RAYON_M)
            feu[np.unique(cs[i_x])] = True
    intensity = np.where(feu, intensity * COUPURE_FEU_FACTEUR, intensity)

    # Tunnels : aucun croisement possible -> intensité 0 (prime sur le NaN giratoire)
    ouv = _load_ouvrages_osm(run)
    tunnels = ouv[(ouv["ouvrage"] == "tunnel") & ouv["valeur"].isin(COUPURE_TUNNEL_VALUES)].to_crs(COUPURE_CRS)
    tunnel = _segments_en_tunnel(seg_geoms, d_seg, tunnels)
    intensity[tunnel] = 0.0

    _pos = np.nan_to_num(intensity_sans_feu, nan=0.0) > 0
    print(f"  Feux : {int((feu & _pos).sum()):,} segments coupés avec feux au croisement (intensité × {COUPURE_FEU_FACTEUR}) "
          f"sur {int(_pos.sum()):,} segments coupés | Tunnels ({len(tunnels):,} ways tunnel=yes) : "
          f"{int(tunnel.sum()):,} segments -> intensité 0")

    return pd.DataFrame({
        out_name: intensity,                                  # intensité de coupure (défavorable)
        f"{out_name}_n": n_branch,                            # nombre de branches de croisement comptées (poids > 0)
        f"{out_name}_n_eff": n_eff,                           # somme pondérée des branches (utilisée dans le score)
        f"{out_name}_n_ecart": n_cut,                         # dont branches plus intenses que la route du cycliste
        f"{out_name}_ecart": ecart,                           # écart de classe maximal (0 à 3)
        f"{out_name}_classe_cycliste": classe_cyc,            # 1, 2, 3, ou 4 hors hiérarchie
        f"{out_name}_cos_cycliste": cos_cyc,                  # colinéarité de la route retenue (NaN si hors hiérarchie)
        f"{out_name}_sans_feux_tunnel": intensity_sans_feu,   # intensité avant feux et tunnels
        f"{out_name}_feu": feu.astype(int),                   # 1 si feux à moins de 10 m d'un point de croisement
        f"{out_name}_tunnel": tunnel.astype(int),             # 1 si segment en tunnel (tunnel=yes)
    }, index=features.index)


# ============================================================================
# Registre : nom de l'attribut dans attributs_info -> fonction
# ============================================================================
DERIVED_ATTRIBUTES = {
    "traversees": derive_traversees,
    "coupure": derive_coupure,
}
