# interaction_tram.py
"""
Attribut vélo `interaction_tram` (classe sécurité, défavorable).

Par segment vélo :
  - ratio : part de la longueur du segment à moins de BUFFER_M d'un rail de tram existant.
    Mis à 0 pour les aménagements séparés (pistes, voies mixtes, footways désignés,
    highway = cycleway / footway / path) : le cycliste n'y partage pas la chaussée avec le tram.
  - croisement : le segment coupe un rail de tram au sol, avec un angle >= MIN_ANGLE_DEG
    (écarte les rails presque parallèles qui passent d'un côté à l'autre de l'axe OSM).
    Exclus : tram sur pont / sous pont / souterrain (pos_sol != "Au sol"), et croisements
    situés sur un pont ou dans un tunnel OSM du réseau vélo (le cycliste passe dessus/dessous).
  - score = max(ratio, CROSSING_VALUE si croisement)   (0 = aucune interaction, 1 = tout du long)

Site propre (16.12.2026, couche OTC_AMENAG_TRANSPORT_COLLECTIF du SITG, réunie à la lecture avec les
compléments saisis à la main, ex. tram_site_propre_complement.gpkg pour Moillesulaz–Annemasse) :
  les rails sont découpés en morceaux de RAIL_PIECE_M ; chaque morceau prend la DELIMITATION de la
  ligne OTC (TRAMS = OUI) la plus proche, à moins de SITE_TOL_M et parallèle (≤ SITE_MAX_ANGLE_DEG).
  Un morceau est en site propre si DELIMITATION ∈ SITE_PROPRE_DELIMITATION et VELOS = NON.
  Le ratio n'est calculé qu'avec les rails partagés (franchissable, NaN, non couverts par la couche
  OTC) ; les croisements restent comptés sur tous les rails au sol, site propre compris.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd
import geopandas as gpd
import shapely

from config import OPERATION_CRS

TRAM_TYPES = {"Tramway", "Tram"}
TRAM_STATUT = {"Existant"}
BUFFER_M = 5.0
CROSSING_VALUE = 0.5
MIN_ANGLE_DEG = 30.0
TANGENT_M = 3.0
OUVRAGE_TOL_M = 1.5
EXCLUDED_INFRA = {"piste_cyclable", "voie_mixte", "footway_designe"}
EXCLUDED_HIGHWAY = {"cycleway", "footway", "path"}
CRS = OPERATION_CRS   # depuis config.py

# Site propre (couche OTC_AMENAG_TRANSPORT_COLLECTIF)
SITE_PROPRE_DELIMITATION = {"infranchissable", "infranchissable-marquage", "infranchissable-physique"}
SITE_TOL_M = 2.0            # distance max rail -> ligne OTC (les lignes OTC sont tracées sur les rails)
SITE_MAX_ANGLE_DEG = 30.0   # la ligne OTC doit suivre le rail
RAIL_PIECE_M = 2.0          # longueur des morceaux de rail classés


def load_tram(path: str) -> gpd.GeoDataFrame:
    """Rails de tram existants (GMO_GRAPHE_FERROVIAIRE_REGION), lignes 2D simples, EPSG:2056."""
    g = gpd.read_file(path)
    g = g[g["type_voie"].isin(TRAM_TYPES) & g["statut"].isin(TRAM_STATUT)].copy()
    g["geometry"] = shapely.force_2d(g.geometry.values)
    g = g.explode(index_parts=False, ignore_index=True).to_crs(CRS)
    return g[["type_voie", "pos_sol", "nom", "geometry"]]


def _first(v):
    if isinstance(v, (list, tuple, np.ndarray)):
        v = list(v)
        return v[0] if len(v) else None
    return v


def _tangent(lines, pts, d=TANGENT_M):
    """Vecteur tangent unitaire de chaque ligne au droit du point (±d mètres)."""
    proj = shapely.line_locate_point(lines, pts)
    L = shapely.length(lines)
    a = shapely.line_interpolate_point(lines, np.maximum(proj - d, 0.0))
    b = shapely.line_interpolate_point(lines, np.minimum(proj + d, L))
    v = shapely.get_coordinates(b) - shapely.get_coordinates(a)
    n = np.linalg.norm(v, axis=1, keepdims=True)
    return np.divide(v, n, out=np.full_like(v, np.nan), where=n > 0)


def _read_site_layer(path: str) -> gpd.GeoDataFrame:
    """Une couche d'aménagements TC : noms de champs nettoyés (espaces, casse), 2D, EPSG:2056."""
    g = gpd.read_file(path)
    # une couche saisie à la main peut avoir « DELIMITATION » ou « delimitation »
    g = g.rename(columns=lambda c: c if c == g.geometry.name else str(c).strip().upper())
    g["geometry"] = shapely.force_2d(g.geometry.values)
    g = g.explode(index_parts=False, ignore_index=True).to_crs(CRS)
    for c in ("TRAMS", "DELIMITATION", "VELOS", "USAGERS", "NOM_VOIE", "SOURCE"):
        if c not in g.columns:
            g[c] = None
    g["SOURCE"] = g["SOURCE"].astype("string").fillna(os.path.basename(path))
    return g[["TRAMS", "DELIMITATION", "VELOS", "USAGERS", "NOM_VOIE", "SOURCE", "geometry"]]


