# prepare_osm_local.py
"""Prépare les extraits OSM locaux d'un territoire (config.OSM_SOURCE = "local").

Entrée  : Data/input/osm_raw/{T}.osm.pbf, extrait OSM du territoire
          (ou --extract-from : extrait plus large découpé au périmètre du territoire)
Sorties : les deux fichiers de territories.py, clé "osm_files" :
          {T}_clean.osm    variante "full"    (notebooks 0_2)
          {T}_network.osm  variante "network" (notebooks 0_1)

full    : tout le fichier, en XML, sans les relations qu'OSMnx ne sait pas lire
          (relations autres que multipolygon, ou dont un membre manque).
network : ways highway=* ou public_transport=* avec leurs nœuds, plus les nœuds
          isolés portant highway, crossing, traffic_signals, barrier,
          traffic_calming ou public_transport. Pas de relations.

Le territoire par défaut est celui de config.py ; le périmètre de --extract-from est
le shapefile du territoire (territories.py, clé "aoi_shapefile"). --extract-from
demande l'outil osmium en ligne de commande (brew install osmium-tool).

Usage, depuis la racine du dépôt (venv du clone activé) :
    python tools/prepare_osm_local.py
    python tools/prepare_osm_local.py --territory GE --extract-from ~/Downloads/suisse.osm.pbf
    python tools/prepare_osm_local.py --only network --force
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import osmium

import config
from config import OPERATION_CRS
from territories import TERRITORY_CONFIG

NETWORK_WAY_KEYS = ("highway", "public_transport")
NETWORK_NODE_KEYS = ("highway", "crossing", "traffic_signals", "barrier",
                     "traffic_calming", "public_transport")
EXTRACT_BUFFER_M = 500.0   # marge autour du périmètre pour --extract-from


# --------------------------------------------------
# 0 · Découpage optionnel d'un extrait plus large
# --------------------------------------------------
def extract_perimeter(src: Path, dst: Path, aoi_path: Path, buffer_m: float) -> None:
    import geopandas as gpd

    osmium_cli = shutil.which("osmium")
    if osmium_cli is None:
        sys.exit("osmium (osmium-tool) introuvable : brew install osmium-tool / apt install osmium-tool")

    aoi = gpd.read_file(aoi_path)
    if aoi.crs is None:
        aoi = aoi.set_crs("EPSG:4326")
    aoi = aoi.to_crs(OPERATION_CRS)
    poly = aoi.geometry.union_all() if hasattr(aoi.geometry, "union_all") else aoi.geometry.unary_union
    if buffer_m:
        poly = poly.buffer(buffer_m)
    aoi = gpd.GeoDataFrame(geometry=[poly], crs=OPERATION_CRS).to_crs("EPSG:4326")

    with tempfile.TemporaryDirectory() as tmp:
        poly_path = Path(tmp) / "aoi.geojson"
        aoi.to_file(poly_path, driver="GeoJSON")
        cmd = [osmium_cli, "extract", "--polygon", str(poly_path), "--strategy", "complete_ways",
               "--overwrite", "-o", str(dst), str(src)]
        print("  " + " ".join(cmd))
        subprocess.run(cmd, check=True)


# --------------------------------------------------
# 1 · Variante "full" : XML lisible par OSMnx
# --------------------------------------------------
class WayIds(osmium.SimpleHandler):
    """Passe 1 : liste des ways présents dans le fichier."""
    def __init__(self):
        super().__init__()
        self.ids = set()

    def way(self, w):
        self.ids.add(w.id)


class Cleaner(osmium.SimpleHandler):
    """Passe 2 : copie tout sauf les relations incomplètes ou non multipolygones."""
    def __init__(self, writer, way_ids):
        super().__init__()
        self.writer = writer
        self.way_ids = way_ids
        self.kept = self.dropped_type = self.dropped_incomplete = 0

    def node(self, n):
        self.writer.add_node(n)

    def way(self, w):
        self.writer.add_way(w)

    def relation(self, r):
        if r.tags.get("type") != "multipolygon":
            self.dropped_type += 1
            return
        if all(m.type == "w" and m.ref in self.way_ids for m in r.members):
            self.writer.add_relation(r)
            self.kept += 1
        else:
            self.dropped_incomplete += 1


def build_clean(src: Path, dst: Path) -> None:
    ways = WayIds()
    ways.apply_file(str(src))
    print(f"  {len(ways.ids):,} ways trouvés")

    dst.unlink(missing_ok=True)
    writer = osmium.SimpleWriter(str(dst))
    try:
        cleaner = Cleaner(writer, ways.ids)
        cleaner.apply_file(str(src))
    finally:
        writer.close()

    print(f"  Relations gardées : {cleaner.kept:,}")
    print(f"  Supprimées (pas multipolygone) : {cleaner.dropped_type:,}")
    print(f"  Supprimées (membre manquant) : {cleaner.dropped_incomplete:,}")


# --------------------------------------------------
# 2 · Variante "network" : réseau marche / vélo et nœuds utiles
# --------------------------------------------------
def _has_any(tags, keys) -> bool:
    return any(k in tags for k in keys)


class NetworkWays(osmium.SimpleHandler):
    """Passe 1 : ways du réseau et nœuds qu'ils référencent."""
    def __init__(self):
        super().__init__()
        self.way_ids = set()
        self.node_refs = set()

    def way(self, w):
        if _has_any(w.tags, NETWORK_WAY_KEYS):
            self.way_ids.add(w.id)
            self.node_refs.update(n.ref for n in w.nodes)


