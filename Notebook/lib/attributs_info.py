# attributs_info.py
"""Lecture de l'Excel attributs_info d'un réseau et sélection des lignes à traiter.

Une seule logique pour tous les notebooks (avant : 5 variantes dans 1_1, 2_1 walk,
2_1 bike, 2_2 et 3_1). Une valeur compte comme vraie si elle vaut True ou « true »
(casse et espaces ignorés) ; tout le reste (False, « Unavailable », vide...) est faux.
"""
from __future__ import annotations

import pandas as pd

from config import ATTRIBUTS_INFO_SHEET

# Paramètres
# Valeurs de source_path_<T> qui signifient « attribut non disponible pour ce territoire »
UNAVAILABLE_VALUES = {"nan", "none", "", "unavailable"}


def is_true(col: pd.Series) -> pd.Series:
    """Masque booléen : True / « true » (casse et espaces ignorés)."""
    return col.astype(str).str.strip().str.lower().eq("true")


def load(run) -> pd.DataFrame:
    """Excel complet du réseau, avec trois colonnes booléennes ajoutées :

    - in_index      : include_in_index_<T> vrai
    - compute_step2 : compute_step2_<T> vrai (comptages intermédiaires hors indice) ;
                      False si la colonne n'existe pas
    - available     : source_path_<T> renseigné (pas vide ni « unavailable »)
    Les lignes sans nom d'attribut sont retirées.
    """
    df = pd.read_excel(run.attributs_info_path, sheet_name=ATTRIBUTS_INFO_SHEET)
    df = df[df["attribute"].notna()].copy()

    include, compute, source = run.col("include_in_index"), run.col("compute_step2"), run.col("source_path")
    df["in_index"] = is_true(df[include]) if include in df.columns else False
    df["compute_step2"] = is_true(df[compute]) if compute in df.columns else False
    if source in df.columns:
        df["available"] = ~df[source].astype(str).str.strip().str.lower().isin(UNAVAILABLE_VALUES)
    else:
        df["available"] = False
    return df


def rows_for_index(df: pd.DataFrame) -> pd.DataFrame:
    """Lignes qui entrent dans l'indice (étape 3)."""
    return df[df["in_index"]].copy()


def rows_for_step2(df: pd.DataFrame) -> pd.DataFrame:
    """Lignes calculées à l'étape 2 : dans l'indice, ou comptages intermédiaires."""
    return df[df["in_index"] | df["compute_step2"]].copy()


def get_row(df: pd.DataFrame, attribute: str) -> pd.Series:
    """Ligne de l'Excel d'un attribut (KeyError si absent)."""
    r = df.loc[df["attribute"] == attribute]
    if r.empty:
        raise KeyError(f"'{attribute}' absent de l'Excel attributs_info")
    return r.iloc[0]


def colname(df: pd.DataFrame, attribute: str, run) -> str:
    """Nom de colonne step2 d'un attribut : <attribute>_<buffer_size_T> (ex. n_traversees_10)."""
    row = get_row(df, attribute)
    return f"{attribute}_{int(float(row[run.col('buffer_size')]))}"
