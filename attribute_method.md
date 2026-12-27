# Methodologie des attributs issus d'OSM et du reseau

Ce document explicite les choix methodologiques des couches issues d'OpenStreetMap ou des reseaux prepares dans les notebooks du depot `projet-index-walk-bike-gg`.

Il complete le `README.md` en detaillant les attributs utilises pour les indices marche et velo. Il sert aussi de base pour controler de maniere systematique les fichiers de parametrage `Data/input/attributs/attributs_info_{walk,bike}_{GG,GE}.xlsx` (un classeur par reseau et par territoire). Les tableaux ont ete releves dans ces classeurs le 27.12.2026.

## Statut du document

Ce document est une documentation de travail avancee, mais il n'est pas exhaustif. Il couvre les couches issues d'OpenStreetMap, les couches derivees du reseau et, dans la section « Sources non OSM », les attributs tires d'autres donnees. Les points encore inconnus (producteur, millesime, conditions de diffusion) y sont signales par [À COMPLÉTER].

Les hypotheses de score, d'agregation, de buffer et de sens d'impact doivent etre relues avec les classeurs d'attributs et les notebooks avant toute diffusion publique d'un resultat.

Sources locales utilisees :

- `Notebook/Step 0/0_1_walk.ipynb`, `0_1_bike.ipynb` : construction des reseaux marche et velo, classification des liens (code dans `lib/network_build.py`, `lib/osm_infra.py`, `lib/osm_classify_walk.py`, `lib/osm_classify_bike.py`).
- `Notebook/Step 0/0_2_walk.ipynb`, `0_2_bike.ipynb` : extraction des couches OSM attributaires, un GeoPackage par reseau (definitions dans `lib/osm_extract.py`).
- `Notebook/Step 1/1_0_walk.ipynb`, `1_0_bike.ipynb` : segments de 50 m.
- `Notebook/Step 1/1_1_walk.ipynb`, `1_1_bike.ipynb` : preparation de toutes les couches d'attributs, filtres et scores compris (`lib/prepare_attributes.py`, methode et parametres de chaque attribut dans `lib/attributes/<dossier>/<attribut>.py`), dont connectivite, pente et `step-1/vitesse_edges` (`common_GG_GE/connectivite.py`, `common/pente.py`, `lib/speed.py`).
- `Notebook/Step 2/2_2_walk.ipynb`, `2_2_bike.ipynb` : application des methodes `how` aux segments (`lib/apply_attributes.py`, `lib/feature_to_network.py`, `lib/feature_rectangle.py`).
- `Data/input/attributs/attributs_info_{walk,bike}_{GG,GE}.xlsx` : parametrage aval des attributs.

Les modules d'attributs sont ranges dans trois dossiers de `lib/attributes/` : `common/` (OSM, reseau), `common_GG_GE/` (donnees locales communes a GG et GE) et `GE/` (sources SITG de la marche GE). Pour GE, le module de `GE/` l'emporte s'il existe pour le reseau, sinon le module commun est utilise (`attribute_folders` de territories.py).

## Perimetre

Sont couverts ici :

- les couches extraites d'OSM dans `osm_attributes.gpkg` et lues par un attribut;
- les couches derivees du reseau OSM prepare, par exemple `infra_cyclable`, `vitesse_edges`, `traversees`, `revetement`, `connectivite`;
- l'attribut `conflit_md`, calcule a partir des densites de passage marche et velo (marche GE : couche de l'OCT);
- les attributs non derives d'OSM (`bruit`, `temperature`, `air`, `canopee`, `environnement_ouvert_naturel`, `pente`, `accident`, `charge`, `eclairage`, `coupure`, `interaction_tram`), dans la section « Sources non OSM »;
- les attributs de la marche GE tires du SITG, dans la meme section (« Marche GE »).

Ne sont pas documentees en detail dans cette version :

- l'essai sur Lausanne (`attributs_info_bike_LS.xlsx`, velo seulement), qui ne garde presque que des attributs OSM;
- les couches OSM extraites mais lues par aucun attribut (liste sous la synthese);
- la fabrication des couches en amont (bruit unifie, MNT, accidents : notebooks de `tools/GG_prepare_data/`; densites : `PANEL_LEMANIQUE` de `projet_pieton_gg`, hors de ce depot);
- les ponderations finales d'indice, qui relevent des notebooks d'indexation;
- les controles de qualite exhaustifs de completude OSM.

## Principes generaux

Les extractions OSM sont faites avec `osmnx.features_from_polygon(aoi_polygon, tags)`, sur l'aire d'etude definie par `AOI_MODE`. Les geometries sont filtrees par type (`Point`, `LineString`, `Polygon`, etc.) puis exportees en `EPSG:4326`. Les calculs metriques utilisent `EPSG:2056`.

La valeur `True` dans les tags OSM signifie : recuperer tous les objets pour lesquels le tag existe. Exemple : `{"amenity": True}` recupere les objets ayant un tag `amenity`, quelle que soit sa valeur.

Les couches sont exportees dans un GeoPackage, en conservant `geometry`, un identifiant OSM si disponible (`osmid`, `id`, `fid` ou `edge_id`) et les colonnes utiles declarees dans les definitions de couche.

