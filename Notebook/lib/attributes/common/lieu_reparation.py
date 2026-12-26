# lieu_reparation.py
"""
Attribut vélo `lieu_reparation` (classe équipement, favorable).

Lieux : magasins de vélos (couche OSM `service_velo`, shop=bicycle, sauf service:bicycle:repair=no)
et bornes de réparation en libre-service (couche `borne_reparation`, amenity=bicycle_repair_station).

Score par segment = max sur les types de lieux de  poids_type × f(distance au lieu le plus proche de ce type),
distance euclidienne entre la géométrie du segment et le point (EPSG:2056), avec
  - "lineaire"    : f(d) = max(0, 1 - d / PORTEE_M)
  - "exponentiel" : f(d) = exp(-d / TAU_M) si d <= PORTEE_M, sinon 0
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import geopandas as gpd

from config import OPERATION_CRS

CRS = OPERATION_CRS   # depuis config.py
PORTEE_M = 1000.0
DECROISSANCE = "lineaire"          # "lineaire" | "exponentiel"
TAU_M = PORTEE_M / 3               # exponentiel : f(TAU) = 0,37 ; f(PORTEE) = 0,05
POIDS = {"magasin": 1.0, "borne": 1.0}
# Couches du gpkg OSM de step-0 (file_name de l'Excel)
LAYER_MAGASINS = "service_velo"
LAYER_BORNES = "borne_reparation"


def load_lieux(gpkg_path: str, layer_magasins: str = "service_velo",
               layer_bornes: str = "borne_reparation") -> gpd.GeoDataFrame:
    """Points des lieux de réparation, colonne `type_lieu` ('magasin' | 'borne'), EPSG:2056."""
    mag = gpd.read_file(gpkg_path, layer=layer_magasins)
    if "service:bicycle:repair" in mag.columns:
        mag = mag[mag["service:bicycle:repair"].astype(str).str.lower() != "no"]
    bor = gpd.read_file(gpkg_path, layer=layer_bornes)
    out = pd.concat([mag.assign(type_lieu="magasin"), bor.assign(type_lieu="borne")], ignore_index=True)
    out = gpd.GeoDataFrame(out[["osmid", "type_lieu", "geometry"]], geometry="geometry", crs=mag.crs).to_crs(CRS)
    out["geometry"] = out.geometry.representative_point()      # polygones éventuels -> point
    return out


def decay(d, portee_m=PORTEE_M, mode=DECROISSANCE, tau_m=TAU_M):
    d = np.asarray(d, dtype=float)
    if mode == "lineaire":
        f = 1.0 - d / portee_m
    elif mode == "exponentiel":
        f = np.exp(-d / tau_m)
    else:
        raise ValueError(f"décroissance inconnue : {mode!r} (lineaire | exponentiel)")
    return np.where(np.isfinite(d) & (d <= portee_m), np.clip(f, 0, 1), 0.0)


def compute_lieu_reparation(segments: gpd.GeoDataFrame, lieux: gpd.GeoDataFrame, *,
                            portee_m=PORTEE_M, mode=DECROISSANCE, tau_m=TAU_M, poids=None,
                            verbose=True) -> pd.DataFrame:
    poids = {**POIDS, **(poids or {})}
    seg = gpd.GeoDataFrame(geometry=segments.to_crs(CRS).geometry.values, index=segments.index, crs=CRS)
    out = pd.DataFrame(index=segments.index)
    scores = []
    for t in sorted(lieux["type_lieu"].unique()):
        pts = lieux.loc[lieux["type_lieu"] == t, ["geometry"]]
        j = gpd.sjoin_nearest(seg, pts, how="left", distance_col="d", max_distance=portee_m)
        d = j.loc[~j.index.duplicated(), "d"].reindex(seg.index)
        out[f"lieu_reparation_dist_{t}_m"] = d.to_numpy()
        s = poids.get(t, 1.0) * decay(d.to_numpy(), portee_m, mode, tau_m)
        scores.append(s)
    out["lieu_reparation_score"] = np.max(np.vstack(scores), axis=0) if scores else 0.0

    if verbose:
        L = segments.to_crs(CRS).length
        s = out["lieu_reparation_score"]
        print(f"Lieux : {lieux['type_lieu'].value_counts().to_dict()} | portée {portee_m:g} m, décroissance {mode}"
              + (f" (tau {tau_m:g} m)" if mode == "exponentiel" else "") + f", poids {poids}")
        print(f"Score > 0 : {int((s > 0).sum()):,} segments ({L[s > 0].sum() / L.sum():.1%} des km) ; "
              f"moyenne parmi eux {s[s > 0].mean():.2f}")
    return out


# =============================================================================
# Préparation (1_1)
# =============================================================================

DEPENDS = ["segments"]


def prepare_bike(run, row, ctx) -> gpd.GeoDataFrame:
    from lib import attributes_common as ac
    lieux = load_lieux(str(ac.require(ctx.files[0])), LAYER_MAGASINS, LAYER_BORNES)
    return ac.on_segments(ctx, compute_lieu_reparation(ctx.segments, lieux))
