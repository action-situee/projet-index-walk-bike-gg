# zone_apaisee.py
"""Attribut marche `zone_apaisee` (GE) : zones à vitesse apaisée (SITG OTC_LIMITATIONS_VITESSE) : zones 30,
prescriptions 30 et 20 km/h.

Les zones de rencontre et zones piétonnes sont comptées dans `zone_pietonne`."""
from __future__ import annotations

from lib import attributes_common as ac

TYPES = ["Zone 30 km/h", "Prescription 30 km/h", "Prescription 20 km/h"]     # valeurs de TYPE_LIMIT gardées


def prepare_walk(run, row, ctx):
    return ac.keep_values(ac.read_source(run, row, ctx), "TYPE_LIMIT", TYPES)
