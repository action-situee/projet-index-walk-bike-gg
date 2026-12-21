# projet-index-walk-bike-ge-gg

Ce dépôt contient le pipeline de travail utilisé pour produire et documenter des indices de marchabilité et de cyclabilité sur les périmètres `GE` et `GG`.

Le projet repose principalement sur des notebooks Python et des traitements géospatiaux. Il combine des données de réseau, des attributs issus d'OpenStreetMap, des données locales placées dans `Data/`, puis des traitements d'agrégation et de calcul d'indice.

Ce n'est pas un package Python stabilisé. C'est un environnement analytique de projet, structuré pour permettre la reprise, le contrôle et la livraison des traitements, à condition de disposer des données locales attendues.

## Ce qui est livré

Le dépôt versionne :

- les notebooks de traitement ;
- les scripts auxiliaires utilisés par certains notebooks ;
- les fichiers de dépendances Python ;
- la documentation méthodologique disponible ;
- les hooks de nettoyage des notebooks avant commit.

Le dépôt ne versionne pas :

- les données sources ;
- les sorties intermédiaires ou finales ;
- les environnements virtuels ;
- les caches ;
- les fichiers locaux sensibles.

Le dossier `Data/` est ignoré par Git. Les résultats ne peuvent donc être reproduits que si les données locales nécessaires sont disponibles avec la structure attendue.

## Périmètre

La configuration actuelle prévoit deux périmètres :

- `GE` : canton de Genève ou périmètre genevois selon les données d'entrée disponibles ;
- `GG` : Grand Genève ou périmètre élargi selon les données d'entrée disponibles.

Le territoire du dépôt est écrit une seule fois, dans `Notebook/config.py` (`TERRITORY = "GG"` ou `"GE"`). Il ne se règle jamais dans un notebook. Dans un clone par territoire, il est déjà fixé.

