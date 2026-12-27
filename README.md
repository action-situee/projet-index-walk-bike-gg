# projet-index-walk-bike-gg

Ce dépôt contient le pipeline de travail utilisé pour produire et documenter des indices de marchabilité et de cyclabilité sur le Grand Genève (`GG`). Le code est commun aux territoires : un autre périmètre, comme `GE`, se traite dans un clone du dépôt.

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
- les chemins des Excel `attributs_info` ;
- pour l'étape 0 : la source OSM (`OSM_SOURCE = "local" | "overpass"`), le périmètre (`AOI_MODE = "shapefile" | "geocode"`) et les formats d'export (`EXPORT_FORMATS`, par défaut parquet, gpkg et geojson).

Ce qui change d'un territoire à l'autre (périmètre, extraits OSM, schéma cyclable, communes) est dans `Notebook/territories.py`.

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
- `run.aoi_path`, `run.osm_path("network")` → le périmètre et l'extrait OSM du territoire ;
- `run.osm_attributes_path` → `Data/output/walk/GG/step-0/osm_attributes.gpkg`.

### Lire les entrées d'un autre dépôt

`INPUT_ROOT` vaut par défaut `Data/input` du dépôt. C'est le réglage normal : aucun fichier `.env` n'est nécessaire. On peut le faire pointer ailleurs avec une variable d'environnement, pour lire les données d'un autre dépôt sans les copier :

```bash
cp .env.example .env    # puis adapter INDEX_INPUT_ROOT dans .env (l'exemple pointe vers projet_pieton_gg)
```

`config.py` lit le fichier `.env` de la racine du dépôt (non versionné) : le réglage vaut pour tous les notebooks et scripts, quel que soit le kernel. Une variable déjà définie dans l'environnement (`export INDEX_INPUT_ROOT=...`) l'emporte sur `.env`.

`OUTPUT_ROOT` reste `Data/output` du dépôt (modifiable avec `INDEX_OUTPUT_ROOT`). `config.run()` refuse d'écrire dans le dossier `output` du dépôt dont on lit les entrées, pour ne pas écraser ses résultats de référence.

Les sources exactes, millésimes, droits d'usage et périmètres géographiques doivent être vérifiés dans les données locales avant toute diffusion d'un résultat. [À COMPLÉTER]

## Structure du dépôt

`Notebook/lib/` contient toutes les fonctions du socle commun. Les notebooks n'en définissent aucune : ils les importent (`from lib import feature_to_network`). Chaque module regroupe ses paramètres de méthode (seuils, distances, poids) en tête de fichier, c'est là qu'on les modifie.

