# lac_cours_deau.py
"""Attribut marche `lac_cours_deau` : couche OSM `lac_cours_deau` de step-0 (lignes waterway et surfaces d'eau), lue telle quelle."""
from __future__ import annotations

from lib import attributes_common as ac


def prepare_walk(run, row, ctx):
    return ac.generic(run, row, ctx)
