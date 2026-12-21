# n_traversees_feux.py
"""Attribut marche `n_traversees_feux` (comptage, compute_step2) : traversées retenues ET à feux. Règles de sélection : lib/attributes/n_traversees.py."""
from __future__ import annotations

from lib.attributes.n_traversees import kept_crossings


def prepare_walk(run, row, ctx):
    gdf = kept_crossings(ctx)
    gdf["filtered"] = (gdf["crossing_kept"] & gdf["is_signal"]).astype(int)
    return gdf
