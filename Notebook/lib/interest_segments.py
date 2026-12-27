# interest_segments.py
"""Segments d'intérêt (3_1) : step3_index limité aux lieux d'une couche de lignes du territoire.

Couche : clé `interest_segments` de territories.py : gpkg de lignes (chemin relatif à INPUT_ROOT), couche
à lire et colonne du nom du lieu. Sans la clé, rien n'est fait.

La correspondance est géométrique (les identifiants changent quand le réseau est régénéré) : des points
sont pris tous les SAMPLE_STEP_M sur chaque segment de l'indice. Un point est couvert s'il est à moins de
MAX_DISTANCE_M d'une ligne d'intérêt, en face d'elle (pas au-delà de son extrémité) et si les deux
directions locales diffèrent de moins de MAX_ANGLE_DEG. Le segment est gardé si la part de points
couverts atteint MIN_SHARE.

Vélo : le graphe est orienté, une rue à double sens a donc un segment par sens, et les deux sont exportés.
"""
from __future__ import annotations

import warnings

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from config import EXPORT_CRS, OPERATION_CRS
from lib.geo_utils import to_crs

# =============================================================================
# Paramètres
# =============================================================================
# Distance max à la ligne d'intérêt ; plus petit = moins de voies parallèles. Marche : plus large, car les
# trottoirs sont à côté de l'axe de la rue
MAX_DISTANCE_M = {"walk": 15.0, "bike": 10.0}
MAX_ANGLE_DEG = 30.0       # écart de direction max ; écarte les rues perpendiculaires
MIN_SHARE = 0.5            # part minimale du segment couverte par la ligne d'intérêt
SAMPLE_STEP_M = 2.0        # espacement des points de contrôle sur les segments
DIRECTION_HALF_M = 3.0     # direction locale mesurée sur +/- x m autour du point
OUTPUT_NAME = "step3_index_segments_interet"   # gpkg et couche, dans step-3


def load_interest_lines(path, layer: str, name_column: str) -> gpd.GeoDataFrame:
    """Lignes d'intérêt en OPERATION_CRS, fusionnées par lieu : colonnes interet_nom, geometry."""
    gdf = gpd.read_file(path, layer=layer)
    if name_column not in gdf.columns:
        raise KeyError(f"colonne {name_column!r} absente de la couche {layer!r} de {path.name}")
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    gdf = to_crs(gdf, OPERATION_CRS).explode(index_parts=False, ignore_index=True)
    gdf = gdf[gdf.geom_type == "LineString"]
    if gdf.empty:
        raise ValueError(f"aucune ligne dans la couche {layer!r} de {path.name}")
    lines = gpd.GeoDataFrame({"interet_nom": gdf[name_column].fillna("sans nom").astype(str)},
                             geometry=shapely.force_2d(gdf.geometry.values), index=gdf.index, crs=OPERATION_CRS)
    merged = [(name, shapely.line_merge(shapely.union_all(g.geometry.values)))
              for name, g in lines.groupby("interet_nom")]
    return gpd.GeoDataFrame({"interet_nom": [m[0] for m in merged]}, geometry=[m[1] for m in merged],
                            crs=OPERATION_CRS).explode(index_parts=False, ignore_index=True)


def _direction(lines, positions):
    """Vecteur unitaire de la ligne autour de chaque position (m)."""
    a = shapely.line_interpolate_point(lines, np.maximum(positions - DIRECTION_HALF_M, 0))
    b = shapely.line_interpolate_point(lines, np.minimum(positions + DIRECTION_HALF_M, shapely.length(lines)))
    d = np.c_[shapely.get_x(b) - shapely.get_x(a), shapely.get_y(b) - shapely.get_y(a)]
    norm = np.linalg.norm(d, axis=1, keepdims=True)
    return np.divide(d, norm, out=np.zeros_like(d), where=norm > 0)


