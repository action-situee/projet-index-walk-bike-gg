# io_utils.py
"""Lecture, nettoyage et export de couches, communs à tous les notebooks."""
from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry.base import BaseGeometry

from config import EXPORT_CRS

# Paramètres
DEFAULT_SAVE_FORMATS = ["csv"]   # save_attribute : formats si la colonne save_format de l'Excel est vide
SAVE_SUBDIRS = {                 # sous-dossier de step-N par format
    "parquet": "parquet_attributs",
    "gpkg": "gpkg_attributs",
    "csv": "csv_attributs",
}


# --- Géométries ----------------------------------------------------------------
def clean_any_geom(geom):
    """Répare une géométrie invalide par buffer(0) ; garde l'originale si la réparation la vide."""
    if geom is None:
        return None
    if not isinstance(geom, BaseGeometry):
        return None
    if geom.is_valid:
        return geom
    try:
        fixed = geom.buffer(0)
        if fixed is None or fixed.is_empty:
            return geom
        return fixed
    except Exception:
        return geom


def clean_geometries(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """clean_any_geom sur toute la couche, puis retrait des géométries nulles."""
    gdf = gdf.copy()
    gdf["geometry"] = gdf["geometry"].apply(clean_any_geom)
    return gdf[gdf.geometry.notna()].copy()


# --- Lecture -------------------------------------------------------------------
def read_optional_gdf(path: Path, label: str) -> gpd.GeoDataFrame | None:
    """Charge une couche si elle existe, sinon retourne None sans bloquer le notebook."""
    path = Path(path)
    if not path.exists():
        print(f"{label}: fichier absent ({path})")
        return None
    try:
        gdf = gpd.read_file(path)
    except Exception as exc:
        print(f"{label}: lecture impossible ({exc})")
        return None
    print(f"{label}: {len(gdf):,} objets chargés")
    return gdf


def resolve_layer(path: str, layer):
    """Couche à lire dans un fichier : `layer` si donnée, sinon l'unique couche du fichier."""
    import pyogrio

    if layer is not None:
        return layer
    layers = pyogrio.list_layers(path)
    if len(layers) != 1:
        raise ValueError(f"Plusieurs couches dans {path} : {layers[:, 0].tolist()} — précisez-en une.")
    return layers[0][0]


# --- Préparation à l'export ----------------------------------------------------
def normalize_object_columns(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Sérialise en JSON les listes, tuples, ensembles et dictionnaires (export GPKG)."""
    out = gdf.copy()
    for col in out.columns:
        if col == out.geometry.name or out[col].dtype != "object":
            continue
        out[col] = out[col].map(
            lambda value: json.dumps(list(value), ensure_ascii=False)
            if isinstance(value, (list, tuple, set))
            else json.dumps(value, ensure_ascii=False)
            if isinstance(value, dict)
            else value
        )
    return out


def safe_object_columns_for_parquet(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Normalise les colonnes object mixtes (ex. osmid liste/scalaire) pour l'export parquet."""
    out = gdf.copy()
    for col in out.columns:
        if col == out.geometry.name:
            continue
        if out[col].dtype == "object":
            has_list = out[col].apply(lambda v: isinstance(v, (list, tuple, set))).any()
            if has_list:
                out[col] = out[col].apply(
                    lambda v: None if not isinstance(v, (list, tuple, set)) and pd.isna(v)
                    else json.dumps(list(v)) if isinstance(v, (list, tuple, set)) else json.dumps([v])
                )
            else:
                out[col] = out[col].apply(lambda v: None if pd.isna(v) else str(v))
    return out


# --- Export --------------------------------------------------------------------
def export_gdf(gdf: gpd.GeoDataFrame, stem: str, export_formats: list[str], output_dir: Path,
               export_crs: str = EXPORT_CRS) -> None:
    """Export multi-formats (parquet, geojson, gpkg) dans le CRS d'export."""
    from lib.geo_utils import to_crs

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    gdf_export = to_crs(gdf, export_crs)
    if "parquet" in export_formats:
        safe_object_columns_for_parquet(gdf_export).to_parquet(output_dir / f"{stem}.parquet", index=False)
    if "geojson" in export_formats:
        gdf_export.to_file(output_dir / f"{stem}.geojson", driver="GeoJSON")
    if "gpkg" in export_formats:
        gdf_export.to_file(output_dir / f"{stem}.gpkg", driver="GPKG")


def export_layer_gpkg(gdf: gpd.GeoDataFrame | None, gpkg_path: Path, layer: str, source: str = "",
                      log: list | None = None, export_crs: str = EXPORT_CRS) -> None:
    """Écrit / remplace UNE couche du gpkg ; les autres couches sont conservées.

    log : liste optionnelle où ajouter {"layer", "source", "n", "exported"} (contrôle final de 0_2).
    """
    if gdf is None or gdf.empty:
        if log is not None:
            log.append({"layer": layer, "source": source, "n": 0, "exported": False})
        print(f"⚠️ {layer}: 0 objet ({source}) — couche NON écrite, une ancienne version peut subsister")
        return
    out = normalize_object_columns(gdf).to_crs(export_crs)
    out.to_file(gpkg_path, layer=layer, driver="GPKG", mode="w")   # mode w = cette couche seulement
    if log is not None:
        log.append({"layer": layer, "source": source, "n": len(out), "exported": True})
    print(f"{layer}: {len(out):,} objets exportés ({source})")


def save_attribute(gdf: gpd.GeoDataFrame, attribute: str, row, run, *, step: int = 2,
                   enabled: bool = True, clean_geometries_first: bool = False) -> None:
    """Enregistre une couche d'attribut filtrée dans step-N/<format>_attributs/<attribute>.<ext>.

    Les formats viennent de la colonne `save_format` de l'Excel (liste séparée par des
    virgules : parquet, gpkg, csv) ; DEFAULT_SAVE_FORMATS si elle est vide.
    """
    if clean_geometries_first:
        gdf = gdf.copy()
        gdf["geometry"] = gdf["geometry"].apply(
            lambda geom: geom.buffer(0) if geom is not None and not geom.is_valid else geom
        )
        print("Geometries cleaned")
    if not enabled:
        print("Note : Save option is disabled.")
        return

    raw = str(row.get("save_format", "") or "")
    formats = [f.strip().lower() for f in raw.split(",") if f.strip() and f.strip().lower() != "nan"]
    formats = formats or list(DEFAULT_SAVE_FORMATS)
    base = run.step_dir(step)

    for fmt in formats:
        key = "gpkg" if fmt == "geopackage" else fmt
        try:
            if key not in SAVE_SUBDIRS:
                print(f"Warning: Unknown save format '{fmt}' for attribute {attribute}. Data saved as csv.")
                key = "csv"
            dirpath = base / SAVE_SUBDIRS[key]
            dirpath.mkdir(parents=True, exist_ok=True)
            if key == "parquet":
                gdf.to_parquet(dirpath / f"{attribute}.parquet")
            elif key == "gpkg":
                gdf.to_file(dirpath / f"{attribute}.gpkg", driver="GPKG")
            else:
                gdf.to_csv(dirpath / f"{attribute}.csv", index=False)
            print(f"Filtered data saved for attribute: {attribute} in format: {key}")
        except Exception as e:
            print(f"Error saving {attribute} as {fmt}: {e}")
