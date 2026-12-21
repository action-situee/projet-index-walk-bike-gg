# attributes_common.py
"""Briques communes à la préparation des attributs (modules de lib/attributes/).

Chaque fonction de préparation a la signature `prepare(run, row, ctx) -> GeoDataFrame` :
  - run : config.Run ; row : ligne de l'Excel ; ctx : PrepContext (prepare_attributes.py),
    qui donne les fichiers sources (ctx.files), les segments (ctx.segments), l'AOI et les
    sorties des dépendances ;
  - elle rend la couche dans le format attendu par les méthodes `how` de 2_2, en
    OPERATION_CRS, avec la colonne `filtered` (1 = gardé par le filtre de l'Excel, appliqué en 2_2).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import rasterio
import shapely

from config import OPERATION_CRS
from lib.io_utils import clean_any_geom


class MissingSource(FileNotFoundError):
    """Fichier source absent (l'attribut est sauté, le reste continue)."""


class NotReady(RuntimeError):
    """Attribut dont la méthode n'est pas encore définie pour ce réseau (sauté)."""


# --- Lecture --------------------------------------------------------------------
def require(path: Path) -> Path:
    if not Path(path).exists():
        raise MissingSource(f"fichier introuvable : {path}")
    return Path(path)


def gpkg_layers(path: Path) -> list[str]:
    return [name for name, _ in pyogrio.list_layers(path)]


def read_vector(path: Path, layer: str | None = None, *, encoding: str | None = None) -> gpd.GeoDataFrame:
    """Lit parquet / gpkg / shp / geojson (dossier shapefile accepté). Pour un gpkg à plusieurs
    couches, `layer` est obligatoire ; pour un gpkg à une couche, il est ignoré s'il n'existe pas."""
    path = require(path)
    if path.suffix.lower() == ".parquet":
        return gpd.read_parquet(path)
    kwargs = {}
    if path.suffix.lower() == ".gpkg":
        layers = gpkg_layers(path)
        if layer in layers:
            kwargs["layer"] = layer
        elif len(layers) > 1:
            raise MissingSource(f"couche {layer!r} absente de {path.name} (couches : {layers})")
    elif encoding:
        kwargs["encoding"] = encoding
    return gpd.read_file(path, **kwargs)


def clean(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """OPERATION_CRS, géométries réparées (buffer(0)), géométries vides retirées."""
    gdf = gdf.to_crs(OPERATION_CRS)
    gdf["geometry"] = gdf["geometry"].apply(clean_any_geom)
    return gdf[gdf.geometry.notna()].copy()


def read_source(run, row, ctx, *, index: int = 0, layer: str | None = None,
                encoding: str | None = None) -> gpd.GeoDataFrame:
    """Fichier n° `index` de la ligne, couche `layer` (défaut : meta_attribute), nettoyé."""
    files = ctx.files
    if len(files) <= index:
        raise MissingSource(f"{row['attribute']} : fichier n° {index + 1} manquant dans {run.col('file_name')}")
    layer = layer or row.get("meta_attribute")
    return clean(read_vector(files[index], layer, encoding=encoding))


def generic(run, row, ctx, **read_kwargs) -> gpd.GeoDataFrame:
    """Couche source telle quelle, toutes les entités gardées (filtered = 1)."""
    gdf = read_source(run, row, ctx, **read_kwargs)
    gdf["filtered"] = 1
    return gdf


def keep_values(gdf: gpd.GeoDataFrame, column: str, values) -> gpd.GeoDataFrame:
    """filtered = 1 si gdf[column] ∈ values (0 sinon, ou si la colonne manque)."""
    gdf["filtered"] = gdf[column].isin(set(values)).astype(int) if column in gdf.columns else 0
    return gdf


# --- Résultats calculés sur les segments ----------------------------------------
def on_segments(ctx, values: pd.DataFrame) -> gpd.GeoDataFrame:
    """Résultat par segment (index = celui de ctx.segments) -> couche segment_id + valeurs + géométrie."""
    seg = ctx.segments
    out = gpd.GeoDataFrame(pd.concat([seg[["segment_id"]], values], axis=1),
                           geometry=seg.geometry, crs=seg.crs)
    if "filtered" not in out.columns:
        out["filtered"] = 1
    return out


# --- Rasters -> points (méthode « raster » de 2_2) ------------------------------
def raster_points(path: Path, value_name: str, *, nodata_default=-9999, every: int = 1,
                  grid_step: tuple[int, int] | None = None, scale: float | None = None,
                  keep_raw: str | None = None) -> gpd.GeoDataFrame:
    """Centres des pixels valides en points, valeur dans `value_name`.

    every     : garde un pixel valide sur `every` (ordre ligne par ligne, comme l'ancien 2_1)
    grid_step : (pas_y, pas_x) : garde une ligne sur pas_y et une colonne sur pas_x
    scale     : valeur multipliée par `scale` ; la valeur brute va dans `keep_raw` si donné
    """
    with rasterio.open(require(path)) as src:
        data = src.read(1)
        nodata = src.nodata if src.nodata is not None else nodata_default
        valid = data != nodata
        if grid_step:
            grid = np.zeros_like(valid, dtype=bool)
            grid[::grid_step[0], ::grid_step[1]] = True
            valid &= grid
        rows, cols = np.where(valid)
        if every > 1:
            rows, cols = rows[::every], cols[::every]
        xs, ys = rasterio.transform.xy(src.transform, rows, cols)
        vals = data[rows, cols]
        cols_out = {value_name: vals * scale if scale else vals}
        if keep_raw:
            cols_out[keep_raw] = vals
        gdf = gpd.GeoDataFrame({**cols_out, "filtered": 1}, geometry=gpd.points_from_xy(xs, ys), crs=src.crs)
    return gdf.to_crs(OPERATION_CRS)


def raster_classes_points(path: Path, *, class_col: str, value_col: str, sample_step: int = 1,
                          n_classes: int = 7) -> gpd.GeoDataFrame:
    """Raster de classes 1..n_classes (ex. bruit ORHANE) -> points, valeur normalisée 0..1."""
    with rasterio.open(require(path)) as src:
        data = src.read(1)
        nodata = src.nodata if src.nodata is not None else 0
        if np.isnan(nodata):
            valid = np.isfinite(data)
        else:
            valid = (data != nodata) & np.isfinite(data)
        if sample_step > 1:
            grid = np.zeros_like(valid)
            grid[::sample_step, ::sample_step] = True
            valid &= grid
        rows, cols = np.where(valid)
        xs, ys = rasterio.transform.xy(src.transform, rows, cols)
        classes = data[rows, cols]
        unexpected = np.setdiff1d(np.unique(classes), np.arange(1, n_classes + 1))
        if unexpected.size:
            raise ValueError(f"Valeurs inattendues dans {path} : {unexpected[:10]} "
                             f"— le raster doit contenir les classes 1 à {n_classes}.")
        classes = classes.astype("int8")
        gdf = gpd.GeoDataFrame({
            class_col: classes,
            value_col: ((classes - 1) / (n_classes - 1)).astype("float32"),
            "filtered": 1,
        }, geometry=gpd.points_from_xy(xs, ys), crs=src.crs)
    return gdf.to_crs(OPERATION_CRS)


# --- Couverture du sol (canopée, environnement ouvert naturel) ------------------
def land_cover_classes(path: Path, classes: list[str], perimetre: gpd.GeoDataFrame, *,
                       class_column: str = "vegetation", layer: str | None = None) -> gpd.GeoDataFrame:
    """Polygones des classes demandées d'un gpkg de couverture du sol, découpés au périmètre.

    Lève une erreur si une classe demandée n'existe pas dans la couche (faute de frappe).
    Colonne `classe`, OPERATION_CRS.
    """
    path = require(path)
    layers = gpkg_layers(path)
    if layer is None:
        if len(layers) != 1:
            raise ValueError(f"Plusieurs couches dans {path} : {layers} — précisez-en une.")
        layer = layers[0]
    classes_df = pyogrio.read_dataframe(
        path, read_geometry=False,
        sql=f'SELECT "{class_column}" AS classe, COUNT(*) AS n FROM "{layer}" GROUP BY "{class_column}" ORDER BY n DESC',
    )
    available = classes_df["classe"].dropna().astype(str).tolist()
    unknown = [c for c in classes if c not in available]
    if unknown:
        raise ValueError(f"Classes absentes de {path.name} : {unknown}. Valeurs disponibles : {available}")

    perimetre_geom = shapely.make_valid(perimetre.to_crs(OPERATION_CRS).union_all())
    gpkg_crs = pyogrio.read_info(path, layer=layer)["crs"]
    bbox = tuple(gpd.GeoSeries([perimetre_geom], crs=OPERATION_CRS).to_crs(gpkg_crs).total_bounds)
    quoted = ", ".join("'" + c.replace("'", "''") + "'" for c in classes)
    gdf = pyogrio.read_dataframe(path, layer=layer, columns=[class_column],
                                 where=f'"{class_column}" IN ({quoted})', bbox=bbox,
                                 use_arrow=importlib.util.find_spec("pyarrow") is not None)
    gdf = gdf.rename(columns={class_column: "classe"})

    def _polys(g):
        g["geometry"] = shapely.make_valid(g.geometry.values)
        g = g.explode(index_parts=False, ignore_index=True)
        return g[g.geom_type.isin(["Polygon", "MultiPolygon"]) & ~g.is_empty].copy()

    gdf = _polys(gdf).to_crs(OPERATION_CRS)
    gdf = _polys(gpd.clip(gdf, perimetre_geom))
    gdf["filtered"] = 1      # la sélection par classe est faite à la lecture
    return gdf
