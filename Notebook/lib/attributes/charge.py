# charge.py
"""Attribut `charge` (charge de trafic motorisé), source différente selon le réseau.

Marche : raster de densité de trafic ; seuls les carreaux touchés par le réseau sont vectorisés
(méthode weighted_length de 2_2).
Vélo : plan de charges TIM (OFROU), lignes ; shapefile en Sphere Mercator mal déclaré, les deux
sens d'un même lien (NO) sont additionnés (méthode rectangle_weighted_mean de 2_2)."""
from __future__ import annotations

import geopandas as gpd
import pandas as pd

from config import OPERATION_CRS
from lib import attributes_common as ac

# Marche
WALK_VALUE_COLUMN = "charge"        # = value_column de l'Excel
WALK_DILATION_PIXELS = 1
WALK_SCALE = 1e6
# Vélo
BIKE_VALUE_COLUMN = "VOLVEHPR~1"    # = value_column de l'Excel
BIKE_TWO_WAY = True                 # additionne les deux sens d'un même lien (NO)
BIKE_SRC_CRS = "+proj=merc +R=6371000 +units=m +no_defs"

DEPENDS = {"walk": ["segments"]}


def prepare_walk(run, row, ctx):
    from lib.feature_to_network import raster_cells_touching_network
    gdf = raster_cells_touching_network(str(ac.require(ctx.files[0])), ctx.segments,
                                        value_column=WALK_VALUE_COLUMN,
                                        dilation_pixels=WALK_DILATION_PIXELS, keep_nodata=False)
    gdf = gdf.to_crs(OPERATION_CRS)
    gdf["filtered"] = 1
    gdf[f"{WALK_VALUE_COLUMN}_raw"] = gdf[WALK_VALUE_COLUMN]
    gdf[WALK_VALUE_COLUMN] = gdf[WALK_VALUE_COLUMN] * WALK_SCALE
    return gdf


def prepare_bike(run, row, ctx):
    gdf = gpd.read_file(ac.require(ctx.files[0]))
    vol_cols = [c for c in gdf.columns if c.upper().startswith("VOLVEHPR")]
    if len(vol_cols) != 1:
        raise ValueError(f"Colonne VOLVEHPRT(AP) introuvable ou ambiguë : {list(gdf.columns)}")
    col = BIKE_VALUE_COLUMN
    gdf = gdf.rename(columns={vol_cols[0]: col})
    gdf[col] = pd.to_numeric(gdf[col], errors="coerce")
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    gdf = (gdf.set_crs(BIKE_SRC_CRS, allow_override=True)
              .to_crs("+proj=longlat +R=6371000 +no_defs")
              .set_crs("EPSG:4326", allow_override=True)
              .to_crs(OPERATION_CRS))
    if BIKE_TWO_WAY:
        gdf = gdf.groupby("NO", as_index=False).agg(
            **{col: (col, "sum"), "n_sens": (col, "size"),
               "TYPENO": ("TYPENO", "first"), "geometry": ("geometry", "first")})
        gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs=OPERATION_CRS)
    gdf["filtered"] = gdf[col].notna().astype(int)
    return gdf
