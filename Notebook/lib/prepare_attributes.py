# prepare_attributes.py
"""Préparation de toutes les couches d'attributs d'un réseau (notebooks 1_1_walk et 1_1_bike).

    from lib.prepare_attributes import prepare_all
    controle = prepare_all(run)                     # tout
    controle = prepare_all(run, only=["canopee"])   # un attribut (et ce qui lui manque)

Pour chaque ligne de l'Excel traitée en 2_2 (include_in_index ou compute_step2 vrai, how
différent de « derived »), appelle le module <attribut>.py du territoire (prepare_<réseau> ou
prepare ; dossiers cherchés et ordre : lib/attributes/__init__.py) et écrit la couche :
  - step-1/attributs/<attribut>.parquet           lu par 2_2
  - step-1/attributs/attributs_<réseau>.gpkg      une couche par attribut, pour QGIS
tout en OPERATION_CRS (EPSG:2056).

Dépendances (DEPENDS de chaque module d'attribut) : ce dont un attribut a besoin est calculé et
exporté avant lui ; une dépendance circulaire arrête tout. Avec `only`, une dépendance déjà
présente sur disque est réutilisée, sinon elle est recalculée.

Un attribut en erreur (fichier manquant, méthode à définir...) est noté dans le tableau de
contrôle et n'arrête pas les autres ; ceux qui en dépendent sont sautés. Seule exception : un
attribut sans module arrête tout dès le départ.
"""
from __future__ import annotations

import time
import traceback
from pathlib import Path

import geopandas as gpd
import pandas as pd

from config import OPERATION_CRS
from lib import attributes_common as ac
from lib import attributs_info

# =============================================================================
# Paramètres
# =============================================================================
WRITE_GPKG = True            # couche dans attributs_<réseau>.gpkg (contrôle QGIS) en plus du parquet
RAISE_ERRORS = False         # True : la première erreur arrête prepare_all (avec la trace complète)
CONTROL_FILE = "controle.csv"
# Nœuds intermédiaires (pas des lignes de l'Excel) : calculés par PRODUCERS
#   segments : lus (1_0) ; vitesse_edges : calculée et exportée en step-1 ; ouvrages_osm : cache
INTERMEDIATE = ("segments", "vitesse_edges", "ouvrages_osm")
ALWAYS_PRODUCE = ("vitesse_edges",)   # produit à chaque run complet (lu aussi par les dérivés de 2_2)


class MissingModule(LookupError):
    """Attribut sans module dans les dossiers du territoire (territories.py, attribute_folders)."""


def module_folders(run) -> list[str]:
    """Sous-dossiers de lib/attributes/ du territoire, dans l'ordre de recherche (territories.py)."""
    return list(run.territory_config["attribute_folders"])


def attribute_module(name: str, run):
    """Module de l'attribut : premier dossier du territoire où <name>.py sert le réseau du run.

    Un module sert un réseau s'il définit prepare_<réseau>, prepare ou derive : un module GE écrit
    pour la marche ne masque donc pas le module commun en vélo. MissingModule si aucun ne convient.
    """
    import importlib
    from lib import attributes
    root = Path(attributes.__file__).parent
    for folder in module_folders(run):
        if not (root / folder / f"{name}.py").exists():
            continue
        mod = importlib.import_module(f"lib.attributes.{folder}.{name}")
        if any(hasattr(mod, fn) for fn in (f"prepare_{run.network}", "prepare", "derive")):
            return mod
    raise MissingModule(f"{name} : aucun module pour {run.territory} / {run.network} dans lib/attributes/ "
                        f"(dossiers cherchés : {', '.join(module_folders(run))})")


def check_modules(names, run) -> None:
    """Arrête tout de suite, avec la liste complète, si des attributs n'ont pas de module."""
    missing = []
    for name in names:
        try:
            attribute_module(name, run)
        except MissingModule:
            missing.append(name)
    if missing:
        raise MissingModule(f"Attributs sans module pour {run.territory} / {run.network} : {', '.join(missing)} "
                            f"(dossiers cherchés dans lib/attributes/ : {', '.join(module_folders(run))})")


def prepare_function(name: str, run):
    """prepare_<réseau>, sinon prepare, du module de l'attribut."""
    mod = attribute_module(name, run)
    fn = getattr(mod, f"prepare_{run.network}", None) or getattr(mod, "prepare", None)
    if fn is None:
        raise ac.NotReady(f"{mod.__name__} n'a pas de méthode de préparation pour le réseau {run.network} "
                          f"(prepare_{run.network} ou prepare)")
    return fn


def depends_of(name: str, run) -> list[str]:
    """DEPENDS du module de l'attribut : liste commune, ou dict par réseau."""
    if name in INTERMEDIATE:
        return []
    deps = getattr(attribute_module(name, run), "DEPENDS", [])
    if isinstance(deps, dict):
        deps = deps.get(run.network, [])
    return list(deps)


def needs_source(name: str, run) -> bool:
    return not getattr(attribute_module(name, run), "NO_SOURCE", False)


