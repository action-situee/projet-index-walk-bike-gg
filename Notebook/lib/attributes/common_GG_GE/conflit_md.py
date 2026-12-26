# conflit_md.py
"""
Attribut `conflit_md` (conflit mode doux, défavorable), commun à la marche et au vélo :
exposition aux conflits sur les espaces partagés, à partir des densités de passage du
Panel Lémanique (carte bivariée densité marche × densité vélo).

La méthode et le classement de la carte bivariée (BIVARIEE_PARAMS) sont les mêmes pour les deux
réseaux. Changent selon le réseau :
  - la grille de score (GRILLES) : celle de la marche est la transposée de celle du vélo. Le vélo est
    gêné par les piétons, le piéton par les vélos ;
  - la colonne qui donne les espaces partagés (PARTAGE_COL), issue des tags OSM de chaque réseau.

Données : deux rasters sur la même grille (10 m, EPSG:2056)
  - marche : density_all.tif ; vélo : density_all_bike.tif.

Classement (avec les valeurs par défaut) :
  chaque densité est écrêtée à son P99 (pixels non nuls), mise en échelle log sur DECADES décades
  sous le P99, puis découpée en 3 classes égales (1 faible, 2 moyen, 3 fort ; 0 = négligeable).
  Classe bivariée = 10 × vélo + marche (11 à 33) ; un pixel significatif dans un seul mode prend
  la classe 1 dans l'autre ; 0 si rien de significatif.

Score par segment :
  - segments non partagés avec les piétons : 0 (pas de conflit) ;
  - segments partagés (PARTAGE_COL ∈ PARTAGE) : moyenne, le long du segment (un point tous les
    STEP_M m), du score GRILLES[réseau] de la classe bivariée du pixel ;
  - segments hors de l'emprise des rasters : NaN.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
import shapely

from config import OPERATION_CRS
from lib.osm_infra import PARTAGE   # types d'espaces partagés piétons / cyclistes

# Colonne des segments (step-1) qui porte le type d'espace partagé
PARTAGE_COL = {"bike": "infra_cyclable", "walk": "espace_partage"}
# Score de conflit par classe bivariée (vélo X, marche Y) ; les classes absentes valent 0
GRILLE_BIKE = {
    33: 1.0,  32: 0.5,  31: 0.0,    # vélo fort
    23: 0.7,  22: 0.35, 21: 0.0,    # vélo moyen
    13: 0.2,  12: 0.1,  11: 0.0,    # vélo faible
}
# Marche : rôles échangés (transposée). Donne 33: 1 · 32: 0.7 · 31: 0.2 (vélo fort),
# 23: 0.5 · 22: 0.35 · 21: 0.1 (vélo moyen), 0 partout pour vélo faible.
GRILLE_WALK = {10 * (code % 10) + code // 10: score for code, score in GRILLE_BIKE.items()}
GRILLES = {"bike": GRILLE_BIKE, "walk": GRILLE_WALK}
# Classement de la carte bivariée, par réseau.
#   classif         : "log" | "lineaire" | "quantiles"
#   clip_pct_marche : percentile d'écrêtage de la densité marche (pixels non nuls)
#   clip_pct_velo   : percentile d'écrêtage de la densité vélo
#   decades         : nombre de décades sous le clip (classif "log")
# Marche : même classement log que le vélo (décision du 23.12.2026).
BIVARIEE_PARAMS = {
    "bike": {"classif": "log", "clip_pct_marche": 99, "clip_pct_velo": 99, "decades": 3},
    "walk": {"classif": "log", "clip_pct_marche": 99, "clip_pct_velo": 99, "decades": 3},
}
CLASSIF = BIVARIEE_PARAMS["bike"]["classif"]       # valeurs par défaut des fonctions bas niveau
CLIP_PCT_MARCHE = BIVARIEE_PARAMS["bike"]["clip_pct_marche"]
CLIP_PCT_VELO = BIVARIEE_PARAMS["bike"]["clip_pct_velo"]
DECADES = BIVARIEE_PARAMS["bike"]["decades"]
STEP_M = 2.0     # pas d'échantillonnage le long des segments (m)
CRS = OPERATION_CRS   # depuis config.py


def normalise(a, clip_pct, mode=CLASSIF, decades=DECADES):
    """Valeur entre 0 et 1, puis classe 0 (nul ou négligeable), 1, 2 ou 3.
    Retourne (x, classes, valeur du clip, seuils [bas, c1|c2, c2|c3, clip])."""
    v = a[a > 0]
    top = np.percentile(v, clip_pct) if clip_pct is not None else v.max()
    if mode == "log":
        lo = top / 10 ** decades
        x = np.where(a > 0, (np.log10(np.maximum(a, 1e-30)) - np.log10(lo)) / decades, 0)
        x = np.clip(x, 0, 1)
        cls = np.where(x > 0, 1 + np.digitize(x, [1 / 3, 2 / 3]), 0)
        seuils = [lo, lo * 10 ** (decades / 3), lo * 10 ** (2 * decades / 3), top]
    elif mode == "lineaire":
        x = np.clip(a / top, 0, 1)
        cls = np.where(a > 0, 1 + np.digitize(x, [1 / 3, 2 / 3]), 0)
        seuils = [0, top / 3, 2 * top / 3, top]
    elif mode == "quantiles":
        q = np.percentile(v, [100 / 3, 200 / 3])
        x = np.clip(a / top, 0, 1)
        cls = np.where(a > 0, 1 + np.digitize(a, q), 0)
        seuils = [0, q[0], q[1], top]
    else:
        raise ValueError(mode)
    return x.astype("float32"), cls.astype("uint8"), top, seuils


def bivariate_classes(walk_tif, bike_tif, *, classif=CLASSIF, clip_pct_marche=CLIP_PCT_MARCHE,
                      clip_pct_velo=CLIP_PCT_VELO, decades=DECADES, verbose=True):
    """Raster des classes bivariées (uint8, 0 ou 11..33) et son géoréférencement."""
    with rasterio.open(walk_tif) as s:
        W = np.nan_to_num(s.read(1).astype("float32")); transform = s.transform
    with rasterio.open(bike_tif) as s:
        assert s.transform == transform and s.shape == W.shape, "les deux rasters doivent être sur la même grille"
        B = np.nan_to_num(s.read(1).astype("float32"))
    _, cw, _, sw = normalise(W, clip_pct_marche, classif, decades)
    _, cb, _, sb = normalise(B, clip_pct_velo, classif, decades)
    del W, B
    sig = (cw > 0) | (cb > 0)
    biv = np.where(sig, 10 * np.maximum(cb, 1) + np.maximum(cw, 1), 0).astype("uint8")
    if verbose:
        print(f"Classement « {classif} » ; seuils classes 1 | 2 | 3 | clip")
        print("  marche :", " | ".join(f"{s:.2e}" for s in sw))
        print("  vélo   :", " | ".join(f"{s:.2e}" for s in sb))
    return biv, transform


def _sample_points(geoms, step):
    lengths = shapely.length(geoms)
    n = np.maximum(np.ceil(lengths / step).astype(int), 1) + 1
    seg_idx = np.repeat(np.arange(len(geoms)), n)
    starts = np.r_[0, np.cumsum(n)[:-1]]
    frac = (np.arange(n.sum()) - np.repeat(starts, n)) / np.repeat(n - 1, n)
    pts = shapely.line_interpolate_point(geoms[seg_idx], frac, normalized=True)
    return seg_idx, shapely.get_x(pts), shapely.get_y(pts)


def compute_conflit_md(segments: gpd.GeoDataFrame, walk_tif: str, bike_tif: str, *,
                       network: str, grille=None, partage=None, step_m=STEP_M, classif=None,
                       clip_pct_marche=None, clip_pct_velo=None,
                       decades=None, verbose=True) -> pd.DataFrame:
    """Score conflit_md par segment.

    network : "walk" | "bike", choisit GRILLES, PARTAGE_COL et BIVARIEE_PARAMS. Un paramètre
    passé explicitement (classif, clip_pct_*, decades) remplace celui de BIVARIEE_PARAMS.
    """
    params = dict(BIVARIEE_PARAMS[network])
    for key, val in (("classif", classif), ("clip_pct_marche", clip_pct_marche),
                     ("clip_pct_velo", clip_pct_velo), ("decades", decades)):
        if val is not None:
            params[key] = val
    classif, clip_pct_marche = params["classif"], params["clip_pct_marche"]
    clip_pct_velo, decades = params["clip_pct_velo"], params["decades"]
    grille = GRILLES[network] if grille is None else grille
    partage = PARTAGE if partage is None else set(partage)
    col = PARTAGE_COL[network]
    if col not in segments.columns:
        raise ValueError(f"conflit_md : colonne {col} absente des segments, relancer 0_1_{network} puis 1_0_{network}")
    biv, transform = bivariate_classes(walk_tif, bike_tif, classif=classif, clip_pct_marche=clip_pct_marche,
                                       clip_pct_velo=clip_pct_velo, decades=decades, verbose=verbose)
    H, Wd = biv.shape
    lut = np.zeros(34, dtype=float)
    for code, sc in grille.items():
        lut[code] = sc

    seg = segments.to_crs(CRS)
    geoms = np.asarray(seg.geometry.values)
    n = len(geoms)
    lengths = shapely.length(geoms)
    est_partage = seg[col].astype(str).isin(partage).to_numpy()

    def _pix(xs, ys):
        c, r = ~transform * (xs, ys)
        c, r = np.floor(c).astype(np.int64), np.floor(r).astype(np.int64)
        ok = (r >= 0) & (r < H) & (c >= 0) & (c < Wd)
        return r, c, ok

    # emprise : milieu du segment dans la grille, sinon NaN
    mid = shapely.line_interpolate_point(geoms, 0.5, normalized=True)
    _, _, mid_ok = _pix(shapely.get_x(mid), shapely.get_y(mid))

    score = np.where(mid_ok, 0.0, np.nan)
    classe = np.full(n, None, dtype=object)
    part_m3 = np.full(n, np.nan)

    idx = np.flatnonzero(est_partage)
    if len(idx):
        s_loc, xs, ys = _sample_points(geoms[idx], step_m)
        r, c, ok = _pix(xs, ys)
        code = np.zeros(len(xs), dtype=np.int64)
        code[ok] = biv[r[ok], c[ok]]
        s_ok = s_loc[ok]
        n_ok = np.bincount(s_ok, minlength=len(idx))
        with np.errstate(invalid="ignore", divide="ignore"):
            sc = np.bincount(s_ok, weights=lut[code[ok]], minlength=len(idx)) / n_ok
            pm3 = np.bincount(s_ok, weights=(code[ok] % 10 == 3), minlength=len(idx)) / n_ok
        score[idx] = np.where(n_ok > 0, sc, np.nan)
        part_m3[idx] = np.where(n_ok > 0, pm3, np.nan)
        # classe majoritaire le long du segment (pour QGIS)
        df = pd.DataFrame({"s": s_ok, "code": code[ok]})
        maj = df.groupby(["s", "code"]).size().reset_index(name="k").sort_values(["s", "k"], ascending=[True, False]) \
                .drop_duplicates("s").set_index("s")["code"]
        lab = maj.map(lambda v: "non significatif" if v == 0 else f"v{v // 10}m{v % 10}")
        classe[idx[lab.index.to_numpy()]] = lab.to_numpy()

    out = pd.DataFrame({
        "conflit_md_partage": est_partage.astype(int),
        "conflit_md_classe": classe,
        "conflit_md_part_marche_forte": part_m3,
        "conflit_md_score": score,
    }, index=segments.index)

    if verbose:
        km = lengths / 1000
        sp = est_partage & ~np.isnan(score)
        print(f"Segments partagés entre piétons et cyclistes : {int(est_partage.sum()):,} ({km[est_partage].sum():,.0f} km) ; "
              f"hors emprise des rasters (NaN) : {int(np.isnan(score).sum()):,}")
        print(f"  score > 0 : {int((score > 0).sum()):,} segments ({km[score > 0].sum():,.0f} km) ; "
              f"score moyen sur les partagés : {np.nanmean(score[sp]):.2f} ; score ≥ 0,7 : {km[score >= 0.7].sum():,.0f} km")
        vc = pd.Series(classe[est_partage]).value_counts()
        print("  classe majoritaire des segments partagés :", vc.to_dict())
    return out


# =============================================================================
# Préparation (1_1)
# =============================================================================

# Fichiers de l'Excel (file_name_<T>, séparés par « ; ») : densité marche ; densité vélo.
DEPENDS = ["segments"]


def prepare(run, row, ctx) -> gpd.GeoDataFrame:
    from lib import attributes_common as ac
    if len(ctx.files) < 2:
        raise ac.MissingSource(f"conflit_md : deux rasters attendus dans {run.col('file_name')} "
                               "(densité marche ; densité vélo)")
    walk_tif, bike_tif = (str(ac.require(p)) for p in ctx.files[:2])
    return ac.on_segments(ctx, compute_conflit_md(ctx.segments, walk_tif, bike_tif, network=run.network))