class NetworkWriter(osmium.SimpleHandler):
    """Passe 2 : écrit les nœuds utiles puis les ways retenus."""
    def __init__(self, writer, sel: NetworkWays):
        super().__init__()
        self.writer = writer
        self.sel = sel
        self.n_nodes = self.n_ways = 0

    def node(self, n):
        if n.id in self.sel.node_refs or _has_any(n.tags, NETWORK_NODE_KEYS):
            self.writer.add_node(n)
            self.n_nodes += 1

    def way(self, w):
        if w.id in self.sel.way_ids:
            self.writer.add_way(w)
            self.n_ways += 1


def build_network(src: Path, dst: Path) -> None:
    sel = NetworkWays()
    sel.apply_file(str(src))

    dst.unlink(missing_ok=True)
    writer = osmium.SimpleWriter(str(dst))
    try:
        handler = NetworkWriter(writer, sel)
        handler.apply_file(str(src))
    finally:
        writer.close()
    print(f"  Ways gardés : {handler.n_ways:,} · nœuds gardés : {handler.n_nodes:,}")


# --------------------------------------------------
# Main
# --------------------------------------------------
def _step(label: str, dst: Path, force: bool, func, *args) -> None:
    if dst.exists() and not force:
        print(f"[{label}] {dst.name} existe déjà, ignoré (--force pour régénérer)")
        return
    print(f"[{label}] {dst.name} ...")
    t0 = time.time()
    func(*args)
    print(f"[{label}] terminé en {time.time() - t0:.0f} s, {dst.stat().st_size / 1e6:,.0f} Mo")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--territory", default=config.TERRITORY, choices=sorted(TERRITORY_CONFIG),
                        help=f"Territoire (défaut : config.TERRITORY = {config.TERRITORY})")
    parser.add_argument("--pbf", type=Path, help="Extrait .osm.pbf du territoire (défaut : osm_raw/{T}.osm.pbf)")
    parser.add_argument("--extract-from", type=Path,
                        help="Extrait .osm.pbf plus large à découper au périmètre du territoire (osmium CLI)")
    parser.add_argument("--buffer-m", type=float, default=EXTRACT_BUFFER_M,
                        help=f"Marge autour du périmètre pour --extract-from (défaut {EXTRACT_BUFFER_M:.0f} m)")
    parser.add_argument("--aoi", type=Path, help="Périmètre pour --extract-from (défaut : celui du territoire)")
    parser.add_argument("--only", choices=["full", "network"], help="Ne générer qu'une variante")
    parser.add_argument("--force", action="store_true", help="Régénérer les fichiers existants")
    args = parser.parse_args()

    tcfg = TERRITORY_CONFIG[args.territory]
    outputs = {v: config.INPUT_ROOT / rel for v, rel in tcfg["osm_files"].items()}
    for path in outputs.values():
        path.parent.mkdir(parents=True, exist_ok=True)
    pbf = args.pbf or outputs["full"].parent / f"{args.territory}.osm.pbf"
    print(f"Territoire : {args.territory} ({tcfg['label']})")

    if args.extract_from:
        _step("extract", pbf, args.force, extract_perimeter, args.extract_from, pbf,
              args.aoi or config.INPUT_ROOT / tcfg["aoi_shapefile"], args.buffer_m)
    if not pbf.exists():
        sys.exit(f"Fichier introuvable : {pbf}\n"
                 f"Donner --pbf, ou --extract-from avec un extrait plus large (ex. Geofabrik).")

    if args.only in (None, "full"):
        _step("full", outputs["full"], args.force, build_clean, pbf, outputs["full"])
    if args.only in (None, "network"):
        _step("network", outputs["network"], args.force, build_network, pbf, outputs["network"])


if __name__ == "__main__":
    main()
