# eclairage.py
"""
Attribut `eclairage`.

Marche : couche OSM `eclairage` (lit=*) de step-0, lue telle quelle (prepare_walk).

Vélo (classe sécurité, favorable) : carte de pollution
lumineuse du Grand Genève (SITG, AGGLO_VISIBILITE_ECLAIRAGE, 2023, raster 1 m, EPSG:2056).
Remplace l'ancien attribut OSM (length_ratio de lit=yes).

Valeur du raster = nombre de sources lumineuses artificielles visibles depuis chaque m².

Par segment vélo :
  - points tous les STEP_M mètres le long du segment (extrémités comprises) ; chaque point
    prend le max du raster dans un carré de ±FOCAL_RADIUS_M m ;
  - n_moy        : nombre moyen de sources visibles ;
  - part         : part des points avec au moins N_MIN sources (« éclairés ») ;
  - noir_max_m   : plus long tronçon continu dans le noir (< N_MIN sources) ;
  - score_sat    = min(1, log(1 + n_moy) / log(1 + N_SAT)) ;
  - score        = score_sat × (1 − noir_max_m / longueur)          (« score combiné »).
Segments entièrement hors du raster : NaN.
Méthode et choix : Notebook/Step 4/exploration_eclairage_visibilite.ipynb.
"""
from __future__ import annotations

import time
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
import rasterio
from rasterio.windows import Window
from scipy.ndimage import maximum_filter

from config import OPERATION_CRS

STEP_M = 2.0            # pas d'échantillonnage le long des segments (m)
FOCAL_RADIUS_M = 3      # max dans un carré de ±3 m autour de chaque point
N_MIN = 1               # « éclairé » = au moins N_MIN sources visibles
N_SAT = 10              # nombre moyen de sources à partir duquel score_sat = 1
TILE = 4096             # taille des tuiles lues en mémoire (pixels)
CRS = OPERATION_CRS   # depuis config.py
NODATA = np.iinfo(np.int32).min


def sample_points(geoms, step):
    """Points régulièrement espacés le long de chaque ligne (extrémités comprises)."""
    lengths = shapely.length(geoms)
    n = np.maximum(np.ceil(lengths / step).astype(int), 1) + 1
    seg_idx = np.repeat(np.arange(len(geoms)), n)
    # fraction le long du segment, sans boucle Python : rang du point dans son segment / (n - 1)
    starts = np.r_[0, np.cumsum(n)[:-1]]
    rank = np.arange(n.sum()) - np.repeat(starts, n)
    frac = rank / np.repeat(n - 1, n)
    pts = shapely.line_interpolate_point(geoms[seg_idx], frac, normalized=True)
    return seg_idx, shapely.get_x(pts), shapely.get_y(pts)


