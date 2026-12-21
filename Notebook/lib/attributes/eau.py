# eau.py
"""Attribut vélo `eau` : couche OSM `lac_cours_deau` de step-0 (meta_attribute ; lignes waterway et surfaces d'eau), lue telle quelle."""
from __future__ import annotations

from lib import attributes_common as ac


def prepare_bike(run, row, ctx):
    return ac.generic(run, row, ctx)