- `io_utils`, `geo_utils`, `attributs_info` : lecture, export, CRS, géométries, lecture de l'Excel `attributs_info` ;
- `feature_to_network`, `feature_rectangle`, `feature_query` : méthodes `how` de projection des attributs sur les segments ;
- `osm_source` : lecture OSM, extrait local ou Overpass (selon `config.OSM_SOURCE`) ;
- `network_build` : partie commune de 0_1 (téléchargement des ways, découpage aux intersections, graphe, attributs des nœuds, exports) ;
- `osm_infra` : typologie des aménagements à partir des tags OSM et types d'espaces partagés, commune aux deux réseaux ;
- `osm_classify_walk`, `osm_classify_bike` : règles propres à chaque réseau dans 0_1 (classes, proxies de trottoir, quais, voies cyclables ouvertes aux piétons, schéma cyclable, graphe orienté) ;
- `osm_extract` : couches d'attributs OSM de 0_2 et leurs définitions (`layer_specs("walk" | "bike")`) ;
- `network_segment` : découpage du réseau en segments de 50 m (1_0) ;
- `speed` : vitesse motorisée par tronçon (`step-1/vitesse_edges`), règles marche et vélo, lue par plusieurs attributs (vitesse GG, vitesse_motorisee) et par le score traversées ;
- `ouvrages_osm` : ponts et tunnels OSM (cache par territoire), lus par la pente, interaction_tram et la coupure ;
- `prepare_attributes` (`prepare_all`) : préparation de toutes les couches d'attributs d'un réseau (1_1), dans l'ordre des dépendances ;
- `apply_attributes` (`apply_all`) : application des méthodes `how` aux segments et attributs dérivés (2_2) ;
- **`attributes/`** : **un module par attribut**, nommé comme la colonne `attribute` de l'Excel (`amenite.py`, `interaction_tram.py`, `coupure.py`...). Il contient la méthode et tous ses paramètres en tête de fichier ; quand l'attribut existe pour les deux réseaux avec des règles différentes, les deux variantes sont dans le même fichier (`prepare_walk`, `prepare_bike` ; `prepare` si elles sont identiques). Attributs dérivés : `derive()`. Contrat détaillé dans `lib/attributes/__init__.py`. Les modules sont rangés par territoire : `GE/` (et `GG/` si besoin) pour les méthodes propres à un territoire, `common_GG_GE/` pour les méthodes communes à GG et GE liées à une donnée locale, `common/` pour celles valables partout (OSM, réseau). Le code cherche dans le dossier du territoire de `config.py`, puis dans les dossiers communs (`attribute_folders` de `territories.py`), et passe un module qui n'a pas de méthode pour le réseau. Un attribut de l'Excel sans module arrête le calcul ;
- `attributes_common` : briques partagées par les modules d'attributs (lecture d'une source, rasters en points, couverture du sol, résultat par segment) ;
- `index_compute` (`compute_index`) : indice par segment (3_1) : remplissage des NaN, doublons parallèles (vélo), régime urbain / non urbain (marche), histogrammes, normalisation, indices et sous-indices, masque RD hors agglo (marche), score hiérarchisé (vélo), exports ;
- `interest_segments` : export à part des segments d'intérêt du territoire (3_1, clé `interest_segments` de `territories.py`) → `step-3/step3_index_segments_interet.gpkg` ;
- `index_aggregate` (`aggregate_index`) : agrégation de l'indice sur les unités spatiales de `territories.py` (3_2).
- `weight_analysis` (`WeightAnalysis`, `analyse_weights`) : analyse du poids des attributs dans les classes et dans l'indice (4_1).

`Notebook/Step 0/` construit les réseaux et extrait les attributs OSM, un notebook par réseau :

- `0_1_walk`, `0_1_bike` : graphe du réseau → `step-0/{network}_edges_graph`, `{network}_nodes_graph`, `crossing_nodes` ;
- `0_2_walk`, `0_2_bike` : attributs OSM → `step-0/osm_attributes.gpkg` (un gpkg par réseau).

`tools/` contient les scripts lancés hors notebook : `prepare_osm_local.py` (extraits OSM d'un territoire), `compare_step0.py` (comparaison des sorties de l'étape 0 avec `projet_pieton_gg`) et `control_traversees.py` (contrôle du score traversées de la marche, hors indice).

`tools/GG_prepare_data/` contient les notebooks qui fabriquent les couches du Grand Genève en amont de `1_1` : `0_1_bis_bruit_unifie` (bruit), `0_1_bis_mnt_dalles_assemblage` (MNT) et `0_1_bis_accident_unifiee` (accidents, vélo ou marche). Les données brutes restent dans `projet_pieton_gg/Data/input/attributs/GG` ; autre emplacement : `INDEX_SOURCES_GG` dans `.env`.

`Notebook/Step 1/` prépare les segments et les attributs calculés sur le réseau, un notebook par réseau :

- `1_0_walk`, `1_0_bike` : segments de 50 m → `step-1/step1_all_segments` ;
- `1_1_walk`, `1_1_bike` : `prepare_all(run)` prépare **toutes** les couches d'attributs de l'Excel (méthode de chacun dans `lib/attributes/<attribut>.py`) (y compris connectivité, pente et vitesse par tronçon `step-1/vitesse_edges`) dans le format attendu par les méthodes `how` de 2_2 → `step-1/attributs/<attribut>.parquet`, `attributs_{network}.gpkg` (une couche par attribut, pour QGIS) et `controle.csv`. `only=[...]` ne refait que certains attributs. La pente est corrigée sur les ponts et tunnels pour les deux réseaux (`CORRECT_STRUCTURES` en tête de `lib/attributes/pente.py`).