# =============================================================================
# Chemins
# =============================================================================
def layer_path(run, attribute: str) -> Path:
    return run.attributes_dir / f"{attribute}.parquet"


def gpkg_path(run) -> Path:
    return run.attributes_dir / f"attributs_{run.network}.gpkg"


def load_attribute(run, attribute: str) -> gpd.GeoDataFrame:
    """Couche préparée d'un attribut (step-1/attributs/<attribut>.parquet), en OPERATION_CRS."""
    path = layer_path(run, attribute)
    if not path.exists():
        raise FileNotFoundError(f"{path} absent : lancer 1_1_{run.network} (prepare_all)")
    return gpd.read_parquet(path).to_crs(OPERATION_CRS)


# =============================================================================
# Contexte
# =============================================================================
class PrepContext:
    """Ce que voit une fonction de préparation : fichiers de sa ligne, segments, AOI, dépendances."""

    def __init__(self, run):
        self.run = run
        self.files: list[Path] = []
        self._cache: dict = {}

    @property
    def segments(self) -> gpd.GeoDataFrame:
        return self.get("segments")

    @property
    def aoi(self) -> gpd.GeoDataFrame:
        if "aoi" not in self._cache:
            from lib.geo_utils import run_aoi
            self._cache["aoi"] = run_aoi(self.run).to_crs(OPERATION_CRS)
        return self._cache["aoi"]

    def get(self, name: str):
        """Sortie d'une dépendance (nœud intermédiaire ou attribut), lue sur disque si besoin."""
        if name not in self._cache:
            self._cache[name] = load_existing(self.run, name)
        return self._cache[name]

    def put(self, name: str, value) -> None:
        self._cache[name] = value


# --- Nœuds intermédiaires --------------------------------------------------------
def _produce_segments(run, ctx):
    from lib.network_segment import load_segments
    seg = load_segments(run)
    print(f"  segments : {len(seg):,}")
    return seg


def _produce_vitesse_edges(run, ctx):
    from lib import speed
    from lib.osm_extract import load_network_edges
    edges = load_network_edges(run)
    if edges is None:
        raise ac.MissingSource(f"{run.network}_edges_graph absent : lancer 0_1_{run.network}")
    out = speed.export_speed(speed.compute_speed(edges, speed.load_urban_footprint(run), run.network), run)
    print(speed.speed_summary(out).to_string())
    return out


def _produce_ouvrages_osm(run, ctx):
    from lib.ouvrages_osm import load_run_structures
    return load_run_structures(run)


PRODUCERS = {
    "segments": _produce_segments,
    "vitesse_edges": _produce_vitesse_edges,
    "ouvrages_osm": _produce_ouvrages_osm,
}


def exists_on_disk(run, name: str) -> bool:
    if name == "segments":
        return True          # jamais recalculés ici (1_0)
    if name == "vitesse_edges":
        return (run.step_dir(1, create=False) / "vitesse_edges.parquet").exists()
    if name == "ouvrages_osm":
        from lib.ouvrages_osm import STRUCTURES_CACHE
        return (run.cache_dir / STRUCTURES_CACHE).exists()
    return layer_path(run, name).exists()


def load_existing(run, name: str):
    if name == "segments":
        return _produce_segments(run, None)
    if name == "vitesse_edges":
        return gpd.read_parquet(run.step_dir(1, create=False) / "vitesse_edges.parquet")
    if name == "ouvrages_osm":
        return _produce_ouvrages_osm(run, None)      # lit le cache s'il existe
    return load_attribute(run, name)


class _DependsMap:
    """depends.get(name) -> dépendances de l'attribut (lues dans son module) pour ce run."""

    def __init__(self, run):
        self.run = run

    def get(self, name, default=None):
        return depends_of(name, self.run)


# =============================================================================
# Sélection et ordre
# =============================================================================
def rows_to_prepare(run, info: pd.DataFrame, only=None) -> pd.DataFrame:
    """Lignes à préparer : celles de 2_2 (rows_for_step2), sauf how = derived ; ou `only`."""
    how = info[run.col("how")].astype(str).str.strip().str.lower()
    rows = info[how.ne("derived")]
    if only is None:
        return attributs_info.rows_for_step2(rows)
    only = [only] if isinstance(only, str) else list(only)
    missing = sorted(set(only) - set(rows["attribute"]))
    if missing:
        raise KeyError(f"Absents de l'Excel (ou how = derived) : {missing}")
    return rows[rows["attribute"].isin(only)]


def dependency_order(targets: list[str], depends: dict[str, list[str]], *, reuse=None) -> list[str]:
    """Ordre de calcul : chaque nom après ses dépendances, sinon dans l'ordre de `targets`.

    reuse(name) -> True : dépendance déjà disponible, non recalculée (et ses propres
    dépendances non plus). Les cibles elles-mêmes sont toujours recalculées.
    """
    order, state = [], {}
    targets_set = set(targets)

    def visit(name, path):
        if state.get(name) == "done":
            return
        if state.get(name) == "visiting":
            cycle = " -> ".join(path[path.index(name):] + [name])
            raise ValueError(f"Dépendance circulaire : {cycle}")
        if name not in targets_set and reuse is not None and reuse(name):
            state[name] = "done"
            return
        state[name] = "visiting"
        for dep in depends.get(name, []):
            visit(dep, path + [name])
        state[name] = "done"
        order.append(name)

    for t in targets:
        visit(t, [])
    return order