def load_site_propre(paths) -> gpd.GeoDataFrame:
    """Lignes d'aménagements TC portant le tram (TRAMS = OUI), réunies à partir d'une ou plusieurs
    couches (couche OTC du SITG + compléments saisis à la main), 2D, EPSG:2056."""
    if isinstance(paths, (str, os.PathLike)):
        paths = [paths]
    parts = []
    for p in paths:
        g = _read_site_layer(p)
        print(f"  site propre : {os.path.basename(p)} -> {len(g):,} lignes")
        parts.append(g)
    g = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), geometry="geometry", crs=CRS)
    g = g[g["TRAMS"].astype(str).str.strip().str.upper() == "OUI"].copy()
    for c in ("DELIMITATION", "VELOS"):
        g[c] = g[c].astype("string").str.strip()
    g["site_propre"] = (g["DELIMITATION"].isin(list(SITE_PROPRE_DELIMITATION))
                        & (g["VELOS"].str.upper() == "NON")).fillna(False).astype(bool)
    return g[["DELIMITATION", "VELOS", "USAGERS", "NOM_VOIE", "SOURCE", "site_propre", "geometry"]]


def classify_rails(tram: gpd.GeoDataFrame, site: gpd.GeoDataFrame, *, piece_m=RAIL_PIECE_M,
                   tol_m=SITE_TOL_M, max_angle_deg=SITE_MAX_ANGLE_DEG) -> gpd.GeoDataFrame:
    """Découpe les rails en morceaux de ~piece_m et leur attribue la DELIMITATION OTC
    (ligne la plus proche à moins de tol_m et parallèle). Colonnes : delimitation, velos,
    site_propre (bool), source_rail (index de la ligne de tram)."""
    lines = shapely.segmentize(np.asarray(tram.geometry.values), piece_m)
    coords, idx = shapely.get_coordinates(lines, return_index=True)
    same = idx[:-1] == idx[1:]
    a, b = coords[:-1][same], coords[1:][same]
    pieces = shapely.linestrings(np.stack([a, b], axis=1))
    src = idx[:-1][same]
    keep = shapely.length(pieces) > 0
    pieces, src = pieces[keep], src[keep]
    mid = shapely.line_interpolate_point(pieces, 0.5, normalized=True)

    n = len(pieces)
    delim = np.full(n, None, dtype=object)
    velos = np.full(n, None, dtype=object)
    sp = np.zeros(n, dtype=bool)
    sgeoms = np.asarray(site.geometry.values)
    if len(sgeoms):
        i_p, i_s = shapely.STRtree(sgeoms).query(mid, predicate="dwithin", distance=tol_m)
        if len(i_p):
            vp = shapely.get_coordinates(shapely.line_interpolate_point(pieces[i_p], 1, normalized=True)) \
                 - shapely.get_coordinates(shapely.line_interpolate_point(pieces[i_p], 0, normalized=True))
            vp /= np.linalg.norm(vp, axis=1, keepdims=True)
            vs = _tangent(sgeoms[i_s], mid[i_p], d=piece_m)
            cos = np.abs((vp * vs).sum(axis=1))
            ang = np.degrees(np.arccos(np.clip(np.nan_to_num(cos, nan=0.0), 0, 1)))
            ok = ang <= max_angle_deg
            d = shapely.distance(mid[i_p], sgeoms[i_s])
            m = pd.DataFrame({"p": i_p[ok], "s": i_s[ok], "d": d[ok]}).sort_values("d").drop_duplicates("p")
            p_, s_ = m["p"].to_numpy(), m["s"].to_numpy()
            delim[p_] = site["DELIMITATION"].to_numpy(dtype=object)[s_]
            velos[p_] = site["VELOS"].to_numpy(dtype=object)[s_]
            sp[p_] = site["site_propre"].to_numpy()[s_]
    return gpd.GeoDataFrame({"source_rail": tram.index.to_numpy()[src], "delimitation": delim,
                             "velos": velos, "site_propre": sp}, geometry=pieces, crs=CRS)