`Notebook/Step 2/` applique les attributs aux segments, un notebook par réseau :

- `2_2_walk`, `2_2_bike` : `apply_all(run)` lit les couches de `step-1/attributs`, applique `filter_column` / `filter_values` et la méthode `how` de l'Excel, puis les attributs dérivés (traversées pour la marche, coupure pour le vélo) → `step-2/step2_features` (parquet et gpkg). Aucune préparation de données à cette étape (l'ancien 2_1 a disparu).

`Notebook/Step 3/` calcule puis agrège les indices, un notebook par réseau et par étape. La première cellule de code de chaque notebook regroupe les paramètres du run ; la méthode et ses paramètres fixes sont dans `lib/index_compute.py` et `lib/index_aggregate.py` (détail dans `attribute_method.md`, section « Calcul des indices ») :

- `3_1_walk_compute_index` : indice de marchabilité **geoweighted** (par défaut) et **unweighted**. Chaque segment est urbain si son milieu est dans la tache urbaine (`urban_footprint`) dilatée de `TACHE_URBAINE_BUFFER_M` ; il prend les poids de son régime (`urban_weight` / `non_urban_weight`, `class_weight_urban` / `class_weight_non_urban`). → `step-3/step3_index.gpkg` (couches `step3_index`, `step3_index_urban`, `step3_index_non_urban`), `.parquet`, `.csv`, histogrammes (planche et un PNG par attribut), statistiques ;
- `3_1_bike_compute_index` : `bike_index` (poids `initial_weight`), `bike_index_unweighted`, sous-indices `Classe_*`, score hiérarchisé `bike_index_hierarchised` (socle + bonus, seuil `SOCLE_THRESHOLD`, rampe `SOCLE_DELTA`), doublons parallèles retirés. → `step-3/step3_index.*`, `step3_doublons_paralleles.gpkg`, histogrammes, `socle_histogramme.png`, `socle_km_par_seuil.csv` ;
- `3_2_walk_aggregated_index`, `3_2_bike_aggregated_index` : moyenne pondérée par la longueur sur les GIREC, les secteurs infra-communaux GG et les carreaux de 200 m → `step-3/step3_aggregated_index_<unité>.gpkg` / `.parquet` (marche : couches `_urban` et `_non_urban` en plus).

`Notebook/Step 4/` analyse les indices :

- `4_1_walk_analyse_poids`, `4_1_bike_analyse_poids` : poids de chaque attribut dans sa classe et dans l'indice (distribution, contribution moyenne, décomposition de variance, covariances, déficit, Spearman, pondéré vs non pondéré ; vélo : classe socle). Même méthode pour les deux réseaux (`lib/weight_analysis.py`, détail dans `attribute_method.md`, section « Analyse des poids »). Marche : carreaux `_urban` et `_non_urban`, chacun avec les poids de son régime (segments en option) ; vélo : carreaux et segments. Le seuil du socle est relu dans `step-3/step3_parametres.json` (écrit par 3_1). → `step-4/analyse_poids/` (PNG par section et `analyse_poids_{network}.xlsx`) ;
- `filed_work_analyses` : analyses de terrain ou d'enquêtes, lorsque les données correspondantes sont disponibles.

`attribute_method.md` documente les attributs (OSM, réseau et sources non OSM), le calcul des indices et l'analyse des poids. Ce document sert à comprendre les transformations réalisées avant l'interprétation des indices.

`SECURITY_NOTEBOOKS.md`, `install_git_hooks.sh` et `clear_notebooks.py` servent à éviter la publication accidentelle de sorties de notebooks ou de données sensibles.

