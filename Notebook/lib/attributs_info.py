# attributs_info.py
"""Lecture de l'Excel attributs_info d'un réseau et sélection des lignes à traiter.

Une seule logique pour tous les notebooks (avant : 5 variantes dans 1_1, 2_1 walk,
2_1 bike, 2_2 et 3_1). Une valeur compte comme vraie si elle vaut True ou « true »
(casse et espaces ignorés) ; tout le reste (False, « Unavailable », vide...) est faux.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from config import ATTRIBUTS_INFO_SHEET

# Paramètres
# Valeurs de source_path_<T> qui signifient « attribut non disponible pour ce territoire »
UNAVAILABLE_VALUES = {"nan", "none", "", "unavailable"}
# Anciennes lignes de comptage, ignorées si elles sont encore dans l'Excel : traversees les calcule elle-même
IGNORED_ATTRIBUTES = {"n_traversees", "n_traversees_feux"}


def is_true(col: pd.Series) -> pd.Series:
    """Masque booléen : True / « true » (casse et espaces ignorés) ; 1 aussi (colonne lue en nombres)."""
    return col.astype(str).str.strip().str.lower().isin({"true", "1", "1.0"})


def load(run) -> pd.DataFrame:
    """Excel complet du réseau, avec trois colonnes booléennes ajoutées :

    - in_index      : include_in_index_<T> vrai
    - compute_step2 : compute_step2_<T> vrai (comptages intermédiaires hors indice) ;
                      False si la colonne n'existe pas
    - available     : source_path_<T> renseigné (pas vide ni « unavailable »)
    Les lignes sans nom d'attribut et celles de IGNORED_ATTRIBUTES sont retirées.
    """
    df = pd.read_excel(run.attributs_info_path, sheet_name=ATTRIBUTS_INFO_SHEET)
    df = df[df["attribute"].notna() & ~df["attribute"].isin(IGNORED_ATTRIBUTES)].copy()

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
    """Nom de colonne step2 d'un attribut : <attribute>_<buffer_size_T> (ex. traversees_10)."""
    row = get_row(df, attribute)
    return f"{attribute}_{int(float(row[run.col('buffer_size')]))}"


# --- Fichiers sources d'un attribut ---------------------------------------------
# source_path_<T> peut désigner une sortie de ce dépôt : « step-0 », « step-1 »... (dossier
# Data/output/{network}/{T}/step-N du réseau courant), éventuellement suivi d'un
# sous-dossier (« step-1/attributs »). Toute autre valeur est relative à INPUT_ROOT.
# file_name_<T> (et source_path_<T>) peuvent lister plusieurs valeurs séparées par LIST_SEP.
LIST_SEP = ";"
_STEP_RE = re.compile(r"^step-(\d+)(?:[/\\](.*))?$")


def split_list(value) -> list[str]:
    """« a.tif ; b.tif » -> ["a.tif", "b.tif"] ; vide / NaN -> []."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return []
    parts = [p.strip() for p in str(value).split(LIST_SEP)]
    return [p for p in parts if p and p.lower() not in UNAVAILABLE_VALUES]


def resolve_folder(run, folder: str) -> Path:
    """Dossier d'une cellule source_path : sortie du dépôt (step-N) ou entrée (INPUT_ROOT)."""
    m = _STEP_RE.match(folder.strip())
    if m:
        base = run.step_dir(int(m.group(1)), create=False)
        return base / m.group(2) if m.group(2) else base
    return run.input_path(folder)


def source_files(run, row) -> list[Path]:
    """Fichiers sources d'une ligne de l'Excel, dans l'ordre de file_name_<T>.

    - un seul dossier : il vaut pour tous les fichiers ;
    - autant de dossiers que de fichiers : associés un à un ;
    - pas de fichier : le dossier lui-même.
    """
    folders = split_list(row.get(run.col("source_path")))
    files = split_list(row.get(run.col("file_name")))
    if not folders:
        return []
    if not files:
        return [resolve_folder(run, f) for f in folders]
    if len(folders) == 1:
        folders = folders * len(files)
    if len(folders) != len(files):
        raise ValueError(
            f"{row.get('attribute')} : {len(folders)} dossiers pour {len(files)} fichiers dans "
            f"{run.col('source_path')} / {run.col('file_name')} (un seul dossier, ou un par fichier)"
        )
    return [resolve_folder(run, d) / f for d, f in zip(folders, files)]
