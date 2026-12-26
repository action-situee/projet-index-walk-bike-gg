# canopee.py
"""Attribut `canopee` (marche et vélo) : forêts et végétation arborée de la couverture du sol (SIPV_MN_CARTO_GG), découpées au périmètre."""
from __future__ import annotations

from lib import attributes_common as ac

CLASS_COLUMN = "vegetation"     # colonne des classes dans le gpkg de couverture du sol
CLASSES = [
    "Forêts fermées de conifères",
    "Forêts fermées de feuillus",
    "Forêts ouvertes",
    "Forêts humides",
    "végétation urbaine",
    "Végétation arborée perturbée",
]


def prepare(run, row, ctx):
    return ac.land_cover_classes(ctx.files[0], CLASSES, ctx.aoi, class_column=CLASS_COLUMN)
