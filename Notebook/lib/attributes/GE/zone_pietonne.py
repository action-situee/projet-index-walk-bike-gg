# zone_pietonne.py
"""Attribut marche `zone_pietonne` (GE) : zones piétonnes et zones de rencontre (SITG OTC_ZONE_MODERATION_TRAFIC)."""
from __future__ import annotations

from lib import attributes_common as ac

TYPES = ["Zone piétonne", "Zone de rencontre (20)"]     # valeurs de TYPE_ZONE gardées


def prepare_walk(run, row, ctx):
    return ac.keep_values(ac.read_source(run, row, ctx), "TYPE_ZONE", TYPES)
