# lac_cours_deau.py
"""Attribut marche `lac_cours_deau` (GE) : surfaces d'eau à ciel ouvert de la nature du sol (SITG CAD_NATURE_SOL)."""
from __future__ import annotations

from lib import attributes_common as ac

GENRES = ["eau stagnante", "cours d'eau"]     # valeurs de GENRE gardées (« cours d'eau enterré » exclu)


def prepare_walk(run, row, ctx):
    return ac.keep_values(ac.read_source(run, row, ctx), "GENRE", GENRES)
