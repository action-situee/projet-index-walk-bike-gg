"""Ce qui change d'un territoire à l'autre.

Un clone ne garde que l'entrée de son territoire (et `TERRITORY` dans config.py
pointe dessus). Les chemins sont relatifs à `config.INPUT_ROOT`.

Ajouter ici, au fil du refacto, tout ce qui dépend du territoire : sources
externes des attributs, unités d'agrégation de 3_2, masques propres à un
territoire... Rien de territorial ne doit rester écrit en dur dans un notebook.
"""
from __future__ import annotations

TERRITORY_CONFIG: dict[str, dict] = {
    "GG": {
        "label": "Grand Genève",
        # Sous-dossiers de lib/attributes/ où chercher le module d'un attribut, dans cet ordre
        # (un dossier absent est ignoré)
        "attribute_folders": ["GG", "common_GG_GE", "common"],
        # Périmètre d'étude (AOI) des étapes 0 et 1
        "aoi_shapefile": "network_agreg/AGGLO_PERIMETRE_AVEC_LAC-SHP/AGGLO_PERIMETRE_AVEC_LAC.shp",
        # Extraits OSM locaux lus par lib/osm_source.py (produits par tools/prepare_osm_local.py)
        #   full    : tout le fichier, nettoyé pour OSMnx (attributs, 0_2)
        #   network : ways highway / public_transport et nœuds utiles au réseau (0_1)
        "osm_files": {
            "full": "osm_raw/GG_clean.osm",
            "network": "osm_raw/GG_network.osm",
        },
        # Schéma cyclable d'agglomération, fusionné avec OSM dans 0_1_bike (infra_cyclable)
        "cycling_schema": "network_agreg/AGGLO_SCHEMA_CYCLABLE.gpkg",
        # Tache urbaine : vitesse de base 50 / 80 km/h (1_1) et régime urbain / non urbain de l'indice walk (3_1)
        "urban_footprint": "network_agreg/AGGLO_TACHE_URBAINE_2022.gpkg",
        # Masque RD hors agglo de l'indice walk (3_1) : routes départementales françaises hors
        # agglomération, dont les segments colinéaires sont mis à NaN dans l'indice
        "rd_hors_agglo": [
            {"name": "RD_01",
             "routes": "network/datagouv/RD_01/limitation_vitesse.shp",
             "agglo": "network/datagouv/RD_01_agglo/zone_agglo.shp"},
            {"name": "RD_74",
             "routes": "network/datagouv/RD_74/RRD74_Hierarchisation.shp",
             "agglo": "network/datagouv/RD_74_agglo/rd en agglo haute savoie.shp"},
        ],
        # Segments d'intérêt (voie verte d'Annemasse, quai du Général-Guisan...) : gpkg de lignes,
        # couche à lire et colonne du nom du lieu. 3_1 exporte à part les segments de l'indice qui suivent ces
        # lignes (lib/interest_segments.py). Facultatif : sans cette clé, pas d'export à part.
        "interest_segments": {"path": "network_agreg/GG_SEGMENTS_INTERET.gpkg", "layer": "rues", "name": "nom_rue"},
        # Unités d'agrégation de 3_2 : nom -> fichier et identifiant, ou "builder" (fonction de
        # lib/index_aggregate.py qui construit la couche à partir de "contours")
        "aggregation_units": {
            "girec": {"path": "network_agreg/GEO_GIREC-SHP/GEO_GIREC.shp", "id": "OBJECTID"},
            "gg_infra_communal": {"builder": "gg_infra_communal", "id": "unit_id"},
            "carreau200": {"path": "network_agreg/AGGLO_CARREAU_200-SHP/AGGLO_CARREAU_200.shp", "id": "GRID_ID"},
        },
        # Contours lus par le builder gg_infra_communal (GIREC à Genève, IRIS en France, communes vaudoises)
        "contours": {
            "girec": "network_agreg/GEO_GIREC-SHP/GEO_GIREC.shp",
            "iris": ("network_agreg/CONTOURS-IRIS-PE/"
                     "1_DONNEES_LIVRAISON_2025-09-00130/CONTOURS-IRIS-PE_3-0_GPKG_LAMB93_FXX-ED2025-01-01/"
                     "contours-iris-pe.gpkg"),
            "communes": "network_agreg/swissboundaries3d_2026-01_2056_5728/swissBOUNDARIES3D_1_5_TLM_HOHEITSGEBIET.shp",
            "cantons": "network_agreg/swissboundaries3d_2026-01_2056_5728/swissBOUNDARIES3D_1_5_TLM_KANTONSGEBIET.shp",
            "lac": "network_agreg/GEO_LAC_LEMAN-SHP/GEO_LAC_LEMAN.shp",
        },
        # Communes utilisées seulement si l'AOI est géocodée au lieu d'être lue
        # dans le shapefile (AOI_MODE = "geocode" dans config.py)
        "places": [
            "Genève, Switzerland",
            "Vandoeuvres, Switzerland",
            "Cologny, Switzerland",
            "Collonge-Bellerive, Switzerland",
            "Choulex, Switzerland",
        ],
    },
    "GE": {
        "label": "Canton de Genève",
        "attribute_folders": ["GE", "common_GG_GE", "common"],
        "aoi_shapefile": "network_agreg/shp_geneva_canton_boundaries/geneva_canton_boundaries.shp",
        # À PRODUIRE : aucun extrait OSM GE n'existe encore (2026-12-21).
        # `python tools/prepare_osm_local.py --territory GE --extract-from <pbf large>`
        # le découpe avec le périmètre CAD_LIMITE_CANTON.
        "osm_files": {
            "full": "osm_raw/GE_clean.osm",
            "network": "osm_raw/GE_network.osm",
        },
        # Même schéma d'agglomération (il couvre le canton) : à vérifier sur GE.
        "cycling_schema": "network_agreg/AGGLO_SCHEMA_CYCLABLE.gpkg",
        # Même tache urbaine d'agglomération : à vérifier sur GE.
        "urban_footprint": "network_agreg/AGGLO_TACHE_URBAINE_2022.gpkg",
        # Pas de masque RD (routes françaises) ni d'unités d'agrégation définies pour GE : à compléter.
        "rd_hors_agglo": [],
        "aggregation_units": {"girec": {"path": "network_agreg/GEO_GIREC-SHP/GEO_GIREC.shp", "id": "OBJECTID"},

            "carreau200": {"path": "network_agreg/AGGLO_CARREAU_200-SHP/AGGLO_CARREAU_200.shp", "id": "GRID_ID"},},
        # Pas de liste de communes : l'ancienne était une copie de celle de GG.
        "places": [],
    },
    "LS": {
        "label": "Lausanne",
        "attribute_folders": ["LS", "common_GG_GE", "common"],
        "aoi_shapefile": "network_agreg/shp_lausannne_agglo_boundaries/lausanne.shp",
        # À PRODUIRE : aucun extrait OSM LS n'existe encore (2026-12-21).
        # `python tools/prepare_osm_local.py --territory LS --extract-from <pbf large>`
        # le découpe avec le périmètre CAD_LIMITE_CANTON.
        "osm_files": {
            "full": "osm_raw/LS_clean.osm",
            "network": "osm_raw/LS_network.osm",
        },
        # Même schéma d'agglomération (il couvre le canton) : à vérifier sur LS.
        "cycling_schema": [],
        # Même tache urbaine d'agglomération : à vérifier sur LS.
        "urban_footprint": "network_agreg/LAUSANNE/LS_TACHE_URBAINE.gpkg",
        # Pas de masque RD (routes françaises) ni d'unités d'agrégation définies pour LS : à compléter.
        "rd_hors_agglo": [],
        "aggregation_units": [],
        # Pas de liste de communes : l'ancienne était une copie de celle de GG.
        "places": [],
    },
}




