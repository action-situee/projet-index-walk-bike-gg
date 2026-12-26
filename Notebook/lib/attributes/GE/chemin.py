# chemin.py
"""Attribut marche `chemin` (GE) : surfaces « Chemin » du domaine routier (SITG CAD_DOMAINE_ROUTIER)."""
from __future__ import annotations

from lib import attributes_common as ac

OBJETS = ["Chemin"]     # valeurs de OBJET gardées


def prepare_walk(run, row, ctx):
    return ac.keep_values(ac.read_source(run, row, ctx), "OBJET", OBJETS)
