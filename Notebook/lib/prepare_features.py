# prepare_features.py
"""Attributs calculés sur les segments à l'étape 1 (notebooks 1_1_walk et 1_1_bike).

Connectivité et pente : écrites dans step-2/<format>_attributs, là où 2_2 les lit
(format : colonne save_format de l'Excel). Les paramètres de méthode sont en tête de
network_connectivity.py et network_slope.py.
"""
from __future__ import annotations

import geopandas as gpd

from config import EXPORT_CRS, OPERATION_CRS
from lib import attributs_info
from lib.network_connectivity import add_uv_columns, compute_connectivity_metrics
from lib.network_slope import CORRECT_STRUCTURES, compute_segment_slope, load_run_structures

CONNECTIVITY_COLS = ["segment_id", "geometry", "conn_branching_in_buffer", "conn_index_score", "filtered"]
SLOPE_COLS = ["segment_id", "geometry", "pente", "pente_brute", "elev_start_m", "elev_end_m",
              "elev_delta_m", "slope_pct_signed", "slope_pct_abs", "slope_pct_abs_smoothed",
              "elev_start_mnt_m", "elev_end_mnt_m", "ouvrage", "elev_interpolee", "filtered"]


def excel_row(run, attribute: str):
    """Ligne de l'Excel d'un attribut, que include_in_index soit vrai ou non."""
    return attributs_info.get_row(attributs_info.load(run), attribute)


def connectivity(segments: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Indicateurs de connectivité locale par segment (EXPORT_CRS, colonnes CONNECTIVITY_COLS)."""
    seg = add_uv_columns(segments.set_geometry("geometry"))
    out = compute_connectivity_metrics(seg, crs_meter_epsg=OPERATION_CRS)
    out["filtered"] = 1
    return out.to_crs(EXPORT_CRS)[CONNECTIVITY_COLS]


def slope(segments: gpd.GeoDataFrame, run, row) -> gpd.GeoDataFrame:
    """Pente par segment depuis le MNT de l'Excel (source_path / file_name du territoire).

    Ponts et tunnels corrigés si CORRECT_STRUCTURES[run.network] (network_slope.py).
    """
    raster_path = run.input_path(str(row[run.col("source_path")]), str(row[run.col("file_name")]))
    if not raster_path.exists():
        raise FileNotFoundError(f"MNT introuvable : {raster_path}")
    structures = load_run_structures(run) if CORRECT_STRUCTURES.get(run.network, False) else None
    print(f"MNT : {raster_path} · correction ponts / tunnels : {structures is not None}")
    out = compute_segment_slope(segments, str(raster_path), crs_meter_epsg=OPERATION_CRS,
                                length_col="length", structures=structures)
    out["pente"] = out["slope_pct_abs_smoothed"]
    out["pente_brute"] = out["slope_pct_abs"]
    out["filtered"] = out["pente"].notna().astype(int)
    print(out["pente"].describe().to_string())
    out = out.to_crs(EXPORT_CRS)
    return out[[c for c in SLOPE_COLS if c in out.columns]]