Les agregations aval sur le reseau (`how_<T>` de l'Excel) utilisent principalement `extract_buffer_feature` :

- `presence` : 1 si au moins un objet intersecte le buffer du segment, sinon 0.
- `count` : nombre d'objets intersectant le buffer.
- `sum` : somme d'une colonne numerique dans le buffer.
- `mean` : moyenne d'une colonne numerique dans le buffer.
- `length_ratio` : longueur de lignes intersectant le buffer divisee par la longueur du segment, bornee entre 0 et 1.
- `area_ratio` : surface de polygones dans le buffer divisee par la surface du buffer, bornee entre 0 et 1.
- `raster` : moyenne de points echantillonnes representant une source raster.
- `max` : valeur maximale d'une colonne numerique dans le buffer.
- `count_rectangle` : nombre de points dans un rectangle oriente le long du segment (demi-largeur `buffer_size_<T>`, segment prolonge de `extend_m_<T>` a chaque bout).

D'autres methodes n'utilisent pas de buffer rond (`lib/apply_attributes.py`) :

- `edge_join` : le segment prend la valeur calculee pour lui en 1_1 (jointure sur `segment_id`) ou celle de sa propre arete (jointure sur `u`, `v`, `key`). `buffer_size_<T>` ne sert alors qu'au nom de la colonne.
- `rectangle_weighted_mean` : moyenne de lignes ponderee par leur longueur dans un rectangle a extremites plates; les lignes trop obliques sont ecartees.
- `weighted_length` : moyenne de carreaux raster ponderee par la longueur du segment dans chaque carreau.
- `derived` : calcule a la fin de 2_2 a partir d'autres colonnes (`traversees`, `coupure`).

**Valeurs manquantes.** Le traitement en 2_2 depend de la methode :

- `raster`, `mean`, `edge_join`, `weighted_length`, `rectangle_weighted_mean` : un segment sans donnee reste NaN. 3_1 applique ensuite `missing_value_strategy` (Excel).
- `presence`, `count`, `count_rectangle`, `sum`, `max`, `length_ratio`, `area_ratio` : 0, car il n'y a rien a proximite. Il n'y a jamais de NaN; la strategie de l'Excel est sans effet et peut valoir `sans_objet`.
- `derived` : NaN selon l'attribut (vitesse inconnue, giratoire).

Les champs `filtered` crees en 1_1 (`lib/attributes/<dossier>/<attribut>.py`) permettent de ne retenir que les objets pertinents pour l'attribut final. Les classeurs `attributs_info_*.xlsx` appliquent ensuite `filter_column = filtered` et `filter_values = 1` pour la plupart des attributs.

## Synthese des couches OSM directes

Seules les couches lues par un attribut figurent ici. Le velo a les memes parametres pour GG et GE. Pour la marche, GE remplace plusieurs couches OSM par des donnees SITG (voir « Marche GE »).

| Couche | Geometrie | Source | Tags principaux | Usage aval observe |
|---|---:|---|---|---|
| `borne_reparation` | point | OSM | `amenity=bicycle_repair_station` | bike, `lieu_reparation` |
| `service_velo` | point | OSM | `shop=bicycle` | bike, `lieu_reparation` |
| `stationnement_velo` | point | OSM | `amenity=bicycle_parking` | bike, equipement, score capacite et abri, `max`, 30 m |
| `location` | point | OSM | `amenity=bicycle_rental` | bike, equipement, `count`, 100 m |
| `giratoire` | ligne | OSM | `junction=roundabout` | bike, infrastructure, `count`, 20 m, clip 2 |
| `amenite` | point | OSM | `amenity=*` | bike `amenite`, `count`, 75 m, clip 4; walk GG `amenite`, `count`, 75 m, clip 2; walk GG `rez_actif`, `count`, 50 m, clip 4 (GE : SITG) |
| `lac_cours_deau` | ligne/polygone | OSM | `waterway=*`, `natural=water`, `water=*`, `waterway=riverbank` | bike `eau`, `presence`, 50 m; walk GG `lac_cours_deau`, `presence`, 100 m (GE : SITG) |
| `fontaine` | point | OSM | `amenity=drinking_water\|fountain` | walk, attractivite, `count`, clip 2, 100 m GG, 50 m GE |
| `banc` | point | OSM | `amenity=bench` | walk, commodite, 100 m, `presence` GG, `count` GE |
| `toilette` | point | OSM | `amenity=toilets` | walk, commodite, 100 m, `presence` GG, `count` GE |
| `transport_public` | point | OSM | `highway=bus_stop`, `railway=station\|halt\|tram_stop`, `amenity=bus_station`, `public_transport=station` | walk GG, attribut `tp`, `presence`, 150 m (GE : SITG) |
| `espaces_ouverts` | polygone | OSM | `leisure=park\|playground`, `landuse=recreation_ground`, `amenity=grave_yard`, `place=islet\|square` | walk GG, `presence`, 1 m (GE : SITG) |
| `chemin` | ligne | OSM | `highway=path\|track` | walk GG, infrastructure, `presence`, 1 m, poids 0 (GE : SITG) |

0_2 extrait encore d'autres couches dans `osm_attributes.gpkg`, sans qu'aucun attribut ne les lise : `crossing`, `traffic_signals`, `barrier`, `traffic_calming_point`, `etat_chaussee`, `largeur`, `landuse_env`, `piste`, `bande`, `zone_pietonne_area`, `zone_pietonne_edge`, `chemin_edge`, `topographie_osm`, et les couches OSM `pente`, `eclairage`, `canopee`, `revetement` et `vitesse`. Ces cinq dernieres portent le nom d'un attribut (ou presque) mais n'ont pas de lien avec lui : `pente` vient du MNT, `eclairage` et `canopee` du SITG, `revetement` est calcule sur les segments et la vitesse vient de `vitesse_edges`.

## Synthese des couches reseau

| Couche ou attribut | Source | Calcul principal | Usage |
|---|---|---|---|
| `infra_cyclable` | `step-0/bike_edges_graph` | classe d'amenagement (OSM et schema cyclable) convertie en score | bike, favorable, `edge_join` |
| `revetement` | segments velo et `tracktype` OSM | 5 classes de surface converties en score | bike, favorable, `edge_join` |
| `vitesse_edges` | `step-0/{network}_edges_graph` et tache urbaine | `speed_kph` par troncon (`lib/speed.py`) | couche intermediaire de `step-1`, lue par `vitesse` (walk GG), `vitesse_motorisee` et `traversees` |
| `vitesse_motorisee` | `vitesse_edges` | `speed_kph` converti en score par paliers | bike, favorable (score), `edge_join` |
| `vitesse` | `vitesse_edges` | `speed_kph` du troncon | walk GG, defavorable, `edge_join`, clip 50 (GE : SITG) |
| `traversees` | noeuds de traversee OSM et `vitesse_edges` | besoin selon la vitesse x offre de traversees | walk, favorable, `derived` |
| `connectivite` | segments | `conn_branching_in_buffer` | walk, favorable, `sum`, 10 m, clip 5 GG, clip 7 GE (bike : hors indice) |
| `pente` | segments et MNT de 2 m | pente lissee entre les extremites du segment | walk, bike, defavorable, `edge_join`, clip 15 (voir « Sources non OSM ») |
| `conflit_md` | densites marche et velo du Panel Lemanique, `infra_cyclable` (velo) ou `espace_partage` (marche) | carte bivariee sur les espaces partages | walk GG, bike, defavorable, `edge_join` (walk GE : couche de l'OCT) |

## Fiches methodologiques

### `borne_reparation`

Source : OSM.

Tags : `amenity=bicycle_repair_station`.

Hypothese : la presence d'une borne de reparation constitue une ressource favorable pour la cyclabilite, surtout a proximite immediate ou moyenne du segment.

Colonnes conservees : `amenity`, `access`.

Filtrage aval : tous les objets sont conserves (`filtered = 1`).

Usage : entree de l'attribut `lieu_reparation` (voir plus bas), plus d'attribut propre.

Limites : depend fortement de la contribution OSM; la qualite effective de l'equipement n'est pas controlee.

### `stationnement_velo`

Source : OSM.

Tags : `amenity=bicycle_parking`.

Hypothese : la presence de stationnement velo est favorable. La capacite renseignee peut servir de score lorsqu'elle existe.

Colonnes conservees : `amenity`, `access`, `capacity`, `covered`, `bicycle_parking`.

Filtrage aval : tous les objets sont conserves. Score = 0.8 x min(places, 20) / 20, plus 0.2 si le parking est abrite (`covered=yes` ou `bicycle_parking=shed`). Une capacite manquante ou nulle compte pour 1 place. L'ancien attribut `parking_abris` est integre a ce score.

Agregation observee : point, `max` de `score`, buffer 30 m : le segment prend le meilleur parking a proximite.

Limites : `capacity` et `covered` sont souvent incomplets dans OSM; les stationnements prives peuvent etre inclus si `access` n'est pas renseigne ou filtre.

### `location`

Source : OSM.

Tags : `amenity=bicycle_rental`.

Hypothese : les services de location velo renforcent l'attractivite ou l'equipement cyclable.

Colonnes conservees : `amenity`, `operator`.

Filtrage aval : tous les objets sont conserves.

Agregation observee : point, `count`, buffer 100 m, impact favorable.

Limites : ne distingue pas toujours les stations publiques, les commerces prives ou les services occasionnels.

### `service_velo`

Source : OSM.

Tags : `shop=bicycle`.

Hypothese : les commerces et services velo sont favorables a l'usage cyclable.

Colonnes conservees : `shop`, `name`, `operator`, `service:bicycle:repair`, `service:bicycle:sales`, `service:bicycle:rental`, `service:bicycle:pump`.

Usage : entree de l'attribut `lieu_reparation`, sauf les magasins avec `service:bicycle:repair=no`.

Limites : la couche ne verifie pas l'etendue effective des services; certains magasins peuvent vendre des velos sans offrir de reparation.

### `lieu_reparation`

Source : couches OSM `service_velo` (magasins) et `borne_reparation` (bornes en libre-service).

Calcul par segment (`lib/attributes/common/lieu_reparation.py`) : distance euclidienne au lieu le plus proche de chaque type, score `max(0, 1 - d / 1000 m)`, puis maximum des deux types (poids 1 chacun). Une decroissance exponentielle est disponible en option (`DECROISSANCE`).

Agregation observee bike : `edge_join`, impact favorable.

Limites : distance a vol d'oiseau, pas sur le reseau; horaires non pris en compte; depend de la completude d'OSM.

### `fontaine`

Source : OSM.

Tags : `amenity=drinking_water` ou `amenity=fountain`.

Hypothese : les points d'eau ou fontaines ameliorent le confort pieton, surtout en situation de chaleur ou de parcours longs.

Colonnes conservees : `amenity`, `name`, `operator`, `access`.

Filtrage aval : tous les objets sont conserves.

Agregation observee walk : point, `count`, buffer 100 m pour GG et 50 m pour GE, clip 2, impact favorable.

Limites : `fountain` ne garantit pas toujours l'eau potable; `drinking_water` est plus explicite. Un filtrage plus strict pourrait separer les deux cas.

### `banc`

Source : OSM.

Tags : `amenity=bench`.

Hypothese : les bancs soutiennent la marchabilite, notamment pour les personnes a mobilite reduite, les personnes agees ou les parcours d'attente.

Colonnes conservees : `amenity`, `backrest`, `covered`.

Filtrage aval : tous les objets sont conserves.

Agregation observee : point, buffer 100 m, `presence` pour GG et `count` pour GE, impact favorable.

Limites : OSM ne garantit ni l'etat, ni l'accessibilite, ni l'ombre effective.

### `toilette`

Source : OSM.

Tags : `amenity=toilets`.

Hypothese : les toilettes accessibles augmentent le confort et l'autonomie pietonne.

Colonnes conservees : `amenity`, `access`, `wheelchair`, `fee`, `opening_hours`.

Filtrage aval : tous les objets sont conserves.

Agregation observee : point, buffer 100 m, `presence` pour GG et `count` pour GE, impact favorable.

Limites : l'ouverture, le cout, l'accessibilite PMR et la qualite sont partiellement renseignes seulement.

### `transport_public` / attribut `tp`

Source : OSM pour GG; arrets TPG du SITG pour GE (voir « Marche GE »).

Tags : `highway=bus_stop`, `railway=station|halt|tram_stop`, `amenity=bus_station`, `public_transport=station`.

Hypothese : la proximite d'un arret ou d'une station de transport public renforce l'accessibilite pietonne.

Geometrie : points; les stations cartographiees comme polygones sont converties en `representative_point`.

Colonnes conservees : `highway`, `railway`, `amenity`, `public_transport`, `name`, `operator`, `network`, `ref`, `wheelchair`, `shelter`, `bench`.

Filtrage aval : tous les objets sont conserves.

Agregation observee : attribut final `tp`, point, `presence`, buffer 150 m, impact favorable.

Limites : ne mesure pas la frequence, les destinations desservies, l'accessibilite horaire ou la qualite de l'arret.

### `amenite`

Source : OSM pour le velo (GG et GE) et la marche GG; registre des entreprises du SITG pour la marche GE (voir « Marche GE »).

Tags : `amenity=*`.

Hypothese : les amenites constituent des destinations ou services qui augmentent l'attractivite d'un environnement de marche ou de velo. La couche brute est volontairement large; le sens analytique vient du filtrage aval.

Colonnes conservees : `amenity`, `name`, `operator`, `access`.

Filtrages aval observes :

- attribut bike `amenite` : reprend volontairement la famille de commerces du `rez_actif` marche, notamment `restaurant`, `cafe`, `bar`, `pub`, `fast_food`, `ice_cream`, `biergarten`, `bank`, `atm`, `bureau_de_change`, `cinema`, `theatre`, `nightclub`, `casino`, `marketplace`, `vending_machine`;
- attribut walk GG `amenite` : conserve notamment sante, education, culture, culte, services publics et certains equipements sociaux (`hospital`, `clinic`, `doctors`, `dentist`, `pharmacy`, `school`, `library`, `museum`, `place_of_worship`, `police`, etc.);
- attribut walk GG `rez_actif` : conserve une famille plus orientee rez-de-chaussee actif (`restaurant`, `cafe`, `bar`, `pub`, `fast_food`, `bank`, `atm`, `cinema`, `theatre`, `marketplace`, etc.).

Agregations observees : point, `count`. `amenite` : buffer 75 m, clip 4 pour le velo et 2 pour la marche GG. `rez_actif` (marche GG) : buffer 50 m, clip 4.

Limites : OSM ne donne pas toujours l'etage, l'ouverture effective ou le caractere actif de facade. Les listes de valeurs sont en tete de `amenite.py` et `rez_actif.py` (`lib/attributes/common/`).

### `chemin`

Source : OSM pour GG; domaine routier du SITG pour GE (voir « Marche GE »).

Tags OSM : `highway=path|track`.

Hypothese : les chemins et sentiers constituent des supports de marche distincts du reseau routier ordinaire.

Colonnes conservees : `highway`, `tracktype`, `surface`.

Filtrage aval GG : `highway` dans `path`, `track` (`HIGHWAY_KEPT` dans `lib/attributes/common/chemin.py`).

Agregation observee walk GG : ligne, `presence`, buffer 1 m, impact favorable. L'attribut est inclus mais tous ses poids valent 0 (GG et GE) : il ne pese que dans l'indice non pondere.

Limites : `path` et `track` peuvent couvrir des situations tres differentes : sentier, chemin non revetu, liaison mixte, chemin rural. Il faudrait documenter separement l'effet de `surface`, `smoothness`, `segregated` et `bicycle`.

### `revetement`

Source : OSM, attribut bike calcule sur chaque segment (`lib/attributes/common/revetement.py`).

Regle, le premier tag present l'emporte : `surface` explicite, sinon `tracktype` (lu dans l'extrait OSM `network`), sinon classe deduite du type de voie `highway`.

| Classe | Score | `surface` (principales valeurs) | `tracktype` | `highway` sans tag |
|---|---:|---|---|---|
| 1 lisse | 1 | `asphalt`, `concrete`, `paved`, `chipseal`, `metal` | `grade1` | routes, `residential`, `living_street`, `cycleway`, `service` |
| 2 revetu irregulier | 0.8 | `paving_stones`, `concrete:plates`, `concrete:lanes`, `bricks`, `wood` | - | `footway`, `pedestrian` |
| 3 stabilise | 0.6 | `compacted`, `fine_gravel` | `grade2` | - |
| 4 meuble ou cahoteux | 0.3 | `gravel`, `pebblestone`, `unpaved`, `sett`, `cobblestone`, `grass_paver`, `woodchips` | `grade3` | `path`, `track` |
| 5 naturel ou difficile | 0 | `ground`, `dirt`, `earth`, `grass`, `mud`, `sand`, `rock` | `grade4`, `grade5` | `steps`, `bridleway` |

Agregation observee bike : `edge_join` de `revetement_score`, impact favorable.

Limites : une part importante des classes est deduite du type de voie, surtout pour les `path`; l'etat de la chaussee (`smoothness`) n'est pas pris en compte.

### `giratoire`

Source : OSM.

Tags : `junction=roundabout`.

Hypothese : les giratoires constituent des configurations potentiellement defavorables ou complexes pour les cyclistes.

Colonnes conservees : `junction`.

Filtrage aval : tous les objets sont conserves.

Agregation observee bike : ligne, `count`, buffer 20 m, clip 2, impact defavorable. Un giratoire a proximite met aussi `coupure` a NaN.

Limites : ne distingue pas les giratoires avec amenagement cyclable, les mini-giratoires, les priorites ou les vitesses d'approche.

### `lac_cours_deau` / attribut bike `eau`

Source : OSM pour le velo (GG et GE) et la marche GG; nature du sol du SITG pour la marche GE (voir « Marche GE »).

Tags lignes : `waterway=river|stream|canal|ditch|flowline`.

Tags polygones : `natural=water`, `water=river|lake|pond|reservoir|lagoon`, `waterway=riverbank`.

Hypothese : les plans d'eau et cours d'eau sont des elements d'attractivite, de confort paysager et parfois de fraicheur.

Colonnes conservees : `natural`, `water`, `name`, `waterway`.

Filtrage aval : tous les objets sont conserves.

Agregations observees : bike attribut `eau`, polygone `presence`, buffer 50 m; walk GG attribut `lac_cours_deau`, polygone `presence`, buffer 100 m.

Limites : melange lignes et polygones; les petits fosses ou canaux techniques peuvent etre inclus si `waterway` est present.

### `espaces_ouverts`

Source : OSM pour GG; espaces publics du SITG pour GE (voir « Marche GE »).

Tags OSM : `leisure=park|playground`, `landuse=recreation_ground`, `amenity=grave_yard`, `place=islet|square`.

Hypothese : les parcs, places de jeux, terrains de recreation et cimetieres accessibles constituent des espaces ouverts favorables a la marche.

Colonnes conservees : `leisure`, `landuse`, `amenity`, `name`, `access`, `operator`, `ownership`.

Filtrage aval GG : tous les objets sont conserves.

Agregation observee walk GG : polygone, `presence`, buffer 1 m, impact favorable.

Limites : `amenity=grave_yard` est inclus comme espace ouvert potentiellement vert, mais son accessibilite et son usage ne sont pas equivalents a un parc. Le champ `access` devrait etre exploite pour exclure certains espaces non accessibles.

## Reseaux marche et velo

### Construction generale

Les notebooks `0_1_walk.ipynb` et `0_1_bike.ipynb` telechargent les ways OSM avec `highway=*` dans l'aire d'etude et les noeuds `highway=crossing`. Les ways sont ensuite classes pour construire un reseau marche et un reseau velo.

Les operations de consolidation sont faites en `EPSG:2056` :

- explosion des multilignes;
- calcul de `len_m`;
- simplification optionnelle;
- deduplication geometrique;
- export des noeuds, aretes et graphes.

### Classification marche

Classes principales :

- `walk_dedicated` : `highway` dans `footway`, `pedestrian`, `steps`, `corridor`, `platform`, et `highway=cycleway` si `foot` vaut `yes`, `designated` ou `permissive` (voies vertes et pistes ouvertes aux pietons);
- `walk_path` : `highway=path`;
- `walk_track` : `highway=track` (`TRACK_WALK_MODE`);
- `sidewalk_proxy_road_axis` : axe routier utilise comme proxy de trottoir. `highway` dans `residential`, `living_street`, `service`, `unclassified`, `tertiary` (`path` et `track` aussi, deja couverts par les classes ci-dessus), avec un trottoir tague (`sidewalk=*`) ou une vitesse de 60 km/h au plus ou absente.

Les quais (`public_transport=platform`) dessines en polygones sont ajoutes en `walk_dedicated`, sous la forme de leur axe long. Sont exclus des classes `walk_*` : `foot=no` et les acces prives sans autorisation pour les pietons. Ce filtre ne s'applique pas aux proxies de trottoir.

Dans la version actuelle, un filtre supprime certains `sidewalk_proxy_road_axis` redondants avec des liens `walk_dedicated` proches :

- buffer autour des lignes dediees : 12 m;
- longueur minimale couverte : 20 m;
- ratio minimal couvert : 0.65;
- longueur minimale des lignes dediees candidates : 8 m.

Hypothese : les axes proxy sont utiles la ou le trottoir n'est pas cartographie comme ligne dediee, mais ils deviennent des doublons si un cheminement pieton dedie colineaire ou quasi colineaire existe a proximite.

Limites : le filtre est geometrique; il ne verifie pas la lateralisaton exacte, la topologie fine, ni l'existence d'obstacles entre l'axe routier et le cheminement dedie.

**Espaces partages avec les velos** : la colonne `espace_partage` du reseau marche vaut `voie_mixte`, `bike_pedestrian_area` ou `footway_designe`, et reste vide ailleurs. Elle est calculee en 0_1_walk a partir des tags OSM, avec les regles de `infra_bike` (`lib/osm_infra.py`, module commun aux deux reseaux). La marche ne lit donc aucune sortie du velo. Difference avec le velo : le schema cyclable d'agglomeration n'est pas applique, or il reclasse environ 21 km de `bike_pedestrian_area` en piste ou bande dans le reseau velo.

### Classification velo

Classes principales :

- `bike_cycleway` : `highway=cycleway`;
- `bike_track` : tags `cycleway`, `cycleway:left`, `cycleway:right` ou `cycleway:both` contenant `track` ou `separated`;
- `bike_lane` : tags `cycleway*` contenant `lane` ou `advisory`;
- `bike_shared` : tags `cycleway*` contenant `shared`;
- `bike_path` ou `bike_path_designated` : `highway=path|track|bridleway`, selon `bicycle`;
- `bike_pedestrian_area` : `highway=pedestrian|living_street`;
- `bike_footway_designated` ou `bike_footway_allowed` : `highway=footway`, selon `bicycle`;
- `bike_road` : voirie routiere partagee lorsque le velo n'est pas explicitement exclu.

Sont exclus : `bicycle=no|dismount`, `highway=service`, les acces prives et les autoroutes sans autorisation velo.

Typologie `infra_bike` (tags OSM seuls), puis `infra_cyclable` (la classe de rang le plus haut entre `infra_bike` et le schema cyclable d'agglomeration, `cycling_schema` de territories.py). Scores dans `lib/attributes/common/infra_cyclable.py` :

| Classe | Score | Regle OSM principale |
|---|---:|---|
| `piste_cyclable` | 1 | `highway=cycleway`, `cycleway*=track`, `path` designe velo et separe |
| `bande_cyclable` | 0.7 | `cycleway*=lane` |
| `voie_mixte` | 0.7 | `cycleway` avec `segregated=no`, `path` designe velo non separe |
| `footway_designe` | 0.6 | `footway` avec `bicycle=designated` |
| `contresens` | 0.5 | `cycleway*=opposite_lane\|opposite_track` |
| `partage_bus` | 0.5 | voies de bus ouvertes au velo (`share_busway`, `busway*`, `bus:lanes`) |
| `accotement` | 0.5 | `cycleway*=shoulder` |
| `bike_pedestrian_area` | 0.4 | zone pietonne, zone de rencontre ou `footway` autorise au velo |
| `partage` | 0.3 | `track`, `path`, `bridleway` |
| `chaussee_partagee` | 0.2 | `cycleway*=shared_lane` |
| `bike_road` | 0 | route sans amenagement |

Le schema d'agglomeration ne met pas en piste une route deja longee par une voie cyclable OSM dessinee a part, et ne surclasse ni `voie_mixte` ni `footway_designe`.

Le sens velo `bike_direction` priorise `oneway:bicycle`, puis `oneway`, avec valeurs `oneway`, `reverse` ou `both`.

## Couches reseau derivees

### `vitesse_edges` et attributs de vitesse

Source : `step-0/{network}_edges_graph` et tache urbaine du territoire (`urban_footprint` de territories.py), dilatee de 200 m. Code : `lib/speed.py`. Sortie : `step-1/vitesse_edges`, colonnes `speed_kph` et `vitesse_type` (origine de la valeur).

Regles, chacune ecrase la precedente :

1. base : 50 km/h si le milieu du troncon est dans la tache urbaine dilatee, 80 km/h sinon;
2. type de route : `living_street` 20, `residential` et `service` 30 km/h;
3. vitesse taguee : marche, vitesse de la chaussee de reference trouvee en 0_1; velo, tag de zone puis `maxspeed` numerique (le plus eleve des sens);
4. voies sans voiture : 0 km/h (`vitesse_type = no_car`); `track` : 10 km/h (marche, seulement s'il n'y a pas de chaussee a proximite; velo, sauf vitesse taguee).

Marche : la route de reference est l'arete elle-meme pour un proxy de trottoir, sinon la chaussee la plus proche (15 m au plus). Velo : c'est l'arete elle-meme.

Attributs :

- `vitesse` (walk GG) : `edge_join` de `speed_kph`, clip 50, defavorable;
- `vitesse_motorisee` (bike) : score 1 a 0 km/h, 0.9 jusqu'a 20, 0.8 jusqu'a 30, 0.4 jusqu'a 50, 0.1 jusqu'a 80, 0 au-dela; `edge_join` de `vitesse_score`, favorable;
- marche GE : `vitesse`, `zone_apaisee` et `zone_pietonne` viennent de zones du SITG, sans lien avec `vitesse_edges` (voir « Marche GE »). `traversees` garde `vitesse_edges`, pour GG comme pour GE.

Avec `edge_join` (depuis le 23.12.2026), chaque segment prend la valeur de sa propre arete, sans melange avec les rues voisines aux carrefours. Le buffer de l'Excel ne sert qu'au nom de la colonne. Avant, la marche faisait la moyenne dans un buffer de 10 m et le velo une moyenne ponderee dans un rectangle de 2 m.

La source et le fichier indiques dans l'Excel pour `vitesse` (GG) et `vitesse_motorisee` (GG et GE) ne sont pas lus : la couche vient du run.

Limites : vitesse reglementaire estimee, pas vitesse pratiquee; le rattachement a la chaussee la plus proche peut se tromper aux carrefours.

### `traversees` (marche)

Sources : noeuds `highway=crossing` de 0_1 (`step-0/crossing_nodes.parquet`) et `vitesse_edges`. Code : `traversees.py` (comptages et score) et `n_traversees.py` (selection des traversees), dans `lib/attributes/common/`. Une seule ligne dans l'Excel, `traversees`.

1. 2_2 : traversees retenues selon le tag `crossing` (`traffic_signals`, `uncontrolled`, `marked`, `zebra`, `unmarked` ou sans tag); a feux si `crossing=traffic_signals`.
2. 2_2 : comptages `n_traversees` et `n_traversees_feux` par segment (`count_rectangle`, demi-largeur 10 m, prolongement 5 m : `HALF_WIDTH_M` et `EXTEND_M` de `traversees.py`), hors indice.
3. 2_2 : `traversees = 1 - besoin x (1 - offre)`.

| Vitesse (km/h) | Besoin | Offre |
|---|---:|---|
| 10 ou moins | 0 | sans effet |
| plus de 10 a 30 | 0.3 | 1 s'il y a une traversee, sinon 0 |
| plus de 30 a 50 | 0.7 | 1 avec feux, 0.5 sans feux, 0 sans traversee |
| plus de 50 | 1 | 1 avec feux, 0.5 sans feux, 0 sans traversee |

Une vitesse inconnue donne NaN. Impact favorable.

Limites : les feux tagues autrement que `crossing=traffic_signals` ne sont pas reconnus; la qualite de la traversee n'est pas prise en compte.

### `connectivite`

Source : reseau segmente prepare.

Calcul : `compute_connectivity_metrics` calcule les degres de noeuds du graphe et des indicateurs locaux dans un buffer.

Dans `1_1_walk.ipynb` / `1_1_bike.ipynb` (`lib/attributes/common_GG_GE/connectivite.py`), le calcul observe utilise :

- buffer : 35 m;
- graphe non oriente;
- metrique principale : `conn_branching_in_buffer`;
- `conn_branching_in_buffer` : somme des `max(degree - 2, 0)` pour les noeuds situes dans le buffer du segment;
- normalisation min-max puis decalage vers une plage positive;
- les impasses (`conn_deadend_flag`) sont forcees a 0 pour le score final.

Agregation observee dans les classeurs : ligne, `sum` de `conn_branching_in_buffer`, buffer 10 m, clip 5 pour la marche GG et 7 pour la marche GE, impact favorable. Pour le velo, l'attribut n'est pas dans l'indice (GG et GE).

Hypothese : un segment proche de plusieurs embranchements offre plus d'alternatives cheminatoires et donc une meilleure connectivite locale.

Limites : l'indicateur mesure la structure geometrique/topologique du reseau, pas la continuite qualitative, les temps d'attente, les barrieres ou la lisibilite.

### `conflit_md`

Exposition aux conflits entre pietons et cyclistes sur les espaces partages. Code : `lib/attributes/common_GG_GE/conflit_md.py`. Cette methode remplace l'ancienne detection geometrique (`pedestrian_bike_conflicts`, croisements entre reseau marche et reseau velo), qui n'existe plus dans le depot.

**Etat par reseau**

- Velo (GG et GE) : calcule et inclus dans l'indice. Espaces partages lus dans `infra_cyclable`.
- Marche GG : calcule et inclus dans l'indice depuis le 23.12.2026. Espaces partages lus dans `espace_partage` (voir « Classification marche »).
- Marche GE : autre methode, a partir du reseau pieton de l'OCT (voir « Marche GE »). La suite de cette fiche ne la concerne pas.

**Source** : deux rasters de densite de passage du Panel Lemanique, sur la meme grille (10 m, EPSG:2056), donnes dans cet ordre dans l'Excel : `density_all_walk.tif; density_all_bike.tif`.

**Methode**

1. Chaque densite est ecretee au P99 de ses pixels non nuls, mise en echelle log sur 3 decades sous ce seuil, puis coupee en 3 classes egales (1 faible, 2 moyenne, 3 forte). En dessous, elle est negligeable.
2. Les deux classes sont croisees en une classe bivariee. Un pixel significatif dans un seul mode prend la classe 1 dans l'autre.
3. Un segment est partage si `infra_cyclable` (velo) ou `espace_partage` (marche) vaut `voie_mixte`, `bike_pedestrian_area` ou `footway_designe`. Son score est la moyenne de la grille de son reseau, lue tous les 2 m le long du segment.
4. Un segment non partage vaut 0 : c'est une absence de conflit, pas une donnee manquante.

Grille velo (le cycliste est gene par les pietons) :

| | marche faible | marche moyenne | marche forte |
|---|---:|---:|---:|
| velo fort | 0 | 0.5 | 1 |
| velo moyen | 0 | 0.35 | 0.7 |
| velo faible | 0 | 0.1 | 0.2 |

Grille marche (le pieton est gene par les velos) : transposee de la grille velo, derivee dans le code.

| | marche faible | marche moyenne | marche forte |
|---|---:|---:|---:|
| velo fort | 0.2 | 0.7 | 1 |
| velo moyen | 0.1 | 0.35 | 0.5 |
| velo faible | 0 | 0 | 0 |

Colonnes produites : `conflit_md_score`, `conflit_md_partage`, `conflit_md_classe`, `conflit_md_part_marche_forte`.

**Agregation, marche GG et velo** : `edge_join` de `conflit_md_score`, impact defavorable, sans clip. Le buffer de l'Excel ne sert qu'au nom de la colonne. Un segment hors de l'emprise des rasters est NaN en 1_1 et le reste en 2_2. Choix assume (`zero_if_missing`) : 3_1 le compte sans conflit, donc avec la meilleure valeur (velo : 262 segments au 22.12.2026).

**Parametres** en tete du module : `GRILLES` et `BIVARIEE_PARAMS` (un jeu par reseau; le classement log est le meme pour les deux), `PARTAGE_COL`, `STEP_M`. Les types d'espaces partages (`PARTAGE`) sont dans `lib/osm_infra.py`.

**Limites**

- les densites viennent d'un panel : peu de traces hors des centres et biais d'echantillon;
- a 10 m, trottoir et chaussee voisins se melangent;
- la largeur de l'espace partage et les vitesses ne sont pas prises en compte;
- les seuils dependent du P99 et changent si les rasters sont recalcules;
- la plupart des segments valent 0, et, en velo, `infra_cyclable` penalise deja ces amenagements.

## Sources non OSM

Valeurs relevees dans les quatre Excel le 27.12.2026. Les Excel restent la reference des parametres. Les fichiers sont relatifs a `Data/input/attributs/common_GG_GE/`, sauf celui de `coupure`, relatif a `Data/input/`.

Le velo a les memes sources et parametres pour GG et GE. « walk » sans precision vaut aussi pour les deux territoires.

| Attribut | Reseau | Fichier | Producteur | Methode `how`, buffer | Clip | Impact |
|---|---|---|---|---|---:|---|
| `pente` | walk, bike | `topographie/mnt_gg_2m.tif` | swisstopo, IGN | `edge_join` | 15 | defavorable |
| `bruit` | walk GG, bike | `bruit/bruit_classes_grand_geneve.tif` | OFEV sonBASE, ORHANE | `raster`, 100 m | - | defavorable |
| `temperature` | walk GG, bike | `temperature/GrandGeneve_Landsat8_9_SummerMean_LST_2025.tif` | Landsat 8/9 | `raster`, 100 m walk GG, 250 m bike | 40 | defavorable |
| `air` | walk, bike | `air/NO2_Extraction_2025.tif` | [À COMPLÉTER] | `raster`, 3000 m walk, 750 m bike | - | defavorable |
| `canopee` | walk GG, bike | `canopee/SIPV_MN_CARTO_GG.gpkg` | SITG | `area_ratio`, 30 m walk GG, 25 m bike | 0.99 walk GG, - bike | favorable |
| `environnement_ouvert_naturel` | walk (poids 0), bike | `canopee/SIPV_MN_CARTO_GG.gpkg` | SITG | `area_ratio`, 30 m | 0.99 walk, - bike | favorable |
| `accident` | walk | `accident/accidents_pieton_GG_2021_2025.gpkg` | OFROU, BAAC | `count`, 150 m GG, 100 m GE | 4 GG, 6 GE | defavorable |
| `accident` | bike | `accident/accidents_velo_GG_2021_2025.gpkg` | OFROU, BAAC | `count`, 100 m | 10 | defavorable |
| `charge` | walk | `charge/density_car_all_GG.tif` | Panel Lemanique | `weighted_length` | 2307 | defavorable |
| `charge` | bike | `charge/PLAN_CHARGES_TI_JOUR_ETAT_ACTUEL_link.shp` | OFROU, modele de trafic | `rectangle_weighted_mean`, 15 m | 20000 | defavorable |
| `eclairage` | walk, bike | `eclairage/AGGLO_VISIBILITE_ECLAIRAGE.tif` | SITG | `edge_join` | - | favorable |
| `conflit_md` | walk GG, bike | `conflit_md/density_all_walk.tif; density_all_bike.tif` | Panel Lemanique | `edge_join` | - | defavorable |
| `coupure` | bike | `network_agreg/AGGLO_HIERARCHIE_ROUTE.gpkg` | SITG | `derived`, 10 m | - | defavorable |
| `interaction_tram` | bike | `tram/` (3 fichiers) | SITG et saisie manuelle | `edge_join` | - | defavorable |

`environnement_ouvert_naturel` est inclus dans l'indice marche avec tous ses poids a 0 : il ne pese que dans l'indice non pondere.

Un shapefile doit etre copie avec ses fichiers annexes (`.dbf`, `.shx`, `.prj`, `.cpg`). Une description de l'origine de plusieurs couches se trouve dans `projet_pieton_gg` (`registre_hypotheses_cyclabilite.md`) et dans les notebooks de `tools/GG_prepare_data/`.

### `bruit` (marche GG et velo)

- **Source** : raster unique de 10 m en classes ORHANE 1 a 7, assemble par `tools/GG_prepare_data/0_1_bis_bruit_unifie.ipynb`. France : indicateur multibruit ORHANE 2023 (route, fer, aerien; ATMO Auvergne-Rhone-Alpes, Acoucite, Cerema). Suisse : **bruit routier de jour seul** (sonBASE, OFEV, etat 2021) dans le fichier en place depuis le 23.12.2026, produit avec `CH_MULTIBRUIT = False`. Maximum des deux pays a la frontiere.
- **Choix assume (23.12.2026)** : la version suisse multibruit (`CH_MULTIBRUIT = True` : route, fer et aerien OFAC, de jour et de nuit) n'est pas retenue. Le bruit aerien y pese tres fort et n'est pas juge pertinent pour l'indice. Consequence : le fer et la nuit sont absents aussi cote suisse, alors que la France garde route, fer et aerien.
- **Absences de donnee** : dans le perimetre, un pixel sans valeur recoit la classe 1, la plus calme (`ABSENCE_CLASSE = 1`, 15,5 % du perimetre, surtout en Suisse et sur le lac). Hors perimetre : 0, lu comme sans donnee.
- **Preparation** : un point par pixel garde, un pixel sur deux en x et en y (un point tous les 20 m), marche et velo. `bruit_norm = (classe - 1) / 6`. Le fichier doit etre le raster `.tif`, pas le `.gpkg`. Un segment encore sans donnee : moyenne en marche (`mean_if_missing`), NaN en velo (`keep_nan`).
- **Limites** : Suisse et France ne mesurent pas la meme chose (Suisse : route de jour, sans fer, avion ni nuit), les valeurs des deux pays se comparent donc avec prudence; le niveau suisse Lr est assimile a un Lden; la classe 1 melange « calme » et « pas de donnee » dans les deux pays; la normalisation suppose des ecarts egaux entre classes.
- **Mentions** : OFEV sonBASE, et ATMO Auvergne-Rhone-Alpes / Acoucite / Cerema (ORHANE, licence ODbL).

### `temperature` (marche GG et velo)

- **Source** : temperature de surface Landsat 8/9, moyenne de l'ete 2025, en degres Celsius. Script d'extraction de 2025 non retrouve [À COMPLÉTER].
- **Preparation** : un point par pixel garde, une ligne sur 2 et une colonne sur 3, marche et velo. Le raster est en degres : ses pixels font environ 21 m en x et 30 m en y, ce pas inegal donne une grille presque carree de 62 m x 60 m. Clip a 40.
- **Limites** : temperature de surface, pas de l'air; une seule saison; le buffer lisse l'effet de l'ombre locale.

### `air`

- **Source** : raster de NO2, colonne en mol/m2, 2025. Le producteur et la methode d'extraction ne sont pas documentes [À COMPLÉTER].
- **Preparation** : un point par pixel, tous les pixels pour la marche et le velo (environ 771 m x 1 111 m chacun), valeur convertie en µmol/m2 (`no_2`).
- **Limites** : colonne de NO2, pas une concentration au sol; resolution grossiere, donc indicateur regional; redondant avec `charge` et `bruit`.

### `canopee` et `environnement_ouvert_naturel`

La marche GE utilise une autre source pour `canopee` (voir « Marche GE »).

- **Source** : carte des milieux naturels du Grand Geneve (SITG, `SIPV_MN_CARTO_GG`), colonne `vegetation`. Millesime [À COMPLÉTER].
- **Classes de `canopee`** : forets fermees de coniferes et de feuillus, forets ouvertes, forets humides, vegetation urbaine, vegetation arboree perturbee.
- **Classes de `environnement_ouvert_naturel`** : prairies humides, seches, extensives et d'altitude, cultures et prairies intensives, vigne, verger.
- **Preparation** : lecture des seules classes demandees, decoupe au perimetre. Une classe absente du fichier arrete la preparation. Les deux attributs n'ont aucune classe en commun.
- **Limites** : arbres isoles ou d'alignement pas forcement captes; la « vegetation urbaine » peut inclure des pelouses; les cultures intensives n'ont pas la meme valeur d'agrement que les prairies.

### `pente`

- **Source** : MNT de 2 m en EPSG:2056, assemble par `tools/GG_prepare_data/0_1_bis_mnt_dalles_assemblage.ipynb` a partir de swissALTI3D (swisstopo) et de RGE ALTI 1 m (IGN). Le fichier attendu contient des **altitudes** : un raster de pente (comme `pente_2056.tif`) donne un resultat faux.
- **Calcul** (`lib/attributes/common/pente.py`) : altitude aux deux extremites du segment, pente = |dz| / longueur x 100, puis lissage gaussien sur les segments voisins (sigma 1, 2 sauts). Marche et velo : sur les ponts et tunnels OSM, l'altitude du MNT est remplacee par une interpolation entre les extremites de l'ouvrage.
- **Agregation** : marche et velo prennent la pente lissee du segment (`edge_join`, colonne `pente`, en %). Un segment sans altitude reste NaN (`keep_nan`). Clip 15 pour les deux reseaux : toute pente de 15 % ou plus recoit la moins bonne valeur. Avant le 23.12.2026, la marche faisait la `sum` des pentes dans un buffer de 10 m.
- **Limites** : les segments tres courts amplifient les erreurs d'altitude; montee et descente ne sont pas distinguees (`slope_pct_signed` donne la pente orientee dans le sens du trace, non utilisee); un ouvrage sans noeud d'appui hors ouvrage garde l'altitude du MNT.
- **Mentions** : Office federal de topographie swisstopo, swissALTI3D; IGN, RGE ALTI 1 m, licence ouverte Etalab 2.0.

### `accident`

- **Source** : une ligne par accident corporel, 2021-2025, dans le perimetre du Grand Geneve. Suisse : OFROU. France : BAAC. Les deux couches sortent du meme notebook, `tools/GG_prepare_data/0_1_bis_accident_unifiee.ipynb` (parametre `RESEAU`).
- **Marche** : `accidents_pieton_GG_2021_2025.gpkg`, 1 006 accidents impliquant un pieton (791 en Suisse, 215 en France). Suisse : `AccidentInvolvingPedestrian`. France : au moins un usager pieton (`catu` = 3). Les usagers de trottinettes et autres engins ne sont pas comptes comme pietons. GG : buffer 150 m, clip 4; GE : buffer 100 m, clip 6. Pour GG, au 23.12.2026, sur le reseau d'avant l'ajout des voies cyclables, 12 % des segments ont au moins un accident a moins de 150 m et 2 % en ont 4 ou plus. Remplace `Merged_GG_2019_2023.shp` (tous modes).
- **Velo** : `accidents_velo_GG_2021_2025.gpkg`, 1 386 accidents impliquant un velo (1 251 en Suisse, 135 en France). Suisse : `AccidentInvolvingBicycle`, sans les pertes de maitrise (type `at0`), surtout des chutes seules tres peu recensees en France. France : `catv` 1 et 80, velos a assistance electrique inclus. Clip 10.
- **Preparation** : aucun filtre. Un accident entre un velo et un pieton est dans les deux couches.
- **Limites** : comptage non rapporte au trafic; un accident compte pour tous les segments du buffer; recensement plus faible cote francais.

### `charge`

- **Marche** : raster de densite de passage automobile du Panel Lemanique (10 m). Seuls les carreaux touches par le reseau sont lus, valeur multipliee par 1 000 000, moyenne ponderee par la longueur du segment dans chaque carreau. Clip 2307. Un segment sans donnee reste NaN.
- **Velo** : plan de charges du trafic individuel motorise de l'OFROU, jour moyen, etat actuel, en vehicules par jour (`VOLVEHPRT(AP)`, lu sous le nom `VOLVEHPR~1`). Les deux sens d'un meme lien sont additionnes. Le systeme de coordonnees declare est faux et corrige a la lecture. Clip 20 000. Choix assume (`zero_if_missing`) : un segment sans lien du modele est compte sans trafic. C'est le cas de 77 % des segments; l'hypothese est que le modele couvre les axes importants.
- **Limites** : la marche mesure une densite de traces d'un panel, le velo un trafic modelise : les deux valeurs ne se comparent pas. La geometrie du modele OFROU est simplifiee, donc certains axes tombent hors du rectangle.

### `eclairage`

- **Source** : carte de pollution lumineuse du Grand Geneve (SITG, 2023), raster de 1 m. Valeur : nombre de sources lumineuses artificielles visibles depuis chaque point.
- **Calcul** (`lib/attributes/common_GG_GE/eclairage.py`) : un point tous les 2 m, maximum du raster dans un carre de 3 m autour. Score = `min(1, log(1 + n_moy) / log(11)) x (1 - plus long troncon noir / longueur)`.
- **Sans donnee** : choix assume (`zero_if_missing`), un segment entierement hors du raster est compte non eclaire, donc avec la moins bonne valeur (velo : 252 segments au 22.12.2026; marche : 74 au 23.12.2026, avant l'ajout des voies cyclables).
- **Limites** : nombre de sources et non eclairement; eclairage prive inclus; extinctions nocturnes non prises en compte.

### `coupure`

- **Source** : hierarchie routiere de l'agglomeration (`AGGLO_HIERARCHIE_ROUTE`) : primaire, secondaire, tertiaire. Autoroutes, bretelles et routes sans classe sont ignorees. Le fichier est fixe dans `lib/attributes/common_GG_GE/coupure.py`, sauf si la ligne `coupure` de l'Excel en donne un autre.
- **Calcul en 2_2** : rectangle de 10 m autour du segment, prolonge de 10 m par defaut. La route colineaire donne la classe du cycliste (4 s'il n'y en a pas). Intensite = `1 - (1 - ecart / 3) / (1 + n_eff / 2)`, ou `ecart` est la difference de classe avec la route croisee la plus importante et `n_eff` le nombre pondere de branches croisees (`COUPURE_POIDS_BRANCHE`).
- **Cas particuliers** : x 0.75 si un feu OSM est a moins de 10 m du croisement; 0 si le segment est en tunnel; NaN pres d'un giratoire.
- **Limites** : les ponts et les routes denivelees peuvent compter comme des coupures.

### `interaction_tram`

- **Sources** : rails de tram (`GMO_GRAPHE_FERROVIAIRE_REGION`, SITG), voies de transport collectif (`OTC_AMENAG_TRANSPORT_COLLECTIF`, SITG), et un complement saisi a la main entre Moillesulaz et Annemasse (`tram_site_propre_complement`).
- **Calcul** : part du segment a moins de 5 m d'un rail partage avec la circulation, 0 pour les amenagements cyclables separes. Un croisement de rail au sol avec un angle d'au moins 30 degres donne au moins 0.5. La couche OTC et le complement servent a reperer les rails en site propre : ils ne comptent que pour les croisements, pour ne pas penaliser une piste qui longe un site propre.
- **Limites** : depend de la completude de la couche OTC; le complement manuel est a tenir a jour.

### Marche GE : sources propres au canton

Ces attributs ont un module dans `lib/attributes/GE/` (sauf `tp` et `temperature`, lus par le module commun). Ils remplacent la version GG, ou n'existent que pour GE. Fichiers relatifs a `Data/input/attributs/GE/`.

| Attribut | Fichier | Objets gardes | Methode `how`, buffer | Clip | Impact |
|---|---|---|---|---:|---|
| `lac_cours_deau` | `lac_cours_deau/` `CAD_NATURE_SOL` | `GENRE` : eau stagnante, cours d'eau (sans les cours d'eau enterres) | `presence`, 50 m | - | favorable |
| `espaces_ouverts` | `espaces_ouverts/` `OBS_EQUIPEMENTS_ESPACES_PUB` | `TYPE` : ESPACE PUBLIC | `presence`, 1 m | 2 (sans effet) | favorable |
| `rez_actif` | `rez_actif/` `REG_ENTREPRISE_ETABLISSEMENT` | mots-cles dans `BRANCHE` : commerces, restauration, guichets, loisirs | `count`, 50 m | 10 | favorable |
| `amenite` | `amenite/` `REG_ENTREPRISE_ETABLISSEMENT` | mots-cles dans `BRANCHE` : sante, education, culture, sport, culte, services publics | `count`, 75 m | 6 | favorable |
| `tp` | `tp/` `TPG_ARRETS` | tous | `presence`, 150 m | - | favorable |
| `bruit` | `bruit/` `SPBR_SECTEUR_EXPOSE_AU_BRUIT_2025` | tous (polygones) | `presence`, 1 m | - | defavorable |
| `temperature` | `temperature/` `CLIMAT_TEMPERATURE_14H00_P1_2020` | raster de 10 m, une ligne sur 2 et une colonne sur 3 | `raster`, 250 m | 40 | defavorable |
| `conflit_md` | `conflit_md/RP_final_25112025.shp` | tous, `Partage_us` converti en score | `mean`, 1 m | 2 | defavorable |
| `canopee` | `canopee/` `SIPV_ICA_MNC_2023` | tous, contours simplifies | `area_ratio`, 30 m | 0.99 | favorable |
| `largeur_trottoir` (poids 0) | `network_couche_OCT.shp/RP_final_25112025.shp` | tous, `Largeur` convertie en score | `mean`, 1 m | - | favorable |
| `chemin` (poids 0) | `domaine_routier/` `CAD_DOMAINE_ROUTIER` | `OBJET` : Chemin | `presence`, 1 m | - | favorable |
| `stationnement_genant` | `stationnement_genant/` `FDP_STATIONNEMENT_GENANT_PIETON_CONTRAVENTION` | tous | `count`, 25 m | 10 | defavorable |
| `zone_apaisee` | `vitesse/` `OTC_LIMITATIONS_VITESSE` | `TYPE_LIMIT` : zone 30, prescriptions 30 et 20 km/h | `area_ratio`, 10 m | - | favorable |
| `zone_pietonne` | `vitesse/` `OTC_ZONE_MODERATION_TRAFIC` | `TYPE_ZONE` : zone pietonne, zone de rencontre (20) | `area_ratio`, 10 m | - | favorable |
| `vitesse` | `vitesse/` `OTC_LIMITATIONS_VITESSE` | `TYPE_ZONE` = 0 : 40 km/h et plus | `area_ratio`, 10 m | - | defavorable |

- **Poids 0** : `largeur_trottoir` et `chemin` sont inclus dans l'indice avec tous leurs poids a 0. Ils ne pesent que dans l'indice non pondere.
- **`conflit_md`** : trafic motorise 4, mixite velos sur piste-trottoir 3, mixite avec ayants droit motorises 2, mixite velos 1; « Aucun » et vide n'ont pas de score. Avec le clip 2, les classes 2, 3 et 4 recoivent la meme valeur.
- **`largeur_trottoir`** : de 5 (tres large) a 0 (pas de trottoir); « Incertain » n'a pas de score.
- **`vitesse`** : un segment hors de toute zone SITG vaut 0, comme un segment en zone 30, donc la meilleure valeur.
- **`bruit`** : presence ou absence d'un secteur expose, et non un niveau de bruit. Les valeurs GE et GG ne se comparent pas.
- **`canopee`** : la simplification des contours (0,01 degre) deforme les surfaces.
- **`temperature`** : temperature a 14 h (2020), alors que GG et le velo utilisent une temperature de surface Landsat 2025.

`fontaine`, `banc`, `toilette`, `connectivite`, `traversees`, `pente`, `air`, `environnement_ouvert_naturel`, `accident`, `charge` et `eclairage` ont la meme source et la meme preparation que pour GG. `zone_apaisee`, `zone_pietonne`, `largeur_trottoir` et `stationnement_genant` n'existent pas pour GG.

## Calcul des indices (3_1, 3_2)

Code : `lib/index_compute.py` (3_1) et `lib/index_aggregate.py` (3_2). Les paramètres du run sont dans la première cellule des notebooks `3_1_*_compute_index` et `3_2_*_aggregated_index`.

### Préparation des attributs

- Attributs retenus : `include_in_index_<T>` vrai. La colonne `<attribut>_<buffer_size_<T>>` de `step2_features` devient `<attribut>` ; un attribut absent arrête le calcul (relancer 1_1 et 2_2).
- `part_attributs_manquants` : part des attributs NaN du segment avant remplissage (exportée). Avec `MAX_MISSING_SHARE`, les segments au-dessus du seuil ont tous leurs indices à NaN avant le min-max.
- Remplissage selon `missing_value_strategy` : `zero_if_missing` (défaut), `median_if_missing`, `mean_if_missing`, `keep_nan` (NaN gardés, ignorés dans les moyennes), `sans_objet` (simple repère pour les attributs sans NaN possible, aucun remplissage).
- Vélo, doublons parallèles : un segment non dédié (`infra_cyclable` < 0,5) dont au moins 80 % de la longueur est couverte par le rectangle (10 m de demi-largeur, extrémités plates) d'un segment parallèle (angle ≤ 30°) portant un aménagement dédié dessiné à part (`highway` cycleway, path, footway, pedestrian, track, bridleway) est retiré de l'indice. Les segments retirés sont dans `step3_doublons_paralleles.gpkg`.
- Histogrammes (valeurs non nulles, avant clip, avec le clip de l'Excel en rouge) : planche `attributes_distributions_nonzero.png` et `individual_histogram_attribut/<attribut>.png` ; statistiques dans `attributes_statistics.csv`.
- Normalisation : clip à `clip_<T>` (valeur non numérique ignorée), min-max sur [0, 1] par attribut, puis `1 - x` pour les attributs `defavorable`. Les attributs exportés dans `step3_index` sont ces valeurs normalisées (plus = mieux).

### Indice par segment

- Somme pondérée des attributs présents : avec `NAN_POLICY = "ignore"`, un attribut NaN ne compte pas pour le segment (moyenne pondérée sur les attributs présents, ramenée à la somme des poids). Un attribut de poids 0 n'entre pas.
- Vélo : `bike_index` = somme pondérée par `initial_weight`, puis min-max sur [0, 1]. Sous-indices `Classe_<classe>` avec `class_weight`.
- Marche, geoweighted : un segment est urbain (`urbain = 1`) si son milieu est dans la tache urbaine dilatée de `TACHE_URBAINE_BUFFER_M` (limite comprise). Son indice est la moyenne pondérée avec les poids de son régime (`urban_weight` ou `non_urban_weight`), divisés par leur somme, pour que le régime dont la somme des poids est la plus grande n'ait pas mécaniquement des scores plus hauts. Le min-max final est commun aux deux régimes (même échelle). Sous-indices `Classe_<classe>` : même méthode avec `class_weight_urban` / `class_weight_non_urban` ; une classe dont tous les poids d'un régime sont nuls est NaN dans ce régime.
- Unweighted : `<index>_unweighted` et, pour la marche, `Classe_<classe>_unweighted`, tous les attributs à poids 1.
- Marche, masque RD hors agglo (territories.py, `rd_hors_agglo`) : un segment dont au moins 80 % de la longueur est colinéaire (écart d'angle < 15°, à moins de 2 m) à une route départementale hors agglomération a `walk_index` et `walk_index_unweighted` à NaN (`rd_hors_agglo_masked`, `rd_hors_agglo_overlap_ratio`).
- Poids effectifs (`poids_effectifs*.csv`) : poids nominal, écart-type et poids effectif (poids × écart-type) de chaque attribut, par régime pour la marche.

### Score hiérarchisé (vélo)

- `classe_socle` F : agrégation pondérée par `initial_weight` des attributs `socle = True` de l'Excel, NaN ignorés. `SOCLE_AGG` : `mean` (compensatoire), `median` (médiane pondérée), `geomean` (moyenne géométrique avec un plancher de 0,1, peu compensatoire).
- `classe_bonus` B : moyenne pondérée des autres attributs, min-maxée sur [0, 1] si `BONUS_MINMAX`.
- `bike_index_hierarchised` = F + gate · (1 − F) · B, sans min-max final (jamais > 1). gate vaut 0 sous `SOCLE_THRESHOLD − SOCLE_DELTA`, 1 au-dessus de `SOCLE_THRESHOLD + SOCLE_DELTA`, et monte linéairement entre les deux (marche franche au seuil si `SOCLE_DELTA = 0`).
- `seuil_atteint` = 1 si F ≥ `SOCLE_THRESHOLD`. Contrôles : `socle_histogramme.png` (distribution de F et comparaison des deux indices, en km) et `socle_km_par_seuil.csv`.

### Exports de 3_1

- `step3_index.parquet` / `.csv` : tous les segments (lus par 3_2), EPSG:4326.
- `step3_index.gpkg` : couche `step3_index` (tous les segments). Marche : couches `step3_index_urban` et `step3_index_non_urban`, limitées aux segments du régime dont `walk_index` est défini (pas de NaN dans QGIS) ; chaque couche porte `walk_index`, `walk_index_unweighted`, les classes et `urbain`.
- `step3_index_segments_interet.gpkg` (seulement si `interest_segments` est défini dans territories.py) : segments qui suivent une ligne de cette couche, avec toutes les colonnes de `step3_index`, plus `interet_nom` (lieu), `interet_part` (part du segment couverte) et `interet_distance_m` (distance moyenne à la ligne). Un segment est gardé si au moins 50 % de sa longueur est à moins de 15 m (marche) ou 10 m (vélo) de la ligne, avec un écart de direction d'au plus 30° (paramètres en tête de `lib/interest_segments.py`).
- `step3_parametres.json` : paramètres du run (seuil et rampe du socle, agrégation, dilatation de la tache urbaine, nan_policy...) et colonnes de poids utilisées, relus par l'analyse des poids (4_1).

### Agrégation (3_2)

- Unités : `aggregation_units` de territories.py (GG : GIREC, secteurs infra-communaux GG = GIREC à Genève, IRIS en France et communes vaudoises limités aux terres du périmètre, carreaux de 200 m ; GE : GIREC et carreaux de 200 m).
- Chaque segment est découpé par les polygones qu'il intersecte (un segment à cheval sur une limite compte dans les deux, pour sa longueur dans chacun) ; poids = longueur du morceau dans le polygone.
- Moyenne pondérée qui ignore les NaN au numérateur et au dénominateur, colonne par colonne : un polygone sans valeur pour une colonne reçoit NaN. Les colonnes 0/1 donnent une part de longueur (`urbain` : part de réseau urbain ; `rd_hors_agglo_masked` : part masquée). Les polygones sans indice sont retirés.
- Marche : couches `<unité>_urban` et `<unité>_non_urban`, moyennes calculées sur les seuls segments du régime.

## Analyse des poids (4_1)

Même méthode pour les deux réseaux (`lib/weight_analysis.py`, reprise de l'analyse vélo). Une couche = un jeu d'unités et les colonnes de poids de son indice : marche, carreaux `_urban` (`urban_weight`, `class_weight_urban`) et `_non_urban` (`non_urban_weight`, `class_weight_non_urban`), segments du régime en option ; vélo, carreaux et segments (`initial_weight`, `class_weight`, `socle`).

- Poids : Excel du réseau, attributs `include_in_index_<T> = True` présents dans la couche (même filtre que 3_1) ; poids vides lus comme 0.
- NaN : même règle que 3_1 (`nan_policy = "ignore"`). Contribution c_a = w_a x_a / (somme des w des attributs présents de l'unité) ; un attribut NaN contribue 0. Seules les unités sans indice sont retirées.
- Calibration : 3_1 min-maxe une somme pondérée, l'indice est donc affine de la moyenne pondérée reconstruite Ŷ. On estime Y ≈ α + β Ŷ par moindres carrés pour chaque cible (classes et indice) ; tableau de fidélité (r, α, β, R², MAE). Au segment R² ≈ 1 (arrondi à 4 décimales) ; au carreau l'écart vient de la moyenne par carreau de 3_2. Marche : au carreau, `walk_index` est moins bien reconstruit que les classes, car les segments du masque RD hors agglo ont un indice NaN mais leurs attributs entrent dans la moyenne du carreau.
- Sections : 1 distribution (%0, %1, IQR, P5–P95, skew) ; 2 part du score moyen vs poids nominal ; 3 part de variance Cov(β c_a, Y)/Var(Y), résidu inclus (somme 100 %), et poids effectifs OLS ; 3 bis matrice β² Cov(c_a, c_b)/Var(Y) dans chaque classe (effet propre, covariance, résidu) ; 3 ter classes → indice (poids implicite d'une classe = somme des poids d'indice de ses attributs) ; 4 déficit w̃_a (1 − x_a), toutes unités et quartile inférieur de l'indice ; 5 Spearman attribut × score ; 6 indice pondéré vs `<index>_unweighted` (Spearman, changement de quintile, parts de variance à poids égaux) ; 8 (vélo) classe socle : composition, part des unités au-dessus du seuil T de `step3_parametres.json`, variance, lien avec `bike_index_hierarchised`, corrélations (reconstruction exacte seulement avec `socle_agg = "mean"`).
- Alertes de la synthèse : quasi mort (poids > 0 et > 90 % d'unités à 0), sous-représenté (part du score moyen < 25 % du poids nominal), classe seulement / indice seulement, sens inverse (Spearman avec l'indice < −0,05).
- Sorties : `step-4/analyse_poids/` (PNG de chaque section, mêmes noms que l'ancienne analyse vélo) et `analyse_poids_{network}.xlsx`.

## Points a consolider

Les points suivants doivent etre verifies avant de considerer ce document comme complet :

- marche, `amenite` et `rez_actif` : les listes de valeurs sont en tete de `amenite.py` et `rez_actif.py` (`lib/attributes/common/` pour GG, `lib/attributes/GE/` pour GE), a valider;
- completer les sources marquees [À COMPLÉTER] dans « Sources non OSM » (`air`, `temperature`, couverture du sol) et les conditions de diffusion;
- relire les tableaux a chaque changement d'un des quatre classeurs (buffer, methode, clip, source).
