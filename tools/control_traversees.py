# control_traversees.py
"""Contrôle du score traversées de la marche (n'alimente pas l'indice).

Recalcule, avec l'implémentation de référence (sjoin "within"), les comptages que la
boucle V3 de 2_2 produit avec how="count_rectangle", puis le score dérivé : mêmes règles
de sélection (lib/attributes/n_traversees.py), même rectangle (feature_to_network.segment_rectangles),
même score (lib/attributes/traversees.py, crossing_score_table). Marche seulement : le vélo utilise
la coupure.

Entrées : step-1/step1_all_segments, step-1/vitesse_edges, step-0/crossing_nodes,
          ligne n_traversees de l'Excel marche (buffer_size_<T>, extend_m_<T>)
Sorties : Data/output/walk/{T}/traversees_control/
          traversees_control_segments.parquet, traversees_segments.gpkg,
          traversees_crossings_retenues.gpkg, traversees_rectangles.gpkg (si --rectangles)

Usage, depuis la racine du dépôt :
    python tools/control_traversees.py
    python tools/control_traversees.py --rectangles
"""
from __future__ import annotations

import argparse

import geopandas as gpd
import numpy as np
import pandas as pd

import config
from config import OPERATION_CRS
from lib import attributs_info
from lib.attributes.n_traversees import filter_crossings, load_crossings
from lib.attributes.traversees import crossing_score_table
from lib.feature_to_network import segment_rectangles
from lib.network_segment import load_segments
from lib.speed import load_speed

CTRL_COLS = ["segment_id", "edge_id", "speed_kph", "vitesse_classe", "n_traversees",
             "n_traversees_feux", "besoin_traversee", "offre_traversee", "traversees"]


def count_crossings(segments, crossings, half_width, extend):
    """Traversées à l'intérieur (within) du rectangle de chaque segment."""
    rect = gpd.GeoDataFrame(geometry=segment_rectangles(segments, half_width, extend))
    hits = gpd.sjoin(crossings, rect, how="inner", predicate="within")
    n_all = hits.groupby("index_right").size()
    n_sig = hits.loc[hits["is_signal"]].groupby("index_right").size()
    res = pd.DataFrame(index=segments.index)
    res["n_traversees"] = n_all.reindex(res.index, fill_value=0).astype(int)
    res["n_traversees_feux"] = n_sig.reindex(res.index, fill_value=0).astype(int)
    return res, rect


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rectangles", action="store_true", help="Écrire aussi les rectangles (lourd)")
    args = parser.parse_args()

    run = config.run("walk")
    row = attributs_info.get_row(attributs_info.load(run), "n_traversees")
    half_width = float(row[run.col("buffer_size")])
    ext = row.get(run.col("extend_m"), np.nan)
    extend = float(ext) if pd.notna(ext) else 0.0
    print(f"Rectangle : demi-largeur {half_width} m, prolongement {extend} m à chaque bout")

    seg = load_segments(run)[["segment_id", "edge_id", "geometry"]].copy()
    seg = seg.merge(load_speed(run), on="edge_id", how="left")
    print(f"Segments sans vitesse : {int(seg['speed_kph'].isna().sum()):,} / {len(seg):,}")

    crossings = filter_crossings(load_crossings(run.step_dir(0, create=False) / "crossing_nodes.parquet", OPERATION_CRS))
    counts, rectangles = count_crossings(seg, crossings, half_width, extend)
    seg = seg.join(counts)
    tab = crossing_score_table(seg["speed_kph"], seg["n_traversees"], seg["n_traversees_feux"])
    seg = seg.join(tab.rename(columns={"besoin": "besoin_traversee", "offre": "offre_traversee",
                                       "score": "traversees"}))

    print("\nClasses de vitesse (segments) :")
    print(seg["vitesse_classe"].value_counts(dropna=False).to_string())
    print(f"\nSegments avec ≥ 1 traversée : {int((seg['n_traversees'] > 0).sum()):,}")
    print("\nScore moyen par classe :")
    print(seg.groupby("vitesse_classe")[["traversees", "offre_traversee"]].mean().round(3).to_string())

    out = run.output_dir / "traversees_control"
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(seg[CTRL_COLS]).to_parquet(out / "traversees_control_segments.parquet", index=False)
    seg[CTRL_COLS + ["geometry"]].to_file(out / "traversees_segments.gpkg", driver="GPKG")
    crossings.to_file(out / "traversees_crossings_retenues.gpkg", driver="GPKG")
    if args.rectangles:
        gpd.GeoDataFrame(seg[CTRL_COLS].copy(), geometry=rectangles.geometry.values,
                         crs=OPERATION_CRS).to_file(out / "traversees_rectangles.gpkg", driver="GPKG")
    print(f"\nContrôle traversées exporté dans {out}")


if __name__ == "__main__":
    main()