def read_values(raster_path, xs, ys, focal_radius_px, tile=TILE):
    """Valeur du raster (max focal) sous chaque point, lue tuile par tuile. Hors raster : NODATA."""
    vals = np.full(len(xs), NODATA, dtype=np.int32)
    with rasterio.open(raster_path) as src:
        cols, rows = ~src.transform * (xs, ys)
        cols, rows = np.floor(cols).astype(np.int64), np.floor(rows).astype(np.int64)
        inside = (cols >= 0) & (cols < src.width) & (rows >= 0) & (rows < src.height)
        tile_id = np.where(inside, (rows // tile) * ((src.width // tile) + 1) + (cols // tile), -1)
        order = np.argsort(tile_id, kind="stable")
        tid = tile_id[order]
        starts = np.flatnonzero(np.r_[True, tid[1:] != tid[:-1]])
        m = focal_radius_px
        for a, b in zip(starts, np.r_[starts[1:], len(order)]):
            if tid[a] < 0:
                continue
            idx = order[a:b]
            r0, c0 = (rows[idx[0]] // tile) * tile, (cols[idx[0]] // tile) * tile
            win = Window(c0 - m, r0 - m, tile + 2 * m, tile + 2 * m).intersection(
                Window(0, 0, src.width, src.height))
            arr = src.read(1, window=win)
            if m > 0:
                arr = maximum_filter(arr, size=2 * m + 1, mode="nearest")
            vals[idx] = arr[rows[idx] - int(win.row_off), cols[idx] - int(win.col_off)]
    return vals


def _longest_run(seg_idx, flag, n_seg):
    """Plus longue suite de points consécutifs avec flag=True, par segment (en nombre de points)."""
    new_run = np.r_[True, (seg_idx[1:] != seg_idx[:-1]) | (flag[1:] != flag[:-1])]
    run_id = np.cumsum(new_run) - 1
    run_len = np.bincount(run_id)
    run_seg = seg_idx[new_run]
    run_flag = flag[new_run]
    out = np.zeros(n_seg, dtype=np.int64)
    np.maximum.at(out, run_seg[run_flag], run_len[run_flag])
    return out


def compute_eclairage(segments: gpd.GeoDataFrame, raster_path: str, *, step_m=STEP_M,
                      focal_radius_m=FOCAL_RADIUS_M, n_min=N_MIN, n_sat=N_SAT,
                      verbose=True) -> pd.DataFrame:
    t0 = time.time()
    geoms = np.asarray(segments.to_crs(CRS).geometry.values)
    n_seg = len(geoms)
    lengths = shapely.length(geoms)

    seg_idx, xs, ys = sample_points(geoms, step_m)
    with rasterio.open(raster_path) as src:
        focal_px = int(round(focal_radius_m / src.res[0]))
    vals = read_values(raster_path, xs, ys, focal_px)
    if verbose:
        print(f"{len(xs):,} points (pas {step_m:g} m, max sur ±{focal_radius_m} m) lus en {time.time() - t0:.0f} s")

    # points hors raster ignorés ; segment sans aucun point valide -> NaN
    ok = vals != NODATA
    s_ok, v_ok = seg_idx[ok], vals[ok].astype(float)
    n_pts = np.bincount(seg_idx, minlength=n_seg)          # points par segment (pour le pas effectif)
    n_ok = np.bincount(s_ok, minlength=n_seg)
    lit = v_ok >= n_min
    with np.errstate(invalid="ignore", divide="ignore"):
        n_moy = np.bincount(s_ok, weights=v_ok, minlength=n_seg) / n_ok
        part = np.bincount(s_ok, weights=lit, minlength=n_seg) / n_ok
    n_max = np.full(n_seg, np.nan)
    if len(s_ok):
        mx = np.zeros(n_seg); np.maximum.at(mx, s_ok, v_ok); n_max = np.where(n_ok > 0, mx, np.nan)

    # plus long tronçon dans le noir (comme dans l'exploration : nombre de points × pas effectif)
    runs = _longest_run(s_ok, ~lit, n_seg)
    step_eff = lengths / np.maximum(n_pts - 1, 1)
    noir_max_m = np.where(n_ok > 0, np.minimum(runs * step_eff, lengths), np.nan)

    score_sat = np.minimum(1.0, np.log1p(n_moy) / np.log1p(n_sat))
    score = score_sat * (1 - noir_max_m / np.maximum(lengths, 1e-6))

    out = pd.DataFrame({
        "eclairage_n_moy": n_moy,
        "eclairage_n_max": n_max,
        "eclairage_part": part,
        "eclairage_noir_max_m": noir_max_m,
        "eclairage_score_sat": score_sat,
        "eclairage_score": score,
    }, index=segments.index)

    if verbose:
        km = lengths / 1000
        nan = np.isnan(score)
        print(f"Calcul terminé en {time.time() - t0:.0f} s — {n_seg:,} segments, {km.sum():,.0f} km")
        print(f"  hors raster (NaN) : {int(nan.sum()):,} segments ({km[nan].sum():,.1f} km)")
        print(f"  part éclairée >= 0,5 : {km[part >= 0.5].sum() / km[~nan].sum():.0%} des km")
        print(f"  score : moyenne {np.nanmean(score):.2f}, médiane {np.nanmedian(score):.2f}, "
              f"score = 0 sur {km[score == 0].sum() / km[~nan].sum():.0%} des km, "
              f"score = 1 sur {km[score >= 0.999].sum() / km[~nan].sum():.0%} des km")
    return out


# =============================================================================
# Préparation (1_1)
# =============================================================================

DEPENDS = {"bike": ["segments"]}


def prepare_walk(run, row, ctx) -> gpd.GeoDataFrame:
    from lib import attributes_common as ac
    return ac.generic(run, row, ctx)


def prepare_bike(run, row, ctx) -> gpd.GeoDataFrame:
    from lib import attributes_common as ac
    return ac.on_segments(ctx, compute_eclairage(ctx.segments, str(ac.require(ctx.files[0]))))
