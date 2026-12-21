# environnement_ouvert_naturel.py
"""Attribut `environnement_ouvert_naturel` (marche et vélo) : prairies, cultures, vigne et vergers de la couverture du sol (SIPV_MN_CARTO_GG), découpés au périmètre."""
from __future__ import annotations

from lib import attributes_common as ac

CLASS_COLUMN = "vegetation"     # colonne des classes dans le gpkg de couverture du sol
CLASSES = [
    "Prairies humides",
    "Prairies sèches",
    "Prairies extensives",
    "Prairies d'altitudes",
    "Cultures et prairies intensives",
    "Vigne",
    "Verger",
]


def prepare(run, row, ctx):
    return ac.land_cover_classes(ctx.files[0], CLASSES, ctx.aoi, class_column=CLASS_COLUMN)
