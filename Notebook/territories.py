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
        # Tache urbaine (vitesse de base 50 / 80 km/h en 1_1)
        "urban_footprint": "network_agreg/AGGLO_TACHE_URBAINE_2022.gpkg",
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
        "aoi_shapefile": "network_agreg/CAD_LIMITE_CANTON-SHP/CAD_LIMITE_CANTON_POLYGON.shp",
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
        # Pas de liste de communes : l'ancienne était une copie de celle de GG.
        "places": [],
    },
}