## Données attendues

Structure attendue par les notebooks :

```text
Data/
  input/
    attributs/
      attributs_info_walk.xlsx
      attributs_info_bike.xlsx
      <attribut>/        # une source par dossier : bruit/, canopee/, charge/, tram/...
    network/datagouv/    # routes départementales (masque RD hors agglo, marche)
    network_agreg/       # périmètre, tache urbaine, schéma cyclable, unités d'agrégation...
    osm_raw/             # GG_clean.osm, GG_network.osm (voir « Extrait OSM local »)
  output/
    walk/
      GG/  step-0/  step-1/  step-2/  step-3/  step-4/
    bike/
      GG/  ...
    cache/
      GG/                # ponts, tunnels, feux et tracktype OSM, communs aux deux réseaux
```

`step-0` reçoit les graphes de réseau produits par `0_1` et le gpkg d'attributs OSM produit par `0_2`. Les segments découpés (`*_edges_segmented`) et le `graphml` ne sont plus écrits par défaut (aucune étape ne les lit) : `EXPORT_SEGMENTED` / `EXPORT_GRAPHML` en tête de `lib/network_build.py`.

Les fichiers d'attributs : un Excel par réseau, `Data/input/attributs/attributs_info_walk.xlsx` et `attributs_info_bike.xlsx` (feuille `attributs_info`). Les colonnes de poids lues par 3_1 et 4_1 sont déclarées dans `config.WEIGHT_COLUMNS` :

| Réseau | Poids dans l'indice | Poids dans la classe | Autre |
|---|---|---|---|
| marche | `urban_weight`, `non_urban_weight` | `class_weight_urban`, `class_weight_non_urban` | |
| vélo | `initial_weight` | `class_weight` | `socle` (True / False, score hiérarchisé) |

L'Excel de la marche contient aussi `initial_weight` et `class_weight`, qui ne sont pas lus. Les poids sont compris entre 0 et 1. Chaque Excel contient aussi les colonnes suffixées par le territoire (`source_path_GG`, `file_name_GG`, `include_in_index_GG`, `compute_step2_GG`, `how_GG`, `buffer_size_GG`, `extend_m_GG`, `clip_GG`, `value_column_GG`, `geometry_type_GG`). Pour un autre territoire, le code lit les mêmes colonnes avec son suffixe (`_GE`) : elles doivent exister dans les deux Excel.

Les Excel sont lus dans `Data/input/attributs` **de ce dépôt** (`config.ATTRIBUTS_INFO_DIR`), même quand `INDEX_INPUT_ROOT` pointe vers les données d'un autre dépôt. Sources d'un attribut (`source_path_<T>` / `file_name_<T>`) :

- plusieurs fichiers : séparés par « ; » (ex. `density_all_walk.tif; density_all_bike.tif`), dans l'ordre attendu par la méthode de l'attribut ; un seul dossier vaut pour tous les fichiers, sinon un dossier par fichier ;
- `step-0`, `step-1`... dans `source_path` : sortie de ce dépôt pour le réseau courant (`Data/output/{network}/{T}/step-N`), ex. `step-0` + `osm_attributes.gpkg`, `step-0` + `crossing_nodes.parquet` ; toute autre valeur est relative à `INPUT_ROOT`.

La colonne `save_format` n'est plus lue. Pour `vitesse` (GG), `vitesse_motorisee` et `connectivite`, la source de l'Excel n'est pas lue non plus : ces attributs sont calculés à partir du réseau.

Les sources non OSM (fichier, producteur, préparation, limites) sont décrites dans `attribute_method.md`, section « Sources non OSM ». Restent à documenter : quelques producteurs et millésimes, signalés dans cette section, ainsi que le statut de diffusion et les restrictions d'usage. [À COMPLÉTER]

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

`pip install -e .` installe le dépôt en mode éditable : `import config` et `from lib import ...` fonctionnent depuis n'importe quel notebook, quel que soit son dossier, et les modifications du code sont prises en compte sans réinstaller.

