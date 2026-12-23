# osm_infra.py
"""Typologie des aménagements à partir des tags OSM, commune aux réseaux vélo et marche.

- Vélo (0_1_bike) : classify_bike garde ou écarte une way, map_bike_infra donne infra_bike.
- Marche (0_1_walk) : espace_partage applique les mêmes règles et ne garde que les types
  partagés entre piétons et cyclistes (PARTAGE). Les deux réseaux restent indépendants :
  aucun ne lit les sorties de l'autre.
"""
from __future__ import annotations

import numpy as np

# --- Paramètres --------------------------------------------------------------
# Types infra_bike partagés entre piétons et cyclistes (attribut conflit_md, marche et vélo)
PARTAGE = {"voie_mixte", "bike_pedestrian_area", "footway_designe"}

# Classes conservées dans le réseau vélo (classify_bike)
BIKE_VALID_CLASSES = {
    "bike_cycleway", "bike_track", "bike_lane", "bike_shared",
    "bike_path", "bike_path_designated", "bike_pedestrian_area",
    "bike_footway_designated", "bike_footway_allowed",
    "bike_road",
}
MOTORIZED_HIGHWAYS = {
    "motorway", "trunk", "primary", "secondary", "tertiary",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
    "unclassified", "residential",
}

# Typologie infra_bike
CYCLEWAY_KEYS = ["cycleway", "cycleway:right", "cycleway:left", "cycleway:both"]
# cycleway=separate : la piste est dessinée à part, la route ne la porte pas
PISTE_CYCLEWAY_VALUES = {"track"}
BANDE_CYCLEWAY_VALUES = {"lane"}
BUS_CYCLEWAY_VALUES = {"share_busway", "shared_busway"}
BUSWAY_KEYS = ["busway", "busway:left", "busway:right", "busway:both"]
BUS_LANES_KEYS = ["bus:lanes", "bus:lanes:forward", "bus:lanes:backward",
                  "psv:lanes", "psv:lanes:forward", "psv:lanes:backward"]
SHARED_LANE_CYCLEWAY_VALUES = {"shared_lane"}                     # pictogrammes, chaussée partagée
CONTRESENS_CYCLEWAY_VALUES = {"opposite_lane", "opposite_track"}  # tagging ancien
PARTAGE_HIGHWAYS = {"track", "path", "bridleway"}
SHOULDER_CYCLEWAY_VALUES = {"shoulder"}                           # accotement (routes FR)


# --- Classification ----------------------------------------------------------
def classify_bike(row) -> str:
    hw = str(row.get("highway", "")).lower()
    bicycle = str(row.get("bicycle", "")).lower()
    access = str(row.get("access", "")).lower()

    if bicycle in {"no", "dismount"}:        # pied à terre obligatoire : hors réseau
        return "exclude"
    if hw == "service":                       # accès, parkings, cours : allège le graphe
        return "exclude"
    if access in {"no", "private"} and bicycle not in {"yes", "designated", "permissive"}:
        return "exclude"
    if hw == "cycleway":
        return "bike_cycleway"

    cws = [str(row.get(k, "")).lower() for k in ("cycleway", "cycleway:left", "cycleway:right", "cycleway:both")]
    if any("track" in x or "separated" in x for x in cws):
        return "bike_track"
    if any("lane" in x or "advisory" in x for x in cws):
        return "bike_lane"
    if any("shared" in x for x in cws):
        return "bike_shared"

    if hw in {"path", "track", "bridleway"}:
        return "bike_path_designated" if bicycle in {"designated", "yes"} else "bike_path"
    if hw in {"pedestrian", "living_street"}:
        return "bike_pedestrian_area"
    if hw == "footway" and bicycle in {"designated", "yes", "permissive"}:
        return "bike_footway_designated" if bicycle == "designated" else "bike_footway_allowed"
    if hw in MOTORIZED_HIGHWAYS:
        if hw in {"motorway", "motorway_link"} and bicycle not in {"yes", "designated"}:
            return "exclude"
        if hw in {"trunk", "trunk_link"} and bicycle not in {"yes", "designated", "permissive"}:
            return "exclude"
        return "bike_road"
    return "other"


def _tag_values(row, keys) -> set[str]:
    """Valeurs des tags (séparées par ';'), en minuscules."""
    vals = set()
    for k in keys:
        v = row.get(k, None)
        if v is None or (isinstance(v, float) and np.isnan(v)):
            continue
        vals |= {x.strip().lower() for x in str(v).split(";")}
    return vals


def map_bike_infra(row) -> str:
    """Typologie infra_bike à partir des seuls tags OSM (ordre = priorité)."""
    hw = str(row.get("highway", "")).lower()
    cw = _tag_values(row, CYCLEWAY_KEYS)
    bicycle = str(row.get("bicycle", "")).lower()
    segregated = str(row.get("segregated", "")).lower()
    bike_class = row.get("bike_class")

    if hw == "cycleway":
        return "voie_mixte" if segregated == "no" else "piste_cyclable"
    if hw == "path" and bicycle == "designated":
        return "piste_cyclable" if segregated == "yes" else "voie_mixte"
    if cw & PISTE_CYCLEWAY_VALUES:
        return "piste_cyclable"
    if cw & BANDE_CYCLEWAY_VALUES:
        return "bande_cyclable"
    if cw & CONTRESENS_CYCLEWAY_VALUES:
        return "contresens"
    busway = _tag_values(row, BUSWAY_KEYS) - {"no", "none", "nan", ""}
    bus_lanes = any("designated" in str(row.get(k, "")).lower() for k in BUS_LANES_KEYS)
    if cw & BUS_CYCLEWAY_VALUES or busway or bus_lanes:
        return "partage_bus"
    if cw & SHOULDER_CYCLEWAY_VALUES:
        return "accotement"
    if bike_class == "bike_footway_designated":
        return "footway_designe"
    if bike_class in {"bike_pedestrian_area", "bike_footway_allowed"}:
        return "bike_pedestrian_area"
    if hw in PARTAGE_HIGHWAYS:
        return "partage"
    if cw & SHARED_LANE_CYCLEWAY_VALUES:      # après "partage" pour ne pas déclasser un chemin
        return "chaussee_partagee"
    return "bike_road"


def espace_partage(row) -> str | None:
    """Type d'espace partagé piétons / cyclistes (valeur de PARTAGE), None si non partagé."""
    bike_class = classify_bike(row)
    if bike_class not in BIKE_VALID_CLASSES:      # vélo interdit, accès privé, service...
        return None
    tags = dict(row)
    tags["bike_class"] = bike_class
    infra = map_bike_infra(tags)
    return infra if infra in PARTAGE else None
