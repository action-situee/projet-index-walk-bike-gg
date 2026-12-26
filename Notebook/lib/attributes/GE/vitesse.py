# vitesse.py
"""Attribut marche `vitesse` (GE) : zones hors modération de trafic (SITG OTC_LIMITATIONS_VITESSE, 40 km/h et plus).

Avec how = area_ratio : part du tampon du segment dans ces zones. Un segment hors de toute zone vaut 0,
comme un segment en zone 30."""
from __future__ import annotations

from lib import attributes_common as ac

TYPES_ZONE = [0]     # 0 = limite générale, prescription de 40 km/h et plus, autoroute


def prepare_walk(run, row, ctx):
    return ac.keep_values(ac.read_source(run, row, ctx), "TYPE_ZONE", TYPES_ZONE)
