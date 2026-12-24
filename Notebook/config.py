"""Configuration unique du projet (remplace path_config.py).

Ce qui se règle ici, et nulle part ailleurs :
- `TERRITORY` : le territoire du dépôt. Écrit une fois par clone, jamais dans un notebook ;
- les racines des données d'entrée et de sortie ;
- les CRS ;
- les chemins des Excel `attributs_info`.

Le réseau (walk / bike) n'est pas un réglage : il est fixé par le notebook lui-même.
Chaque notebook commence par une seule ligne, toujours la même pour un notebook donné :

    import config
    run = config.run("walk")      # dans un notebook *_walk
    run = config.run("bike")      # dans un notebook *_bike

puis n'utilise que `run` (chemins, territoire, noms de colonnes de l'Excel) :

    run.step_dir(2)                       # Data/output/walk/GG/step-2
    run.input_path("network_agreg/...")   # fichier d'entrée
    run.attributs_info_path               # Data/input/attributs/attributs_info_walk.xlsx
    run.col("include_in_index")           # "include_in_index_GG"

Le module est importable depuis n'importe quel dossier une fois le dépôt installé
dans son venv (`pip install -e .`, voir README).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from territories import TERRITORY_CONFIG

# ---------------------------------------------------------------------------
# Territoire du dépôt
# ---------------------------------------------------------------------------
# Un seul endroit à changer. Dans un clone, il est déjà écrit et ne bouge plus.
TERRITORY = "GG"  # "GG" | "GE"

NETWORKS = ("walk", "bike")

# ---------------------------------------------------------------------------
# CRS
# ---------------------------------------------------------------------------
OPERATION_CRS = "EPSG:2056"  # CH1903+ / LV95 : distances, buffers, segmentation
EXPORT_CRS = "EPSG:4326"     # WGS84 : exports
TARGET_CRS = EXPORT_CRS      # ancien nom utilisé dans les notebooks

# ---------------------------------------------------------------------------
# Étape 0 : source OSM, périmètre et formats d'export
# ---------------------------------------------------------------------------
# "local"    : extraits du territoire (territories.py, clé "osm_files"), préparés
#              une fois avec `python tools/prepare_osm_local.py` ;
# "overpass" : téléchargement via l'API Overpass (lent, avec retries).
OSM_SOURCE = "local"  # "local" | "overpass"

# "shapefile" : périmètre du territoire (territories.py, clé "aoi_shapefile") ;
# "geocode"   : union des communes de territories.py (clé "places").
AOI_MODE = "shapefile"  # "shapefile" | "geocode"

# Formats des couches écrites par l'étape 0 (graphes de 0_1)
EXPORT_FORMATS = ("parquet", "gpkg", "geojson")

# ---------------------------------------------------------------------------
# Racines des données
# ---------------------------------------------------------------------------
# Racine du dépôt, résolue depuis ce fichier (Notebook/config.py) : ne dépend
# pas du dossier depuis lequel le notebook est lancé.
REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv(path: Path) -> None:
    """Lit les lignes CLE=valeur du fichier .env du dépôt (non versionné).

    Une variable déjà définie dans l'environnement (terminal, kernel) l'emporte.
    """
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


# Réglages propres à la machine (ex. INDEX_INPUT_ROOT) : fichier .env à la racine du
# dépôt, lu par tous les notebooks et scripts quel que soit le kernel. Modèle : .env.example
_load_dotenv(REPO_ROOT / ".env")

# Entrées : par défaut Data/input du dépôt. Pendant le refacto, on lit les
# entrées de projet_pieton_gg sans les copier (136 Go) :
#   export INDEX_INPUT_ROOT=".../projet_pieton_gg/Data/input"
INPUT_ROOT = Path(os.environ.get("INDEX_INPUT_ROOT", REPO_ROOT / "Data" / "input")).expanduser().resolve()

# Sorties : toujours celles de ce dépôt, sauf INDEX_OUTPUT_ROOT explicite.
OUTPUT_ROOT = Path(os.environ.get("INDEX_OUTPUT_ROOT", REPO_ROOT / "Data" / "output")).expanduser().resolve()

# ---------------------------------------------------------------------------
# Excel attributs_info (un fichier par réseau, dans Data/input/attributs DE CE DÉPÔT)
# ---------------------------------------------------------------------------
# Les Excel décrivent l'indice du clone : ils sont lus dans le dépôt, jamais dans
# INPUT_ROOT (qui peut pointer vers les données d'un autre dépôt).
ATTRIBUTS_INFO_DIR = REPO_ROOT / "Data" / "input" / "attributs"
ATTRIBUTS_INFO_FILES = {
    "walk": "attributs_info_walk_{TERRITORY}.xlsx",
    "bike": "attributs_info_bike_{TERRITORY}.xlsx",
}
ATTRIBUTS_INFO_SHEET = "attributs_info"

# Colonnes de poids de chaque Excel, par rôle (lues par lib/index_compute.py en 3_1).
# La pondération urbain / non urbain n'existe que pour la marche ; le vélo a en plus
# la colonne `socle` (True / False) du score hiérarchisé.
WEIGHT_COLUMNS = {
    "walk": {
        "index_urban": "urban_weight",
        "index_non_urban": "non_urban_weight",
        "class_urban": "class_weight_urban",
        "class_non_urban": "class_weight_non_urban",
    },
    "bike": {
        "index": "initial_weight",
        "class": "class_weight",
        "socle": "socle",
    },
}

# Colonnes de l'Excel suffixées par le territoire (ex. how_GG, buffer_size_GE)
TERRITORY_COLUMNS = (
    "source_path",
    "file_name",
    "include_in_index",
    "compute_step2",
    "how",
    "buffer_size",
    "extend_m",
    "clip",
    "value_column",
    "geometry_type",
    "merge_rule",
)


def _check_roots() -> None:
    """Refuse d'écrire dans le Data/ d'un autre dépôt.

    Si les entrées viennent d'un autre dépôt (projet_pieton_gg pendant le
    refacto), ses sorties sont la référence de non-régression : les écraser
    rendrait toute comparaison impossible.
    """
    foreign_input = REPO_ROOT not in INPUT_ROOT.parents
    if foreign_input and OUTPUT_ROOT == INPUT_ROOT.parent / "output":
        raise RuntimeError(
            f"OUTPUT_ROOT ({OUTPUT_ROOT}) est le dossier de sortie du dépôt dont on lit "
            f"les entrées ({INPUT_ROOT}). Il serait écrasé. Laisser OUTPUT_ROOT par "
            "défaut (Data/output de ce dépôt) ou en choisir un autre."
        )


@dataclass(frozen=True)
class Run:
    """Contexte d'exécution d'un notebook : un réseau sur le territoire du dépôt."""

    network: str
    territory: str

    # --- territoire ---------------------------------------------------------
    @property
    def territory_config(self) -> dict:
        return TERRITORY_CONFIG[self.territory]

    @property
    def aoi_path(self) -> Path:
        return self.input_path(self.territory_config["aoi_shapefile"])

    def osm_path(self, variant: str = "full") -> Path:
        """Extrait OSM local du territoire ("full" ou "network")."""
        return self.input_path(self.territory_config["osm_files"][variant])

    # --- entrées ------------------------------------------------------------
    @staticmethod
    def input_path(*parts: str) -> Path:
        return INPUT_ROOT.joinpath(*parts)

    @property
    def attributs_info_path(self) -> Path:
        return ATTRIBUTS_INFO_DIR / ATTRIBUTS_INFO_FILES[self.network].format(TERRITORY=self.territory)

    @property
    def weight_columns(self) -> dict[str, str]:
        """Colonnes de poids de l'Excel du réseau, par rôle (urbain / non urbain : marche seulement)."""
        return WEIGHT_COLUMNS[self.network]

    def col(self, name: str) -> str:
        """Nom de la colonne de l'Excel propre au territoire : col("how") -> "how_GG"."""
        if name not in TERRITORY_COLUMNS:
            raise KeyError(f"{name!r} n'est pas une colonne par territoire : {TERRITORY_COLUMNS}")
        return f"{name}_{self.territory}"

    # --- sorties ------------------------------------------------------------
    @property
    def output_dir(self) -> Path:
        """Data/output/{network}/{territory}"""
        return OUTPUT_ROOT / self.network / self.territory

    def step_dir(self, step: int, *, create: bool = True) -> Path:
        """Data/output/{network}/{territory}/step-N (step-0 = graphes de 0_1 et attributs OSM de 0_2)."""
        path = self.output_dir / f"step-{step}"
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def attributes_dir(self) -> Path:
        """step-1/attributs : couches d'attributs préparées par 1_1, lues par 2_2."""
        path = self.step_dir(1) / "attributs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def osm_attributes_path(self) -> Path:
        """GeoPackage des attributs OSM du réseau (0_2), dans step-0."""
        return self.step_dir(0) / "osm_attributes.gpkg"

    @property
    def cache_dir(self) -> Path:
        """Data/output/cache/{territory} : caches partagés par les deux réseaux
        (ex. ponts et tunnels OSM, utilisés par la pente et par la coupure)."""
        path = OUTPUT_ROOT / "cache" / self.territory
        path.mkdir(parents=True, exist_ok=True)
        return path

    # --- divers -------------------------------------------------------------
    @property
    def index_col(self) -> str:
        return f"{self.network}_index"

    def summary(self) -> str:
        return (
            f"Réseau     : {self.network}\n"
            f"Territoire : {self.territory} ({self.territory_config['label']})\n"
            f"Entrées    : {INPUT_ROOT}\n"
            f"Sorties    : {self.output_dir}\n"
            f"Excel      : {self.attributs_info_path}"
        )


def run(network: str, *, verbose: bool = True) -> Run:
    """Point d'entrée des notebooks : `run = config.run("walk")`."""
    if network not in NETWORKS:
        raise ValueError(f"Réseau inconnu : {network!r}. Valeurs possibles : {NETWORKS}")
    if TERRITORY not in TERRITORY_CONFIG:
        raise ValueError(
            f"TERRITORY = {TERRITORY!r} absent de territories.py ({list(TERRITORY_CONFIG)})"
        )
    _check_roots()
    r = Run(network=network, territory=TERRITORY)
    if verbose:
        print(r.summary())
    return r