def match_segments(gdf: gpd.GeoDataFrame, lines: gpd.GeoDataFrame, max_distance: float) -> pd.DataFrame:
    """Segments de gdf qui suivent une ligne d'intérêt, indexés par position dans gdf : interet_nom,
    interet_part (part couverte), interet_distance_m (distance moyenne). Plusieurs lieux : le mieux couvert."""
    geoms = shapely.force_2d(np.asarray(to_crs(gdf, OPERATION_CRS).geometry.values))
    ref = np.asarray(lines.geometry.values)
    i_line, i_seg = shapely.STRtree(geoms).query(ref, predicate="dwithin", distance=max_distance)
    keep = shapely.length(geoms[i_seg]) > 0
    i_line, i_seg = i_line[keep], i_seg[keep]

    # Points de contrôle : milieux d'intervalles égaux, donc jamais sur une extrémité du segment
    length = shapely.length(geoms[i_seg])
    n = np.maximum(np.ceil(length / SAMPLE_STEP_M).astype(int), 1)
    pair = np.repeat(np.arange(len(n)), n)
    rank = np.arange(len(pair)) - np.repeat(np.cumsum(n) - n, n)
    pos = (rank + 0.5) * length[pair] / n[pair]
    seg, line = geoms[i_seg][pair], ref[i_line][pair]
    points = shapely.line_interpolate_point(seg, pos)
    dist = shapely.distance(points, line)
    on_line = shapely.line_locate_point(line, points)
    facing = (on_line > 1e-6) & (on_line < shapely.length(line) - 1e-6)
    cos = np.abs((_direction(seg, pos) * _direction(line, on_line)).sum(axis=1))
    ok = (dist <= max_distance) & facing & (cos >= np.cos(np.radians(MAX_ANGLE_DEG)))

    # Un lieu peut avoir plusieurs lignes : un point compte une fois par lieu, à la distance la plus courte
    hits = pd.DataFrame({"seg": i_seg[pair], "interet_nom": lines["interet_nom"].to_numpy()[i_line][pair],
                         "rank": rank, "n": n[pair], "dist": dist})[ok]
    hits = hits.groupby(["seg", "interet_nom", "rank"], as_index=False).agg(n=("n", "first"), dist=("dist", "min"))
    out = hits.groupby(["seg", "interet_nom"], as_index=False).agg(
        k=("rank", "size"), n=("n", "first"), interet_distance_m=("dist", "mean"))
    out["interet_part"] = out["k"] / out["n"]
    out = (out[out["interet_part"] >= MIN_SHARE]
           .sort_values(["seg", "interet_part", "interet_distance_m"], ascending=[True, False, True])
           .drop_duplicates("seg").set_index("seg"))
    return out[["interet_nom", "interet_part", "interet_distance_m"]].round(2)


def export_interest_segments(run, gdf: gpd.GeoDataFrame) -> None:
    """step-3/step3_index_segments_interet.gpkg : segments d'intérêt avec toutes les colonnes de step3_index.
    Un problème sur la couche donne un avertissement et n'arrête pas 3_1."""
    spec = run.territory_config.get("interest_segments")
    if not spec:
        return
    path, target = run.input_path(spec["path"]), run.step_dir(3) / f"{OUTPUT_NAME}.gpkg"
    try:
        if not path.exists():
            raise FileNotFoundError(f"fichier introuvable : {path}")
        lines = load_interest_lines(path, spec["layer"], spec["name"])
        found = match_segments(gdf, lines, MAX_DISTANCE_M[run.network])
        sub = gdf.iloc[found.index.to_numpy(dtype=int)].copy()
        for c in found.columns:
            sub[c] = found[c].to_numpy()
        if sub.empty:
            raise ValueError(f"aucun segment de l'indice ne suit les lignes de {path.name} (vérifier leur CRS)")
        target.unlink(missing_ok=True)
        sub.to_crs(EXPORT_CRS).to_file(target, layer=OUTPUT_NAME, driver="GPKG")
    except Exception as e:
        old = f" {target.name} vient d'un run précédent et n'a pas été mis à jour." if target.exists() else ""
        warnings.warn(f"Segments d'intérêt non exportés ({type(e).__name__}) : {e}. "
                      f"Le reste de l'export 3_1 est complet.{old}", stacklevel=2)
        return
    print(f"{target.name} : {len(sub):,} segments d'intérêt")
    km = sub.to_crs(OPERATION_CRS).length.groupby(sub["interet_nom"]).agg(["size", "sum"])
    for name in sorted(lines["interet_nom"].unique()):
        if name in km.index:
            print(f"  {name} : {int(km.at[name, 'size'])} segments, {km.at[name, 'sum'] / 1000:.2f} km")
        else:
            print(f"  ATTENTION, {name} : aucun segment")