**Un venv par clone, jamais partagé.** L'installation éditable pointe vers le dossier du clone où elle a été lancée : deux clones dans le même venv liraient la configuration du dernier installé. Dans Jupyter, choisir le kernel du clone (nom passé à `ipykernel install`).

Pour un traitement limité à l'extraction OSM, `requirements_osm.txt` peut suffire.

## Extrait OSM local

Par défaut (`OSM_SOURCE = "local"` dans `config.py`), les notebooks de `Notebook/Step 0/` lisent OpenStreetMap depuis deux fichiers par territoire, déclarés dans `territories.py` (clé `osm_files`) :

- `osm_raw/{T}_network.osm` (0_1) : ways `highway=*` / `public_transport=*` avec leurs nœuds, et nœuds de traversées, feux, barrières, modérateurs de trafic et arrêts ;
- `osm_raw/{T}_clean.osm` (0_2) : tout le fichier en XML, sans les relations qu'OSMnx ne sait pas lire.

Ils se préparent une fois à partir de l'extrait `osm_raw/{T}.osm.pbf`, depuis la racine du dépôt :

```bash
python tools/prepare_osm_local.py                    # territoire de config.py
python tools/prepare_osm_local.py --territory GE --extract-from ~/Downloads/suisse-latest.osm.pbf
```

`--extract-from` découpe d'abord un extrait plus large (Geofabrik) au périmètre du territoire (`aoi_shapefile` de `territories.py`), avec une marge de 500 m ; il demande l'outil `osmium` en ligne de commande (`brew install osmium-tool`). Les fichiers existants ne sont pas régénérés sans `--force`.

`OSM_SOURCE = "overpass"` télécharge via l'API, avec retries et alternance des serveurs (`lib/osm_source.py`).

## Ordre d'exécution

L'ordre logique est le suivant :

0. Préparer les extraits OSM locaux (voir ci-dessus), si `OSM_SOURCE = "local"`.
1. Exécuter `Notebook/Step 0/0_1_walk.ipynb` et `0_1_bike.ipynb` (indépendants : la marche et le vélo ne lisent jamais les sorties l'un de l'autre). Après une relance de 0_1, relancer toutes les étapes suivantes du même réseau.
2. Exécuter `Notebook/Step 0/0_2_walk.ipynb` et `0_2_bike.ipynb` : chacun lit le graphe de son réseau (étape 1) et écrit son propre `osm_attributes.gpkg`.
   Contrôle : `python tools/compare_step0.py` compare les sorties avec celles de `projet_pieton_gg`.
3. Exécuter `Notebook/Step 1/1_0_walk.ipynb` puis `1_1_walk.ipynb`, et `1_0_bike.ipynb` puis `1_1_bike.ipynb`. Contrôle : `step-1/attributs/controle.csv` et `attributs_{network}.gpkg` dans QGIS.
4. Exécuter `Notebook/Step 2/2_2_walk.ipynb` et `2_2_bike.ipynb`.
5. Exécuter `Notebook/Step 3/3_1_walk_compute_index.ipynb` puis `3_2_walk_aggregated_index.ipynb`, et `3_1_bike_compute_index.ipynb` puis `3_2_bike_aggregated_index.ipynb`.
6. Exécuter `Notebook/Step 4/4_1_walk_analyse_poids.ipynb` et `4_1_bike_analyse_poids.ipynb` (après 3_1 et 3_2) ; `filed_work_analyses.ipynb` uniquement si les données de terrain correspondantes sont disponibles.

Les notebooks des étapes 0 à 4 sont branchés sur `config` et ne dépendent pas du dossier depuis lequel ils sont lancés. Seul `filed_work_analyses.ipynb` utilise encore un chemin relatif (`../../Data`). En cas d'erreur de chemin, vérifier d'abord `config.INPUT_ROOT` (et `INDEX_INPUT_ROOT`) et la présence de `Data/input`.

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
- absence de chemins personnels dans les fichiers versionnés.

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
