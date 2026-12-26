# amenite.py
"""Attribut `amenite` : couche OSM `amenite` de step-0, filtrée sur la valeur du tag amenity.

Marche : équipements et services (AMENITE_WALK). Vélo : commerces et loisirs (AMENITE_BIKE), mêmes
valeurs que le rez actif de la marche, comme dans l'ancien 2_1 vélo."""
from __future__ import annotations

from lib import attributes_common as ac

# Valeurs OSM amenity gardées (filtered = 1)
AMENITE_WALK = {
    "hospital", "clinic", "doctors", "dentist", "pharmacy",
    "school", "kindergarten", "college", "university",
    "library", "public_bookcase", "arts_centre", "museum",
    "place_of_worship",
    "police", "fire_station", "townhall", "courthouse",
    "post_office",
    "community_centre", "social_facility",
}
AMENITE_BIKE = {
    "restaurant", "cafe", "bar", "pub", "fast_food", "ice_cream", "biergarten",
    "bank", "atm", "bureau_de_change",
    "cinema", "theatre", "nightclub", "casino",
    "marketplace", "vending_machine",
}


def prepare_walk(run, row, ctx):
    return ac.keep_values(ac.read_source(run, row, ctx), "amenity", AMENITE_WALK)


def prepare_bike(run, row, ctx):
    return ac.keep_values(ac.read_source(run, row, ctx), "amenity", AMENITE_BIKE)