# =============================================================================
# Écriture
# =============================================================================
def write_layer(run, attribute: str, gdf: gpd.GeoDataFrame) -> None:
    from lib.io_utils import normalize_object_columns, safe_object_columns_for_parquet
    gdf = gdf.to_crs(OPERATION_CRS)
    safe_object_columns_for_parquet(gdf).to_parquet(layer_path(run, attribute), index=False)
    if WRITE_GPKG:
        normalize_object_columns(gdf).to_file(gpkg_path(run), layer=attribute, driver="GPKG", mode="w")


def summarize(attribute: str, gdf: gpd.GeoDataFrame, row, run) -> dict:
    value_col = row.get(run.col("value_column")) if run.col("value_column") in row.index else None
    value_col = None if value_col is None or pd.isna(value_col) else str(value_col)
    types = gdf.geom_type.value_counts()
    return {
        "attribut": attribute,
        "statut": "ok",
        "objets": len(gdf),
        "géométries": ", ".join(f"{t} {n:,}" for t, n in types.items()),
        "part filtered=1": round(float((gdf["filtered"] == 1).mean()), 3) if "filtered" in gdf and len(gdf) else None,
        "value_column": value_col or "",
        "value_column présente": "" if not value_col else ("oui" if value_col in gdf.columns else "NON"),
    }


# =============================================================================
# Orchestrateur
# =============================================================================
def prepare_all(run, only=None, *, raise_errors: bool | None = None) -> pd.DataFrame:
    """Prépare et exporte les couches d'attributs du réseau. Rend le tableau de contrôle."""
    raise_errors = RAISE_ERRORS if raise_errors is None else raise_errors
    info = attributs_info.load(run)
    rows = rows_to_prepare(run, info, only)
    rows_by_attr = {r["attribute"]: r for _, r in info.iterrows()}

    targets = list(rows["attribute"])
    check_modules(targets, run)
    if only is None:
        targets = list(ALWAYS_PRODUCE) + targets
    depends = _DependsMap(run)
    order = dependency_order(targets, depends, reuse=lambda n: exists_on_disk(run, n))
    print(f"{run.network} : {len(order)} étapes -> {', '.join(order)}\n")

    ctx = PrepContext(run)
    report, failed = [], set()
    for name in order:
        blocked = [d for d in depends.get(name, []) if d in failed]
        if blocked:
            failed.add(name)
            report.append({"attribut": name, "statut": f"sauté : dépend de {', '.join(blocked)} (en erreur)"})
            continue
        t0 = time.perf_counter()
        print(f"▶ {name}")
        try:
            if name in INTERMEDIATE:
                ctx.put(name, PRODUCERS[name](run, ctx))
                report.append({"attribut": name, "statut": "ok (intermédiaire)",
                               "durée s": round(time.perf_counter() - t0, 1)})
                continue
            row = rows_by_attr[name]
            if needs_source(name, run) and not bool(row["available"]):
                raise ac.MissingSource(f"non disponible ({run.col('source_path')} vide ou « unavailable »)")
            ctx.files = attributs_info.source_files(run, row)
            gdf = prepare_function(name, run)(run, row, ctx)
            if "filtered" not in gdf.columns:
                gdf["filtered"] = 1
            write_layer(run, name, gdf)
            ctx.put(name, gdf)
            rec = summarize(name, gdf, row, run)
            rec["durée s"] = round(time.perf_counter() - t0, 1)
            report.append(rec)
            print(f"  {rec['objets']:,} objets · {rec['géométries']}")
        except Exception as e:   # noqa: BLE001 — noté dans le contrôle, les autres continuent
            if raise_errors:
                raise
            failed.add(name)
            kind = {ac.MissingSource: "source manquante", ac.NotReady: "à définir"}.get(type(e), "erreur")
            report.append({"attribut": name, "statut": f"{kind} : {e}",
                           "durée s": round(time.perf_counter() - t0, 1)})
            print(f"  ⚠️ {kind} : {e}")
            if kind == "erreur":
                traceback.print_exc(limit=3)

    control = pd.DataFrame(report)
    control_path = run.attributes_dir / CONTROL_FILE
    if only is not None and control_path.exists():   # mise à jour partielle du contrôle
        old = pd.read_csv(control_path)
        control = pd.concat([old[~old["attribut"].isin(control["attribut"])], control], ignore_index=True)
    control.to_csv(control_path, index=False)
    n_bad = int((~control["statut"].astype(str).str.startswith("ok")).sum())
    print(f"\nCouches : {run.attributes_dir} · {n_bad} attribut(s) non préparé(s)")
    return control