Ce qui dépend du territoire (périmètre d'étude, extraits OSM, sources propres) est rassemblé dans `Notebook/territories.py`.

## Configuration

`Notebook/config.py` est le seul endroit où se règlent :

- `TERRITORY` : le territoire du dépôt ;
- `INPUT_ROOT` / `OUTPUT_ROOT` : les racines des données d'entrée et de sortie ;
- les CRS (`OPERATION_CRS = EPSG:2056`, `EXPORT_CRS = EPSG:4326`) ;
- les chemins des Excel `attributs_info`.

Le réseau n'est pas un réglage : chaque notebook existe en version `_walk` et `_bike`, et sa première cellule fixe le réseau qui correspond à son nom :

```python
import config
run = config.run("walk")   # dans un notebook *_walk ; "bike" dans un notebook *_bike
```

Le notebook n'utilise ensuite que `run` :

- `run.step_dir(2)` → `Data/output/walk/GG/step-2` ;
- `run.input_path("network_agreg", "...")` → un fichier d'entrée ;
- `run.attributs_info_path` → l'Excel du réseau ;
- `run.col("how")` → `how_GG`, la colonne de l'Excel propre au territoire ;
- `run.aoi_path`, `run.osm_path("network")` → le périmètre et l'extrait OSM du territoire.

### Lire les entrées d'un autre dépôt

`INPUT_ROOT` vaut par défaut `Data/input` du dépôt. On peut le faire pointer ailleurs avec une variable d'environnement, par exemple pour lire les données de `projet_pieton_gg` sans les copier :

```bash
export INDEX_INPUT_ROOT="$HOME/Documents/GitHub/projet_pieton_gg/Data/input"
```

`OUTPUT_ROOT` reste `Data/output` du dépôt (modifiable avec `INDEX_OUTPUT_ROOT`). `config.run()` refuse d'écrire dans le dossier `output` du dépôt dont on lit les entrées, pour ne pas écraser ses résultats de référence.

Les sources exactes, millésimes, droits d'usage et périmètres géographiques doivent être vérifiés dans les données locales avant toute diffusion d'un résultat. [À COMPLÉTER]

## Structure du dépôt

`Notebook/lib/` contient toutes les fonctions du socle commun. Les notebooks n'en définissent aucune : ils les importent (`from lib import feature_to_network`). Chaque module regroupe ses paramètres de méthode (seuils, distances, poids) en tête de fichier, c'est là qu'on les modifie.

- `io_utils`, `geo_utils`, `attributs_info` : lecture, export, CRS, géométries, lecture de l'Excel `attributs_info` ;
- `feature_to_network`, `feature_rectangle`, `feature_query` : projection des attributs sur les segments ;
- `network_slope`, `network_connectivity`, `crossing_filters` : pente, connectivité, traversées ;
- `derived_attributes` : attributs dérivés (`traversees`, `coupure`) ;
- `surface_classes`, `tram_interaction`, `conflit_md`, `eclairage_visibilite`, `lieu_reparation` : attributs spécifiques.

`Notebook/Step 0/` contient les extractions initiales :

- chargement et préparation des réseaux marche et vélo ;
- extraction des attributs OSM ;
- anciennes variantes séparées, conservées comme références de travail.

`Notebook/Step 1/` prépare les objets réseau et attributs :

- préparation du réseau ;
- préparation des features ;
- calculs auxiliaires de pente et de connectivité locale.

`Notebook/Step 2/` filtre et projette les attributs sur le réseau :

- filtrage des attributs pour le vélo ;
- filtrage des attributs pour la marche ;
- traitement et agrégation des features vers les segments.

`Notebook/Step 3/` calcule, agrège et cartographie les indices :

- calcul des indices ;
- agrégations spatiales ;
- cartes et sorties de contrôle.

`Notebook/Step 4/` contient des analyses de terrain ou d'enquêtes, lorsque les données correspondantes sont disponibles.

`attribute_method.md` documente les attributs OSM et réseau déjà explicités. Ce document sert à comprendre les transformations réalisées avant l'interprétation des indices.

`SECURITY_NOTEBOOKS.md`, `install_git_hooks.sh` et `clear_notebooks.py` servent à éviter la publication accidentelle de sorties de notebooks ou de données sensibles.

## Données attendues

Structure attendue par les notebooks :

```text
Data/
  input/
    attributs/
      attributs_info_walk.xlsx
      attributs_info_bike.xlsx
    network_agreg/
    osm_raw/
  output/
    walk/
      GG/  step-0/  step-1/  step-2/  step-3/
      GE/  ...
    bike/
      GG/  ...
      GE/  ...
```

`step-0` reçoit les graphes de réseau produits par `0_1`.

Les fichiers d'attributs : un Excel par réseau, `Data/input/attributs/attributs_info_walk.xlsx` et `attributs_info_bike.xlsx` (feuille `attributs_info`). Colonnes de poids : `weight_index` et `class_weight` pour les deux réseaux ; la marche a en plus `weight_index_urban`, `weight_index_non_urban`, `class_weight_urban` et `class_weight_non_urban` (pondération urbain / non urbain). Chaque Excel contient aussi les colonnes suffixées par le territoire (`source_path_GG`, `file_name_GG`, `include_in_index_GG`, `compute_step2_GG`, `how_GG`, `buffer_size_GG`, `extend_m_GG`, `clip_GG`).

La liste exhaustive des données d'entrée, leur origine, leur millésime, leur statut de diffusion et les restrictions d'usage restent à documenter. [À COMPLÉTER]

## Environnement Python

Deux fichiers de dépendances existent :

- `requirements.txt` : capture large de l'environnement de travail utilisé ;
- `requirements_osm.txt` : environnement minimal testé pour les extractions OSM et les exports géospatiaux de base.

Installation indicative :

```bash
python3 -m venv venv-indices
source venv-indices/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -e .          # rend `import config` disponible partout
python -m ipykernel install --user --name index-walk-bike-gg --display-name "index walk-bike GG"
```

`pip install -e .` installe le dépôt en mode éditable : `import config` (et plus tard `lib`) fonctionne depuis n'importe quel notebook, quel que soit son dossier, et les modifications du code sont prises en compte sans réinstaller.

**Un venv par clone, jamais partagé.** L'installation éditable pointe vers le dossier du clone où elle a été lancée : deux clones dans le même venv liraient la configuration du dernier installé. Dans Jupyter, choisir le kernel du clone (nom passé à `ipykernel install`).

Pour un traitement limité à l'extraction OSM, `requirements_osm.txt` peut suffire.

## Extrait OSM local

Par défaut, les notebooks de `Notebook/Step 0/` lisent OpenStreetMap depuis des fichiers locaux plutôt que depuis l'API Overpass. Le choix se fait dans `Notebook/Step 0/osm_source.py` :

- `OSM_SOURCE = "local"` : lecture de `Data/input/osm_raw/network.osm` (0_1) et `full.osm` (0_2) ;
- `OSM_SOURCE = "overpass"` : téléchargement via l'API, comme avant.

Les deux fichiers se préparent une fois à partir de l'extrait OSM du Grand Genève `Data/input/osm_raw/source.osm.pbf` :

```bash
cd "Notebook/Step 0"
python prepare_osm_local.py
```

Le script produit :

- `full.osm` : tout le fichier en XML, sans les relations qu'OSMnx ne sait pas lire ;
- `network.osm` : ways `highway=*` / `public_transport=*` avec leurs nœuds, et nœuds de traversées, feux, barrières, modérateurs de trafic et arrêts.

Pour partir d'un extrait plus large (par exemple Geofabrik), `--extract-from fichier.osm.pbf` le découpe d'abord au périmètre du Grand Genève (`AGGLO_PERIMETRE_AVEC_LAC`), avec une marge de 500 m. Cette option demande l'outil `osmium` en ligne de commande (`brew install osmium-tool`). Après une mise à jour du `.osm.pbf`, relancer avec `--force`.

La lecture locale prend environ 30 s par requête sur l'extrait réseau et 1 à 2 min sur l'extrait complet, mais elle ne dépend plus de la disponibilité d'Overpass et donne des résultats reproductibles pour une date d'extrait donnée.

## Ordre d'exécution

L'ordre logique est le suivant :

0. Préparer les extraits OSM locaux (voir ci-dessus), si `OSM_SOURCE = "local"`.
1. Exécuter `Notebook/Step 0/0_1_Load_osm_networks_and_nodes_bike_walk.ipynb`.
2. Exécuter `Notebook/Step 0/0_2_Load_osm_features_walk.ipynb`, puis `Notebook/Step 0/0_2_Load_osm_features_bike.ipynb`. Les deux écrivent dans le même `osm_attributes.gpkg` ; le notebook vélo ne remplace que les couches listées dans `ONLY_LAYERS`.
3. Exécuter les notebooks de `Notebook/Step 1/`.
4. Exécuter les notebooks de `Notebook/Step 2/`, en distinguant si nécessaire les traitements marche et vélo.
5. Exécuter les notebooks de `Notebook/Step 3/` pour calculer, agréger et cartographier les indices.
6. Exécuter `Notebook/Step 4/` uniquement si les données de terrain correspondantes sont disponibles.

Les notebooks déjà branchés sur `config` ne dépendent plus du dossier depuis lequel ils sont lancés. Les autres utilisent encore des chemins relatifs (`../../Data`) et seront branchés au fil du refacto. En cas d'erreur de chemin, vérifier d'abord `config.INPUT_ROOT` (et `INDEX_INPUT_ROOT`) et la présence de `Data/input`.

## Contrôles avant livraison

Avant de livrer ou pousser une version :

```bash
git status --short
git diff --stat
```

Vérifier en particulier :

- absence de fichiers issus de `Data/` ;
- absence d'outputs volumineux ou sensibles dans les notebooks ;
- cohérence entre `README.md`, `attribute_method.md` et les notebooks ;
- absence de chemins personnels dans les fichiers versionnés ;
- cohérence entre les branches `marced` et `main`.

Installer les hooks Git avant de travailler sur les notebooks :

```bash
./install_git_hooks.sh
```

Ces hooks nettoient les sorties des notebooks au commit et limitent le risque de publier des résultats, extraits de données ou métadonnées locales.

## Limites connues

Le projet contient encore des traces de noms historiques dans certains kernels de notebooks ou commentaires. Elles ne modifient pas nécessairement le calcul, mais peuvent rendre la lecture moins claire.

La documentation méthodologique n'est pas exhaustive. Les attributs, pondérations, seuils et sources doivent être contrôlés avant toute interprétation publique ou livraison client.

Certains notebooks peuvent contenir des chemins hérités ou dépendre de fichiers locaux non versionnés. Ces éléments doivent être vérifiés lors d'une reprise par un tiers.

Pour une diffusion formelle, il faudra encore consolider les chemins, les paramètres d'entrée, les contrôles qualité et la description complète des données. [À COMPLÉTER]
