# espaces_ouverts.py
"""Attribut marche `espaces_ouverts` (GE) : espaces publics de l'observatoire (SITG OBS_EQUIPEMENTS_ESPACES_PUB)."""
from __future__ import annotations

from lib import attributes_common as ac

TYPES = ["ESPACE PUBLIC"]     # valeurs de TYPE gardées (les « EQUIPEMENT PUBLIC - ... » sont exclus)


def prepare_walk(run, row, ctx):
    return ac.keep_values(ac.read_source(run, row, ctx), "TYPE", TYPES)
