# traversees.py
"""Attribut dérivé marche `traversees` (2_2) : score à partir du nombre de traversées (toutes, et à feux)
autour de chaque segment et de la vitesse motorisée par segment.

Les comptages sont faits ici, à partir de step-0/crossing_nodes.parquet (règles de sélection des
traversées : n_traversees.py, même dossier). Ils n'ont pas de ligne dans l'Excel.

Dans l'Excel : how_<T> = derived. apply_attributes.apply_all appelle derive(features, ctx) après
la boucle des méthodes how.
ctx : run ; segment_speed (km/h par segment_id) ; out_name.
Réutilisé par tools/control_traversees.py (crossing_score_table).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from config import OPERATION_CRS
from lib import attributes_common as ac
from lib.feature_to_network import extract_buffer_feature
from .n_traversees import filter_crossings, load_crossings

# Comptage : traversées dans un rectangle à bouts plats autour du segment
CROSSINGS_FILE = "crossing_nodes.parquet"   # dans step-0 (0_1)
HALF_WIDTH_M = 10.0       # demi-largeur du rectangle, de chaque côté du segment
EXTEND_M = 5.0            # prolongement du segment à chaque bout

# Classes de vitesse : bornes droites incluses
SPEED_BINS   = [-np.inf, 10, 30, 50, np.inf]
SPEED_LABELS = ["no_car", "slow_cars", "normal", "intense"]

# Besoin de traversées par classe (0 = aucun besoin, 1 = besoin maximal)
BESOIN_BY_CLASS = {"no_car": 0.0, "slow_cars": 0.3, "normal": 0.7, "intense": 1.0}

# Colonnes de comptage écrites dans step2_features
COUNT_COL = f"n_traversees_{int(HALF_WIDTH_M)}"
SIGNAL_COUNT_COL = f"n_traversees_feux_{int(HALF_WIDTH_M)}"


def speed_class(speed_kph) -> pd.Series:
    """Classe de vitesse (catégorielle) ; vitesse manquante -> NaN."""
    return pd.cut(pd.Series(speed_kph), bins=SPEED_BINS, labels=SPEED_LABELS, right=True)


# Score traversées : c'est ici que se règle la logique du score
def compute_crossing_score(vitesse_classe, n_traversees, n_traversees_feux,
                           besoin_by_class=BESOIN_BY_CLASS):
    """
    score = 1 - besoin × (1 - offre)

    besoin : selon la classe de vitesse (besoin_by_class)
    offre  :
      - no_car, slow_cars : 1 dès qu'il y a une traversée, sinon 0 (pas de bonus feux)
      - normal, intense   : 1 si au moins une traversée à feux,
                            0.5 si traversée(s) sans feux uniquement,
                            0 si aucune traversée
    Classe inconnue (vitesse manquante) -> NaN.
    """
    cls = pd.Series(vitesse_classe).astype("object")
    n = pd.Series(n_traversees, index=cls.index)
    n_sig = pd.Series(n_traversees_feux, index=cls.index)

    besoin = cls.map(besoin_by_class).astype(float)

    has_any = n > 0
    has_sig = n_sig > 0
    car_heavy = cls.isin(["normal", "intense"])

    offre = np.where(
        car_heavy,
        np.where(has_sig, 1.0, np.where(has_any, 0.5, 0.0)),
        np.where(has_any, 1.0, 0.0),
    )
    offre = pd.Series(offre, index=cls.index).where(besoin.notna())

    score = 1 - besoin * (1 - offre)
    return besoin, offre, score


def crossing_score_table(speed_kph, n_traversees, n_traversees_feux,
                         besoin_by_class=BESOIN_BY_CLASS) -> pd.DataFrame:
    """Vitesse + comptages -> classe, besoin, offre, score (même index que speed_kph)."""
    speed = pd.Series(speed_kph)
    cls = speed_class(speed)
    cls.index = speed.index
    besoin, offre, score = compute_crossing_score(cls, n_traversees, n_traversees_feux, besoin_by_class)
    return pd.DataFrame({
        "vitesse_classe": cls.astype("object"),
        "besoin": besoin,
        "offre": offre,
        "score": score,
    }, index=speed.index)


def crossings_path(run):
    return run.step_dir(0, create=False) / CROSSINGS_FILE


def count_crossings(segments, run) -> pd.DataFrame:
    """Nombre de traversées retenues, et de traversées à feux, par segment (même index que segments)."""
    crossings = filter_crossings(load_crossings(str(ac.require(crossings_path(run))), OPERATION_CRS))
    crossings = crossings[crossings.geometry.notna() & ~crossings.geometry.is_empty]
    out = pd.DataFrame(index=segments.index)
    for col, layer in ((COUNT_COL, crossings), (SIGNAL_COUNT_COL, crossings[crossings["is_signal"]])):
        counts = extract_buffer_feature(
            segments_gdf=segments, feature_gdf=layer, feature_name=col, geom_kind="point",
            how="count_rectangle", buffer_radius=HALF_WIDTH_M, rectangle_extend=EXTEND_M,
            crs_meter_epsg=OPERATION_CRS)
        out[col] = segments["segment_id"].map(counts.set_index("segment_id")[col])
    return out


def derive(features: pd.DataFrame, ctx: dict) -> pd.DataFrame:
    """
    Comptages des traversées et score, par segment.

    ctx attendu :
      - run           : config.Run (step-0/crossing_nodes.parquet)
      - segment_speed : pd.Series vitesse (km/h) indexée par segment_id
      - out_name      : nom de la colonne de score (ex. 'traversees_10')
    """
    counts = count_crossings(features, ctx["run"])
    speed = features["segment_id"].map(ctx["segment_speed"])
    tab = crossing_score_table(speed, counts[COUNT_COL], counts[SIGNAL_COUNT_COL])

    out_name = ctx["out_name"]
    return counts.join(pd.DataFrame({
        out_name: tab["score"],                       # valeur de l'attribut (NaN si vitesse inconnue)
        f"{out_name}_offre": tab["offre"],
        f"{out_name}_besoin": tab["besoin"],
        f"{out_name}_vitesse_classe": tab["vitesse_classe"],
    }, index=features.index))