def compute_tram_interaction(segments: gpd.GeoDataFrame, tram: gpd.GeoDataFrame,
                             ouvrages: gpd.GeoDataFrame | None = None,
                             site_propre: gpd.GeoDataFrame | None = None, *,
                             buffer_m=BUFFER_M, crossing_value=CROSSING_VALUE,
                             min_angle_deg=MIN_ANGLE_DEG, verbose=True) -> pd.DataFrame:
    seg = segments.to_crs(CRS)
    geoms = np.asarray(seg.geometry.values)
    n = len(geoms)
    lengths = shapely.length(geoms)

    # --- 1. part de longueur à moins de buffer_m d'un rail (aménagements séparés exclus)
    def _ratio(rail_geoms):
        r = np.zeros(n)
        if len(rail_geoms) == 0:
            return r
        buf = shapely.buffer(shapely.line_merge(shapely.union_all(rail_geoms)), buffer_m)
        hit = shapely.STRtree(geoms).query(buf, predicate="intersects")
        if len(hit):
            inside = shapely.length(shapely.intersection(geoms[hit], buf))
            with np.errstate(invalid="ignore", divide="ignore"):
                r[hit] = np.clip(np.where(lengths[hit] > 0, inside / lengths[hit], 0.0), 0, 1)
        return r

    # rails partagés (le ratio ne compte qu'eux) et rails en site propre (diagnostic)
    rails_sp = None
    if site_propre is not None and len(site_propre):
        pieces = classify_rails(tram, site_propre)
        rails_partages = np.asarray(pieces.loc[~pieces["site_propre"], "geometry"].values)
        rails_sp = np.asarray(pieces.loc[pieces["site_propre"], "geometry"].values)
        km_sp = shapely.length(rails_sp).sum() / 1000
    else:
        rails_partages = np.asarray(tram.geometry.values)
    ratio = _ratio(rails_partages)
    ratio_sp = _ratio(rails_sp) if rails_sp is not None else np.zeros(n)
    infra = seg["infra_cyclable"].astype(str).to_numpy() if "infra_cyclable" in seg else np.full(n, "")
    hw = seg["highway"].map(_first).astype(str).to_numpy() if "highway" in seg else np.full(n, "")
    separe = np.isin(infra, list(EXCLUDED_INFRA)) | np.isin(hw, list(EXCLUDED_HIGHWAY))
    ratio_brut = ratio.copy()
    ratio[separe] = 0.0

    # --- 2. croisements avec un rail au sol, angle >= min_angle_deg
    tg = tram[tram["pos_sol"] == "Au sol"]
    tgeoms = np.asarray(tg.geometry.values)
    n_cross = np.zeros(n, dtype=int)
    angle_max = np.full(n, np.nan)
    n_pont, n_angle = 0, 0
    if len(tgeoms):
        i_s, i_t = shapely.STRtree(tgeoms).query(geoms, predicate="intersects")
        if len(i_s):
            inter = shapely.intersection(geoms[i_s], tgeoms[i_t])
            parts, k = shapely.get_parts(inter, return_index=True)
            is_pt = shapely.get_type_id(parts) == 0          # points seulement (les recouvrements sont parallèles)
            parts, k = parts[is_pt], k[is_pt]
            s_idx, t_idx = i_s[k], i_t[k]
            vs = _tangent(geoms[s_idx], parts)
            vt = _tangent(tgeoms[t_idx], parts)
            cos = np.abs((vs * vt).sum(axis=1))
            ang = np.degrees(np.arccos(np.clip(np.nan_to_num(cos, nan=1.0), 0, 1)))
            ok = ang >= min_angle_deg
            n_angle = int((~ok).sum())
            if ouvrages is not None and len(ouvrages):
                og = np.asarray(ouvrages.to_crs(CRS).geometry.values)
                p_idx, _ = shapely.STRtree(og).query(parts, predicate="dwithin", distance=OUVRAGE_TOL_M)
                on_ouv = np.zeros(len(parts), dtype=bool)
                on_ouv[p_idx] = True
                n_pont = int((ok & on_ouv).sum())
                ok &= ~on_ouv
            np.add.at(n_cross, s_idx[ok], 1)
            a = pd.Series(ang[ok]).groupby(s_idx[ok]).max()
            angle_max[a.index.to_numpy()] = a.to_numpy()

    crossing = n_cross > 0
    score = np.maximum(ratio, np.where(crossing, crossing_value, 0.0))

    if verbose:
        km = lengths / 1000
        print(f"Rails de tram existants : {len(tram):,} tronçons, {tram.length.sum() / 1000:.1f} km "
              f"({len(tg):,} au sol pour les croisements)")
        if rails_sp is not None:
            print(f"Site propre : {km_sp:.1f} km de rails sur {tram.length.sum() / 1000:.1f} ; "
                  f"{int((ratio_sp > 0).sum()):,} segments le long d'un site propre, "
                  f"dont {int(((ratio_sp > 0) & (ratio_brut == 0)).sum()):,} sans rail partagé (ratio neutralisé)")
        print(f"Le long du tram partagé (ratio > 0, buffer {buffer_m:g} m) : {int((ratio > 0).sum()):,} segments ; "
              f"aménagements séparés mis à 0 : {int(((ratio_brut > 0) & separe).sum()):,}")
        print(f"Croisements retenus : {int(crossing.sum()):,} segments ({int(n_cross.sum()):,} croisements) ; "
              f"écartés : {n_angle:,} angle < {min_angle_deg:g}°, {n_pont:,} sur pont / tunnel OSM")
        print(f"Score > 0 : {int((score > 0).sum()):,} segments, {km[score > 0].sum():.1f} km "
              f"(un segment par sens) ; score moyen parmi eux {score[score > 0].mean():.2f}")

    return pd.DataFrame({
        "interaction_tram_ratio": ratio,
        "interaction_tram_ratio_site_propre": ratio_sp,
        "interaction_tram_croisement": crossing.astype(int),
        "interaction_tram_n_croisements": n_cross,
        "interaction_tram_angle_max": angle_max,
        "interaction_tram_score": score,
    }, index=segments.index)


# =============================================================================
# Préparation (1_1)
# =============================================================================

# Fichiers de l'Excel (file_name_<T>, séparés par « ; ») : rails, puis couches de site propre
# (facultatives, réunies). Ponts et tunnels : cache partagé avec la pente (dépendance ouvrages_osm).
DEPENDS = ["segments", "ouvrages_osm"]


def prepare_bike(run, row, ctx) -> gpd.GeoDataFrame:
    from lib import attributes_common as ac
    tram = load_tram(str(ac.require(ctx.files[0])))
    site_paths = [p for p in ctx.files[1:] if p.exists()]
    for p in sorted(set(ctx.files[1:]) - set(site_paths)):
        print(f"  ⚠️ site propre absent, ignoré : {p}")
    site_propre = load_site_propre([str(p) for p in site_paths]) if site_paths else None
    return ac.on_segments(ctx, compute_tram_interaction(ctx.segments, tram, ctx.get("ouvrages_osm"), site_propre))
