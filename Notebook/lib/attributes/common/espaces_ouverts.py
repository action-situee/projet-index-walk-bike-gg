# espaces_ouverts.py
"""Attribut marche `espaces_ouverts` : couche OSM `espaces_ouverts` de step-0, lue telle quelle."""
from __future__ import annotations

from lib import attributes_common as ac


def prepare_walk(run, row, ctx):
    return ac.generic(run, row, ctx)
