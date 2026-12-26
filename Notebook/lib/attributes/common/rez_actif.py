# rez_actif.py
"""Attribut marche `rez_actif` : couche OSM `amenite` de step-0 (meta_attribute), filtrée sur les commerces et loisirs."""
from __future__ import annotations

from lib import attributes_common as ac

# Valeurs OSM amenity gardées (filtered = 1)
REZ_ACTIF_AMENITY = {
    "restaurant", "cafe", "bar", "pub", "fast_food", "ice_cream", "biergarten",
    "bank", "atm", "bureau_de_change",
    "cinema", "theatre", "nightclub", "casino",
    "marketplace", "vending_machine",
}


def prepare_walk(run, row, ctx):
    return ac.keep_values(ac.read_source(run, row, ctx), "amenity", REZ_ACTIF_AMENITY)
