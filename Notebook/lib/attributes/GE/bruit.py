# bruit.py
"""Attribut marche `bruit` (GE) : secteurs exposés au bruit (SITG SPBR_SECTEUR_EXPOSE_AU_BRUIT_2025, polygones), tous gardés."""
from __future__ import annotations

from lib import attributes_common as ac


def prepare_walk(run, row, ctx):
    return ac.generic(run, row, ctx)
