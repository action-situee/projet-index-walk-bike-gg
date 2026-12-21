# compare_step0.py
"""Compare les sorties de l'étape 0 du refacto avec celles de projet_pieton_gg.

Nouveau   : Data/output/{network}/{T}/step-0            (ce dépôt, config.OUTPUT_ROOT)
Référence : {INPUT_ROOT}/network{T}                      (graphes de l'ancien 0_1)
            {INPUT_ROOT}/attributs/{T}/osm/osm_attributes.gpkg  (gpkg partagé de l'ancien 0_2)

Affiche, par réseau : nombre d'arêtes et de nœuds, colonnes ajoutées ou disparues,
km par classe, et nombre d'objets par couche du gpkg d'attributs.
Ne modifie aucun fichier.

Usage, depuis la racine du dépôt (INDEX_INPUT_ROOT pointant sur projet_pieton_gg/Data/input) :
    python tools/compare_step0.py
    python tools/compare_step0.py --network bike
    python tools/compare_step0.py --ref-dir /chemin/vers/networkGG --ref-gpkg /chemin/osm_attributes.gpkg
"""
from __future__ import annotations

import argparse
from pathlib import Path

import geopandas as gpd
import pandas as pd

import config
from config import OPERATION_CRS

CLASS_COLS = {"walk": ["walk_class", "walk_role"], "bike": ["infra_bike", "infra_cyclable"]}
CROSSING_NAMES = {"new": "crossing_nodes", "ref": "walk_crossing_nodes"}


def read_layer(folder: Path, stem: str) -> gpd.GeoDataFrame | None:
    for ext in ("parquet", "gpkg", "geojson"):
        path = folder / f"{stem}.{ext}"
        if path.exists():
            return gpd.read_parquet(path) if ext == "parquet" else gpd.read_file(path)
    return None


def km_by(gdf: gpd.GeoDataFrame, col: str) -> pd.Series:
    if gdf is None or col not in gdf.columns:
        return pd.Series(dtype=float)
    length = gdf.to_crs(OPERATION_CRS).length / 1000
    return length.groupby(gdf[col].astype(str)).sum()


def compare_table(name: str, new, ref) -> None:
    print(f"\n--- {name}")
    if new is None or ref is None:
        print(f"  nouveau : {'absent' if new is None else len(new)} · référence : {'absent' if ref is None else len(ref)}")
        return
    diff = len(new) - len(ref)
    print(f"  lignes : nouveau {len(new):,} · référence {len(ref):,} · écart {diff:+,} ({diff / max(len(ref), 1):+.2%})")
    added = sorted(set(new.columns) - set(ref.columns))
    removed = sorted(set(ref.columns) - set(new.columns))
    if added:
        print(f"  colonnes ajoutées   : {added}")
    if removed:
        print(f"  colonnes disparues  : {removed}")


def compare_classes(network: str, new, ref) -> None:
    for col in CLASS_COLS[network]:
        a, b = km_by(new, col), km_by(ref, col)
        if a.empty and b.empty:
            continue
        df = pd.DataFrame({"nouveau_km": a, "reference_km": b}).fillna(0)
        df["ecart_km"] = df["nouveau_km"] - df["reference_km"]
        print(f"\n  km par {col} :")
        print(df.round(1).sort_values("reference_km", ascending=False).to_string())


def compare_gpkg(new_gpkg: Path, ref_gpkg: Path) -> None:
    import pyogrio

    print(f"\n--- osm_attributes.gpkg\n  nouveau   : {new_gpkg}\n  référence : {ref_gpkg}")
    if not new_gpkg.exists() or not ref_gpkg.exists():
        print("  un des deux fichiers est absent")
        return
    def counts(path):
        return {row[0]: pyogrio.read_info(path, layer=row[0])["features"] for row in pyogrio.list_layers(path)}
    a, b = counts(new_gpkg), counts(ref_gpkg)
    df = pd.DataFrame({"nouveau": pd.Series(a), "reference": pd.Series(b)})
    df["ecart"] = df["nouveau"] - df["reference"]
    print(df.to_string())
    print("  (référence = gpkg partagé walk + bike : une couche absente du nouveau gpkg "
          "appartient à l'autre réseau ou a été supprimée)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--network", choices=config.NETWORKS, help="Un seul réseau (défaut : les deux)")
    parser.add_argument("--ref-dir", type=Path, help=f"Graphes de référence (défaut : INPUT_ROOT/network{config.TERRITORY})")
    parser.add_argument("--ref-gpkg", type=Path, help="gpkg d'attributs de référence")
    args = parser.parse_args()

    T = config.TERRITORY
    ref_dir = args.ref_dir or config.INPUT_ROOT / f"network{T}"
    ref_gpkg = args.ref_gpkg or config.INPUT_ROOT / "attributs" / T / "osm" / "osm_attributes.gpkg"
    for network in ([args.network] if args.network else config.NETWORKS):
        run = config.run(network, verbose=False)
        new_dir = run.step_dir(0, create=False)
        print(f"\n================ {network} · {T} ================\n  nouveau   : {new_dir}\n  référence : {ref_dir}")
        edges_new = read_layer(new_dir, f"{network}_edges_graph")
        edges_ref = read_layer(ref_dir, f"{network}_edges_graph")
        compare_table(f"{network}_edges_graph", edges_new, edges_ref)
        compare_classes(network, edges_new, edges_ref)
        compare_table(f"{network}_nodes_graph", read_layer(new_dir, f"{network}_nodes_graph"),
                      read_layer(ref_dir, f"{network}_nodes_graph"))
        compare_table("crossing_nodes", read_layer(new_dir, CROSSING_NAMES["new"]),
                      read_layer(ref_dir, CROSSING_NAMES["ref"]))
        compare_gpkg(new_dir / "osm_attributes.gpkg", ref_gpkg)


if __name__ == "__main__":
    main()
