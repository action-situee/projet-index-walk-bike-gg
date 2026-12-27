# index_compute.py
"""Étape 3_1 : indice par segment, à partir de step-2/step2_features.

Chaîne commune aux deux réseaux (dans cet ordre) :
1. attributs de l'indice (include_in_index de l'Excel), colonnes `<attribut>_<buffer>` renommées `<attribut>` ;
2. part d'attributs manquants par segment, puis remplissage des NaN (missing_value_strategy) ;
3. vélo : retrait des doublons parallèles (route longée par un aménagement dédié) ;
4. marche : régime urbain / non urbain (milieu du segment dans la tache urbaine dilatée) ;
5. histogrammes des attributs (planche + un PNG par attribut) et statistiques ;
6. clip (clip_<T> de l'Excel), min-max par attribut, inversion des attributs défavorables ;
7. indice : moyenne pondérée des attributs présents (NaN ignorés), puis min-max global ;
   marche : poids du régime du segment, divisés par leur somme, min-max commun aux deux régimes ;
8. marche GG : masque RD hors agglo (indices à NaN) ;
9. sous-indices par classe ;
10. vélo : score hiérarchisé socle + bonus ;
11. exports dans step-3, et step3_parametres.json (paramètres du run, relus en step 4).

Point d'entrée : `compute_index(run, **params)` ; les paramètres de run sont dans la
première cellule des notebooks 3_1. Les paramètres de méthode sont ci-dessous.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import shapely
from shapely.geometry import LineString, box
from shapely.ops import unary_union
from shapely.strtree import STRtree
from sklearn.preprocessing import MinMaxScaler

from config import EXPORT_CRS, OPERATION_CRS
from lib import attributs_info
from lib.geo_utils import angle_diff, get_line_parts, segment_angles
from lib.interest_segments import export_interest_segments

# =============================================================================
# Paramètres de méthode
# =============================================================================
GEOMETRY_COLS = ("segment_id", "geometry", "length", "u", "v")
# sans_objet : simple repère dans l'Excel, pour les attributs qui n'ont jamais de NaN (comptages,
# présences...) ; aucun remplissage, donc même effet que keep_nan s'il y avait un NaN.
MISSING_STRATEGIES = ("zero_if_missing", "median_if_missing", "mean_if_missing", "keep_nan", "sans_objet")
DEFAULT_MISSING_STRATEGY = "zero_if_missing"
ROUND = 4                       # décimales des attributs normalisés et des indices

# Histogrammes des attributs (valeurs non nulles, avant clip)
HIST_COLS = 4                   # colonnes de la planche
HIST_BINS = 50
HIST_DPI = 200
HIST_DIR = "individual_histogram_attribut"

# Doublons parallèles (vélo)
DEDUP_ATTRIBUTE = "infra_cyclable"   # hiérarchie = score infra_cyclable du segment
DEDUP_HALF_WIDTH_M = 10.0            # demi-largeur du rectangle (extrémités plates) autour du segment mieux classé
DEDUP_MAX_ANGLE_DEG = 30.0           # angle maximal entre les deux segments ; au-delà (croisement) on ne retire rien
DEDUP_MIN_SHARE = 0.8                # part minimale du segment couverte par des segments mieux classés
DEDUP_DEDICATED_MIN_SCORE = 0.5      # aménagement dédié : score >= 0.5 (piste, bande, voie mixte, footway désigné...)
# Seuls les segments dessinés à part retirent (highway de step1_all_segments) ; None = pas de condition
DEDUP_ELIMINATOR_HIGHWAYS = {"cycleway", "path", "footway", "pedestrian", "track", "bridleway"}

# Masque RD hors agglo (marche, routes listées dans territories.py, clé rd_hors_agglo)
RD_ANGLE_THRESHOLD = 15         # écart d'angle max (°) entre un morceau de segment et la route
RD_BUFFER_DIST = 2              # m autour de chaque tronçon de route
RD_MIN_OVERLAP_RATIO = 0.8      # part de la longueur du segment colinéaire à une RD hors agglo
RD_AGGLO_SUBTRACT_BUFFER = RD_BUFFER_DIST   # les parties de route en agglo (dilatées de x m) sont retirées

# Score hiérarchisé (vélo)
SOCLE_GEOMEAN_EPS = 0.1         # geomean : plancher appliqué aux attributs avant le log
SOCLE_AGGS = ("mean", "median", "geomean")


@dataclass
class IndexResult:
    """Résultat de compute_index : couche finale (CRS de step2), tableaux et figures."""
    index: gpd.GeoDataFrame
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    figures: dict[str, plt.Figure] = field(default_factory=dict)


# =============================================================================
# Excel et chargement
# =============================================================================
def load_index_info(run) -> pd.DataFrame:
    """Lignes de l'Excel qui entrent dans l'indice, missing_value_strategy contrôlée."""
    info = attributs_info.rows_for_index(attributs_info.load(run))
    if "missing_value_strategy" not in info.columns:
        info["missing_value_strategy"] = DEFAULT_MISSING_STRATEGY
    info["missing_value_strategy"] = (info["missing_value_strategy"].fillna(DEFAULT_MISSING_STRATEGY)
                                      .astype(str).str.strip().str.lower())
    bad = sorted(set(info["missing_value_strategy"]) - set(MISSING_STRATEGIES))
    if bad:
        raise ValueError(f"missing_value_strategy inconnue(s) : {bad} (valeurs possibles : {list(MISSING_STRATEGIES)})")
    if info.empty:
        raise ValueError(f"Aucun attribut avec {run.col('include_in_index')} = True dans {run.attributs_info_path.name}")
    return info.reset_index(drop=True)


def read_weights(info: pd.DataFrame, column: str) -> dict[str, float]:
    """Poids d'une colonne de l'Excel : renseignés et compris entre 0 et 1 pour chaque attribut."""
    if column not in info.columns:
        raise KeyError(f"Colonne de poids '{column}' absente de l'Excel")
    weights = {}
    for attr, w in zip(info["attribute"], pd.to_numeric(info[column], errors="coerce")):
        if pd.isnull(w):
            raise ValueError(f"Poids manquant pour '{attr}' dans '{column}' (valeur entre 0 et 1 attendue)")
        if not 0 <= w <= 1:
            raise ValueError(f"Poids de '{attr}' = {w} dans '{column}' : il doit être entre 0 et 1")
        weights[attr] = float(w)
    if sum(weights.values()) == 0:
        raise ValueError(f"Tous les poids de '{column}' sont nuls")
    return weights


def load_features(run, info: pd.DataFrame) -> gpd.GeoDataFrame:
    """step2_features : colonnes de géométrie + attributs de l'indice renommés `<attribut>`."""
    raw = gpd.read_parquet(run.step_dir(2, create=False) / "step2_features.parquet")
    mapping = {}
    for _, row in info.iterrows():
        old = f"{row['attribute']}_{int(float(row[run.col('buffer_size')]))}"
        if old in raw.columns:
            mapping[old] = row["attribute"]
        else:
            print(f"Colonne '{old}' absente de step2_features")
    gdf = raw.rename(columns=mapping)
    attrs = info["attribute"].tolist()
    missing = [a for a in attrs if a not in gdf.columns]
    if missing:
        raise KeyError(f"Attributs de l'indice absents de step2_features : {missing} (relancer 1_1 puis 2_2)")
    return gdf[[c for c in GEOMETRY_COLS if c in gdf.columns] + attrs].copy()


def fill_missing(gdf: gpd.GeoDataFrame, info: pd.DataFrame) -> pd.DataFrame:
    """Remplit les NaN selon missing_value_strategy (en place). Renvoie le rapport par attribut."""
    rows = []
    for attr, strategy in zip(info["attribute"], info["missing_value_strategy"]):
        n_before = int(gdf[attr].isna().sum())
        fill = np.nan
        if n_before:
            if strategy == "zero_if_missing":
                fill = 0
            elif strategy == "median_if_missing":
                fill = gdf[attr].median(skipna=True)
            elif strategy == "mean_if_missing":
                fill = gdf[attr].mean(skipna=True)
            if pd.notna(fill):
                gdf[attr] = gdf[attr].fillna(fill)
        n_after = int(gdf[attr].isna().sum())
        rows.append({"attribute": attr, "missing_value_strategy": strategy, "n_nan_before": n_before,
                     "n_nan_after": n_after, "n_nan_replaced": n_before - n_after,
                     "pct_rows_before": round(n_before / len(gdf) * 100, 4), "fill_value": fill})
    return pd.DataFrame(rows)


# =============================================================================
# Doublons parallèles (vélo)
# =============================================================================
def find_parallel_duplicates(gdf, score_col, half_width, max_angle_deg, min_share, dedicated_min, crs_metric,
                             can_eliminate=None) -> pd.DataFrame:
    """Pour chaque segment non dédié (score < dedicated_min) : part de sa longueur couverte par les
    rectangles des segments parallèles portant un aménagement dédié (score >= dedicated_min).
    Doublon si cette part >= min_share. can_eliminate : booléens alignés sur gdf (segments
    autorisés à retirer), None = tous. Renvoie part_couverte, score_max_voisin, doublon."""
    geoms = np.asarray(gdf.geometry.to_crs(crs_metric).values)
    score = gdf[score_col].to_numpy(dtype=float)
    n = len(geoms)

    c0, c1 = shapely.get_point(geoms, 0), shapely.get_point(geoms, -1)
    d = np.c_[shapely.get_x(c1) - shapely.get_x(c0), shapely.get_y(c1) - shapely.get_y(c0)]
    norm = np.linalg.norm(d, axis=1, keepdims=True)
    d = np.nan_to_num(d / np.where(norm == 0, np.nan, norm))   # direction inconnue : jamais parallèle

    rect = shapely.buffer(geoms, half_width, cap_style="flat", join_style="mitre")
    i_low, i_high = shapely.STRtree(rect).query(geoms, predicate="intersects")
    parallel = np.abs((d[i_low] * d[i_high]).sum(axis=1)) >= np.cos(np.radians(max_angle_deg))
    better = (score[i_high] >= dedicated_min) & (score[i_low] < dedicated_min)
    if can_eliminate is not None:
        better &= np.asarray(can_eliminate, dtype=bool)[i_high]
    i_low, i_high = i_low[parallel & better], i_high[parallel & better]

    share = np.zeros(n)
    best = np.full(n, np.nan)
    lengths = shapely.length(geoms)
    order = np.argsort(i_low, kind="stable")
    i_low, i_high = i_low[order], i_high[order]
    starts = np.flatnonzero(np.r_[True, i_low[1:] != i_low[:-1]]) if len(i_low) else np.array([], dtype=int)
    for a, b in zip(starts, np.r_[starts[1:], len(i_low)]):
        i = i_low[a]
        if lengths[i] <= 0:
            continue
        cover = shapely.union_all(rect[i_high[a:b]])
        share[i] = shapely.length(shapely.intersection(geoms[i], cover)) / lengths[i]
        best[i] = score[i_high[a:b]].max()
    return pd.DataFrame({"part_couverte": share.round(3), "score_max_voisin": best,
                         "doublon": share >= min_share}, index=gdf.index)


def drop_parallel_duplicates(run, gdf: gpd.GeoDataFrame):
    """Retire les doublons parallèles. Renvoie (segments gardés, segments retirés, tableau km)."""
    assert gdf.index.is_unique, "L'index des segments doit être unique"
    can_eliminate = None
    if DEDUP_ELIMINATOR_HIGHWAYS is not None:
        hw = pd.read_parquet(run.step_dir(1, create=False) / "step1_all_segments.parquet",
                             columns=["segment_id", "highway"])
        hw = gdf["segment_id"].map(hw.drop_duplicates("segment_id").set_index("segment_id")["highway"])
        if hw.notna().mean() <= 0.99:
            raise ValueError("segment_id de step1 et step2 incohérents : relancer 1_0, 1_1 puis 2_2")
        can_eliminate = hw.isin(DEDUP_ELIMINATOR_HIGHWAYS).to_numpy()
    dedup = find_parallel_duplicates(gdf, DEDUP_ATTRIBUTE, DEDUP_HALF_WIDTH_M, DEDUP_MAX_ANGLE_DEG,
                                     DEDUP_MIN_SHARE, DEDUP_DEDICATED_MIN_SCORE, OPERATION_CRS, can_eliminate)
    dup = dedup["doublon"]
    l_tot, l_dup = gdf["length"].sum() / 1000, gdf.loc[dup, "length"].sum() / 1000
    print(f"Doublons parallèles retirés : {dup.sum():,} segments, {l_dup:,.1f} km sur {l_tot:,.0f} km "
          f"({l_dup / l_tot:.1%}) · rectangle {DEDUP_HALF_WIDTH_M} m, angle <= {DEDUP_MAX_ANGLE_DEG}°, "
          f"part couverte >= {DEDUP_MIN_SHARE:.0%}, aménagement dédié >= {DEDUP_DEDICATED_MIN_SCORE}")
    tab = gdf.loc[dup].assign(score_retire=gdf.loc[dup, DEDUP_ATTRIBUTE].round(1),
                              score_voisin=dedup.loc[dup, "score_max_voisin"].round(1))
    km = (tab.pivot_table(index="score_retire", columns="score_voisin", values="length",
                          aggfunc="sum", fill_value=0) / 1000).round(1) if dup.any() else pd.DataFrame()
    removed = gdf.loc[dup].join(dedup.loc[dup, ["part_couverte", "score_max_voisin"]])
    return gdf.loc[~dup].copy(), removed, km


# =============================================================================
# Régime urbain / non urbain (marche)
# =============================================================================
def load_tache_urbaine(run, buffer_m: float) -> gpd.GeoDataFrame:
    """Tache urbaine du territoire (territories.py, urban_footprint), dilatée (> 0) ou érodée (< 0) de buffer_m."""
    rel = run.territory_config.get("urban_footprint")
    if not rel:
        raise KeyError(f"Pas de tache urbaine pour {run.territory} dans territories.py (clé 'urban_footprint')")
    tache = gpd.read_file(run.input_path(rel))
    tache["geometry"] = tache.geometry.force_2d().make_valid()
    tache = tache.to_crs(OPERATION_CRS)[["geometry"]]
    if buffer_m:
        tache["geometry"] = tache.buffer(buffer_m)
        tache = tache[~tache.geometry.is_empty]
    return tache


def classify_urban(gdf: gpd.GeoDataFrame, tache: gpd.GeoDataFrame) -> pd.Series:
    """1 si le milieu du segment est dans la tache urbaine (limite comprise), 0 sinon."""
    assert gdf.index.is_unique, "L'index des segments doit être unique"
    mid = gpd.GeoDataFrame(geometry=gdf.geometry.to_crs(OPERATION_CRS).interpolate(0.5, normalized=True),
                           index=gdf.index, crs=OPERATION_CRS)
    inside = gpd.sjoin(mid, tache, how="inner", predicate="intersects").index.unique()
    urb = pd.Series(0, index=gdf.index, dtype="int8")
    urb.loc[inside] = 1
    return urb


# =============================================================================
# Histogrammes et statistiques des attributs (avant clip)
# =============================================================================
def attribute_statistics(gdf, attrs, clip: pd.Series) -> pd.DataFrame:
    rows = []
    for attr in attrs:
        data = gdf[attr].dropna()
        nz = data[data > 0]
        q1, q3 = data.quantile([0.25, 0.75])
        iqr = q3 - q1
        outliers = int((data > q3 + 3 * iqr).sum())
        rows.append({
            "Attribute": attr, "Count": len(data), "Zeros": int((data == 0).sum()),
            "Zero %": (data == 0).mean() * 100 if len(data) else np.nan,
            "Min": data.min(), "Q25": q1, "Median": data.median(), "Q75": q3, "Q95": data.quantile(0.95),
            "Max": data.max(), "Mean": data.mean(), "Std": data.std(),
            "Mean (non-0)": nz.mean() if len(nz) else np.nan, "Median (non-0)": nz.median() if len(nz) else np.nan,
            "Outliers (>Q3+3*IQR)": outliers, "Suggested Clip": q3 + 2 * iqr if outliers else None,
            "Large Values": data.max() > 10, "Clip applied": clip.get(attr, np.nan),
        })
    return pd.DataFrame(rows)


def _plot_attribute_hist(ax, data: pd.Series, attr: str, color, clip_val) -> None:
    data = data.dropna()
    nz = data[data > 0]
    zeros = int((data == 0).sum())
    if len(nz):
        sns.histplot(nz, bins=HIST_BINS, kde=True, color=color, edgecolor="white", linewidth=1.2, ax=ax, stat="count")
        ax.axvline(nz.mean(), color="#e74c3c", ls="--", lw=2, alpha=.8, label=f"Mean: {nz.mean():.2f}")
        ax.axvline(nz.median(), color="#27ae60", ls="--", lw=2, alpha=.8, label=f"Median: {nz.median():.2f}")
        if data.max() > 10:
            q75, q95 = data.quantile(0.75), data.quantile(0.95)
            ax.axvline(q75, color="#9b59b6", ls="-.", lw=2, alpha=.7, label=f"Q75: {q75:.1f}")
            ax.axvline(q95, color="#e67e22", ls=":", lw=2.5, alpha=.8, label=f"Q95: {q95:.1f}")
        if pd.notna(clip_val):
            if clip_val < nz.max():
                ax.axvline(clip_val, color="red", ls=":", lw=2.5, alpha=.9, label=f"Clip applied: {clip_val:g}")
            else:
                ax.plot([], [], color="red", ls=":", lw=2.5, label=f"Clip applied: {clip_val:g} (≥ max)")
        ax.text(0.02, 0.97, f"n (non-0): {len(nz):,}", transform=ax.transAxes, ha="left", va="top", fontsize=8,
                bbox=dict(boxstyle="round", facecolor="wheat", alpha=0.4))
        ax.legend(fontsize=7, frameon=True, shadow=True, fancybox=True, loc="upper right")
    else:
        ax.text(0.5, 0.5, "All zeros", transform=ax.transAxes, ha="center", va="center", fontsize=12, color="gray")
    title = attr + (f"\n({zeros:,} zeros = {zeros / len(data) * 100:.1f}%)" if zeros else "")
    ax.set_title(title, fontsize=11, fontweight="bold", pad=10)
    ax.set_xlabel("Value (non-zero)", fontsize=9)
    ax.set_ylabel("Count", fontsize=9)
    ax.grid(alpha=0.3, linestyle=":", linewidth=0.5)


def plot_histograms(gdf, attrs, clip: pd.Series, out_dir) -> plt.Figure:
    """Planche de tous les attributs (attributes_distributions_nonzero.png) et un PNG par attribut."""
    sns.set_theme(style="whitegrid", palette="deep")
    n_rows = int(np.ceil(len(attrs) / HIST_COLS))
    fig, axes = plt.subplots(n_rows, HIST_COLS, figsize=(20, 5 * n_rows))
    axes = np.atleast_1d(axes).flatten()
    colors = sns.color_palette("Set2", len(attrs))
    for i, attr in enumerate(attrs):
        _plot_attribute_hist(axes[i], gdf[attr], attr, colors[i % len(colors)], clip.get(attr, np.nan))
    for ax in axes[len(attrs):]:
        fig.delaxes(ax)
    fig.tight_layout()
    fig.savefig(out_dir / "attributes_distributions_nonzero.png", dpi=HIST_DPI, bbox_inches="tight")

    hist_dir = out_dir / HIST_DIR
    hist_dir.mkdir(exist_ok=True)
    for i, attr in enumerate(attrs):
        fig_i, ax_i = plt.subplots(figsize=(7, 5))
        _plot_attribute_hist(ax_i, gdf[attr], attr, colors[i % len(colors)], clip.get(attr, np.nan))
        fig_i.tight_layout()
        fig_i.savefig(hist_dir / f"{attr}.png", dpi=HIST_DPI, bbox_inches="tight")
        plt.close(fig_i)
    print(f"Histogrammes : planche + {len(attrs)} PNG individuels -> {hist_dir}")
    return fig


# =============================================================================
# Normalisation et indices
# =============================================================================
def clip_values(info: pd.DataFrame, run) -> pd.Series:
    col = run.col("clip")
    if col not in info.columns:
        return pd.Series(dtype=float)
    return pd.Series(pd.to_numeric(info[col], errors="coerce").values, index=info["attribute"])


def normalize_attributes(gdf, info, clip: pd.Series) -> None:
    """En place : clip (clip_<T>), min-max sur [0, 1], 1 - x pour les attributs défavorables."""
    for attr, impact in zip(info["attribute"], info["impact_attribut"]):
        c = clip.get(attr, np.nan)
        if pd.notna(c):
            gdf[attr] = gdf[attr].clip(upper=c)
        gdf[attr] = MinMaxScaler().fit_transform(gdf[[attr]]).round(ROUND)
        if impact == "defavorable":
            gdf[attr] = 1 - gdf[attr]


def minmax(s: pd.Series) -> pd.Series:
    """Min-max sur [0, 1] (NaN gardés), arrondi."""
    return pd.Series(MinMaxScaler().fit_transform(s.to_frame()).flatten(), index=s.index).round(ROUND)


def weighted_sum(df: pd.DataFrame, weights: dict, nan_policy: str = "ignore") -> pd.Series:
    """Somme pondérée des attributs par segment.
    "ignore"    : moyenne pondérée sur les attributs présents, ramenée à la somme des poids
                  (identique à la somme pondérée sans NaN ; un attribut NaN ne compte pas) ;
    "propagate" : un seul attribut NaN rend le segment NaN."""
    if nan_policy == "propagate":
        return sum(df[c] * w for c, w in weights.items())
    if nan_policy != "ignore":
        raise ValueError(f"nan_policy inconnue : {nan_policy!r} ('ignore' ou 'propagate')")
    w = pd.Series(weights, dtype=float)
    w = w[w != 0]
    if w.empty:
        return pd.Series(0.0, index=df.index)
    X = df[list(w.index)].astype(float)
    num = X.mul(w, axis=1).sum(axis=1, min_count=1)
    den = X.notna().mul(w.abs(), axis=1).sum(axis=1)
    return num / den.replace(0, np.nan) * w.abs().sum()


def weighted_mean(df, weights, nan_policy="ignore") -> pd.Series:
    """weighted_sum divisé par la somme des poids ; NaN si tous les poids sont nuls."""
    total = sum(weights.values())
    if total == 0:
        return pd.Series(np.nan, index=df.index)
    return weighted_sum(df, weights, nan_policy) / total


def regime_mean(df, w_urban, w_non_urban, urbain: pd.Series, nan_policy="ignore") -> pd.Series:
    """Moyenne pondérée avec les poids du régime de chaque segment."""
    return weighted_mean(df, w_urban, nan_policy).where(urbain == 1, weighted_mean(df, w_non_urban, nan_policy))


def effective_weights(X: pd.DataFrame, w: pd.Series, index: pd.Series) -> pd.DataFrame:
    """Poids nominal vs poids effectif (poids x écart-type) de chaque attribut."""
    with np.errstate(divide="ignore", invalid="ignore"):   # attribut constant : corrélation NaN
        corr = X.corrwith(index)
    eff = pd.DataFrame({
        "poids nominal (%)": w / w.sum() * 100,
        "sigma": X.std(),
        "% valeurs à 0 ou 1": ((X == 0) | (X == 1)).mean() * 100,
        "poids effectif (%)": (w * X.std()) / (w * X.std()).sum() * 100,
        "corr. avec l'indice": corr,
    })
    eff["effectif / nominal"] = eff["poids effectif (%)"] / eff["poids nominal (%)"]
    return eff.sort_values("effectif / nominal").round(3)


# =============================================================================
# Masque RD hors agglo (marche)
# =============================================================================
def load_rd_hors_agglo_lines(run, specs, extent_geom=None):
    lines, report = [], []
    for spec in specs:
        routes = gpd.read_file(run.input_path(spec["routes"])).to_crs(OPERATION_CRS)
        agglo = gpd.read_file(run.input_path(spec["agglo"])).to_crs(OPERATION_CRS)
        routes = routes[routes.geometry.notna() & ~routes.geometry.is_empty]
        agglo = agglo[agglo.geometry.notna() & ~agglo.geometry.is_empty]
        if extent_geom is not None:
            routes, agglo = routes[routes.intersects(extent_geom)], agglo[agglo.intersects(extent_geom)]
        exclusion = unary_union(list(agglo.geometry)).buffer(RD_AGGLO_SUBTRACT_BUFFER) if len(agglo) else None
        n_before = n_after = 0
        for geom in routes.geometry:
            for line in get_line_parts(geom):
                if line.length == 0:
                    continue
                n_before += 1
                for part in get_line_parts(line.difference(exclusion) if exclusion is not None else line):
                    if part.length > 0:
                        lines.append(part)
                        n_after += 1
        report.append({"source": spec["name"], "all_features_in_extent": len(routes),
                       "agglo_features_in_extent": len(agglo), "line_parts_before_subtract": n_before,
                       "line_parts_hors_agglo": n_after})
    return lines, pd.DataFrame(report)


def rd_hors_agglo_mask(run, gdf: gpd.GeoDataFrame, specs):
    """Part de chaque segment colinéaire à une RD hors agglo ; renvoie (ratios des segments masqués, rapport)."""
    work = gdf.to_crs(OPERATION_CRS)
    original_index = work.index.to_numpy()
    work = work.reset_index(drop=True)
    route_lines, report = load_rd_hors_agglo_lines(run, specs, box(*work.total_bounds).buffer(1000))
    geoms = list(work.geometry)
    tree = STRtree(geoms)
    seg_angles = [segment_angles(g) for g in geoms]
    total = np.array([g.length if g is not None else 0 for g in geoms], dtype=float)
    colinear = np.zeros(len(work))
    counted = [set() for _ in range(len(work))]
    for line in route_lines:
        coords = list(line.coords)
        for i in range(len(coords) - 1):
            dx, dy = coords[i + 1][0] - coords[i][0], coords[i + 1][1] - coords[i][1]
            if math.hypot(dx, dy) == 0:
                continue
            route_angle = math.degrees(math.atan2(dy, dx)) % 180
            buf = LineString([coords[i], coords[i + 1]]).buffer(RD_BUFFER_DIST)
            for cand in tree.query(buf):
                cand = int(cand)
                if geoms[cand] is None or not buf.intersects(geoms[cand]):
                    continue
                for k, (angle, length) in enumerate(seg_angles[cand]):
                    if k not in counted[cand] and angle_diff(angle, route_angle) < RD_ANGLE_THRESHOLD:
                        colinear[cand] += length
                        counted[cand].add(k)
    ratio = np.divide(colinear, total, out=np.zeros_like(colinear), where=total > 0)
    pos = np.flatnonzero(ratio >= RD_MIN_OVERLAP_RATIO)
    return pd.Series(ratio[pos], index=original_index[pos]), report


# =============================================================================
# Score hiérarchisé (vélo)
# =============================================================================
def _positive_weights(weights) -> pd.Series:
    w = pd.Series(weights, dtype=float)
    return w[w > 0]


def weighted_nanmean(df, weights) -> pd.Series:
    """Moyenne pondérée ligne par ligne, NaN ignorés (poids renormalisés). Ligne vide : NaN."""
    w = _positive_weights(weights)
    if w.empty:
        return pd.Series(np.nan, index=df.index)
    X = df[w.index].astype(float)
    num = X.mul(w, axis=1).sum(axis=1, min_count=1)
    den = X.notna().mul(w, axis=1).sum(axis=1)
    return num / den.replace(0, np.nan)


def weighted_nanmedian(df, weights) -> pd.Series:
    """Médiane pondérée ligne par ligne, NaN ignorés ; moyenne des deux valeurs si la moitié du poids
    tombe exactement entre elles. Ligne vide : NaN."""
    w = _positive_weights(weights)
    if w.empty:
        return pd.Series(np.nan, index=df.index)
    X = df[w.index].astype(float).to_numpy()
    W = np.broadcast_to(w.to_numpy(), X.shape).copy()
    W[np.isnan(X)] = 0.0
    order = np.argsort(np.where(np.isnan(X), np.inf, X), axis=1)
    Xs = np.take_along_axis(X, order, axis=1)
    cw = np.cumsum(np.take_along_axis(W, order, axis=1), axis=1)
    half = cw[:, -1:] / 2
    k = np.argmax(cw >= half - 1e-12, axis=1)
    rows = np.arange(len(X))
    val = Xs[rows, k]
    exact = np.isclose(cw[rows, k], half[:, 0]) & (k + 1 < X.shape[1])
    nxt = Xs[rows, np.minimum(k + 1, X.shape[1] - 1)]
    val = np.where(exact & ~np.isnan(nxt), (val + nxt) / 2, val)
    val[cw[:, -1] == 0] = np.nan
    return pd.Series(val, index=df.index)


def weighted_nangeomean(df, weights, eps=SOCLE_GEOMEAN_EPS) -> pd.Series:
    """Moyenne géométrique pondérée : exp(somme w·log(max(x, eps)) / somme w), NaN ignorés."""
    w = _positive_weights(weights)
    if w.empty:
        return pd.Series(np.nan, index=df.index)
    X = df[w.index].astype(float)
    num = np.log(X.clip(lower=eps)).mul(w, axis=1).sum(axis=1, min_count=1)
    den = X.notna().mul(w, axis=1).sum(axis=1)
    return np.exp(num / den.replace(0, np.nan))


SOCLE_AGG_FUNCS = {"mean": weighted_nanmean, "median": weighted_nanmedian, "geomean": weighted_nangeomean}


def hierarchised_score(gdf, info, run, *, threshold, delta, agg, bonus_minmax) -> pd.DataFrame:
    """classe_socle F (attributs socle), classe_bonus B (autres attributs), seuil_atteint et
    <index>_hierarchised = F + gate · (1 - F) · B, gate passant de 0 à 1 entre T - delta et T + delta."""
    cols = run.weight_columns
    socle_col = cols["socle"]
    if socle_col not in info.columns:
        raise KeyError(f"Colonne '{socle_col}' absente de l'Excel (True / False par attribut)")
    if agg not in SOCLE_AGG_FUNCS:
        raise ValueError(f"SOCLE_AGG inconnu : {agg!r} (choix : {list(SOCLE_AGGS)})")
    ai = info.set_index("attribute")
    is_socle = attributs_info.is_true(ai[socle_col])
    w = pd.to_numeric(ai[cols["index"]], errors="coerce").fillna(0.0)
    socle = [a for a in ai.index[is_socle] if a in gdf.columns]
    bonus = [a for a in ai.index[~is_socle] if a in gdf.columns]
    if not (w[socle] > 0).any():
        raise ValueError(f"Aucun attribut socle de poids > 0 (colonne '{socle_col}')")

    def share(attrs):
        ws = w[attrs][w[attrs] > 0]
        return ", ".join(f"{a} {v / ws.sum():.0%}" for a, v in ws.items())
    print(f"Socle ({len(socle)} attributs) : {share(socle)}")
    print(f"Bonus ({len(bonus)} attributs) : {share(bonus)}")
    print(f"classe_socle : {agg}" + (f" (plancher {SOCLE_GEOMEAN_EPS})" if agg == "geomean" else ""))

    F = SOCLE_AGG_FUNCS[agg](gdf, w[socle])
    B = weighted_nanmean(gdf, w[bonus])
    if bonus_minmax:
        B = (B - B.min()) / (B.max() - B.min())
    gate = ((F - (threshold - delta)) / (2 * delta)).clip(0, 1) if delta > 0 else (F >= threshold).astype(float)
    gate = gate.where(F.notna())
    return pd.DataFrame({
        "classe_socle": F.round(ROUND),
        "classe_bonus": B.round(ROUND),
        "seuil_atteint": (F >= threshold).astype(float).where(F.notna()),
        f"{run.index_col}_hierarchised": (F + gate * (1 - F) * B.fillna(0.0)).clip(upper=1).round(ROUND),
    }, index=gdf.index)


def plot_socle(gdf, run, threshold, delta, thresholds):
    """Histogramme de classe_socle et indice hiérarchisé vs indice habituel (km), tableau des km au-dessus des seuils."""
    hier = f"{run.index_col}_hierarchised"
    F = gdf["classe_socle"]
    km = gdf["length"] / 1000
    valid = F.notna()
    fig, axes = plt.subplots(1, 2, figsize=(16, 5))
    ax = axes[0]
    ax.hist(F[valid], bins=100, range=(0, 1), weights=km[valid], color="#2471a3")
    ax.axvline(threshold, color="#c0392b", lw=2, label=f"seuil T = {threshold}")
    if delta > 0:
        ax.axvspan(threshold - delta, threshold + delta, color="#c0392b", alpha=.12, label=f"rampe ± {delta}")
    ax.set_xlabel("classe_socle (minimal_cyclability_score)"); ax.set_ylabel("km de réseau")
    ax.set_title("Distribution de classe_socle à l'échelle des segments"); ax.legend(); ax.grid(alpha=.3)
    ax = axes[1]
    ax.hist(gdf.loc[valid, hier], bins=100, range=(0, 1), weights=km[valid], color="#27ae60", alpha=.8, label=hier)
    ax.hist(gdf.loc[valid, run.index_col], bins=100, range=(0, 1), weights=km[valid], histtype="step",
            color="k", lw=1.2, label=f"{run.index_col} (habituel)")
    ax.axvline(threshold, color="#c0392b", lw=2)
    ax.set_xlabel("indice"); ax.set_ylabel("km de réseau"); ax.set_title("Indice hiérarchisé vs indice habituel")
    ax.legend(); ax.grid(alpha=.3)
    fig.tight_layout()

    total = km[valid].sum()
    tab = pd.DataFrame([{"seuil T": t, "km au-dessus": km[valid & (F >= t)].sum(),
                         "% du réseau": km[valid & (F >= t)].sum() / total * 100,
                         "segments au-dessus": int((valid & (F >= t)).sum())} for t in thresholds]).set_index("seuil T")
    tab["km perdus vs seuil précédent"] = (-tab["km au-dessus"].diff()).fillna(0)
    return fig, tab.round({"km au-dessus": 1, "% du réseau": 1, "km perdus vs seuil précédent": 1})


# =============================================================================
# Export
# =============================================================================
def export_index(run, gdf: gpd.GeoDataFrame) -> None:
    """step3_index.csv / .parquet / .gpkg (couche step3_index). Marche : couches step3_index_urban et
    step3_index_non_urban, limitées aux segments du régime dont l'indice est défini.
    step3_index_segments_interet.gpkg si le territoire a une couche de segments d'intérêt."""
    out = run.step_dir(3)
    exp = gdf.to_crs(EXPORT_CRS)
    exp.to_csv(out / "step3_index.csv", index=False)
    exp.to_parquet(out / "step3_index.parquet")
    gpkg = out / "step3_index.gpkg"
    gpkg.unlink(missing_ok=True)
    exp.to_file(gpkg, layer="step3_index", driver="GPKG")
    print(f"step3_index : {len(exp):,} segments -> {out}")
    if "urbain" in exp.columns:
        for regime, value in (("urban", 1), ("non_urban", 0)):
            sub = exp[(exp["urbain"] == value) & exp[run.index_col].notna()]
            sub.to_file(gpkg, layer=f"step3_index_{regime}", driver="GPKG")
            print(f"  couche step3_index_{regime} : {len(sub):,} segments")
    export_interest_segments(run, gdf)


PARAMS_FILE = "step3_parametres.json"   # paramètres du run 3_1, relus par l'analyse des poids (step 4)


def write_parameters(run, params: dict) -> None:
    """step-3/step3_parametres.json : paramètres de compute_index et colonnes de poids utilisées."""
    payload = {"network": run.network, "territory": run.territory,
               "weight_columns": run.weight_columns, **params}
    path = run.step_dir(3) / PARAMS_FILE
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=list), encoding="utf-8")


def read_parameters(run) -> dict:
    """Paramètres du dernier run 3_1 ({} si step3_parametres.json n'existe pas)."""
    path = run.step_dir(3, create=False) / PARAMS_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


# =============================================================================
# Orchestration
# =============================================================================
def compute_index(run, *, max_missing_share=None, nan_policy="ignore",
                  tache_urbaine_buffer_m=100, rd_hors_agglo_mask_on=True,
                  dedup_parallel=True, hierarchised=True, socle_threshold=0.7, socle_delta=0.15,
                  socle_agg="mean", bonus_minmax=True, socle_hist_thresholds=(), export=True) -> IndexResult:
    """3_1 complet pour run.network. Paramètres marche : tache_urbaine_buffer_m, rd_hors_agglo_mask_on ;
    vélo : dedup_parallel, hierarchised, socle_* , bonus_minmax ; communs : max_missing_share, nan_policy."""
    walk = run.network == "walk"
    out = run.step_dir(3)
    res = IndexResult(index=None)
    info = load_index_info(run)
    attrs = info["attribute"].tolist()
    print(f"{len(attrs)} attributs dans l'indice : {attrs}")
    gdf = load_features(run, info)

    share = gdf[attrs].isna().mean(axis=1)
    gdf["part_attributs_manquants"] = share.round(4)
    no_data = share >= max_missing_share if max_missing_share is not None else pd.Series(False, index=gdf.index)
    print(f"Segments masqués « sans données » (seuil {max_missing_share}) : {int(no_data.sum()):,} / {len(gdf):,}")

    res.tables["nan_report"] = nan_report = fill_missing(gdf, info)
    nan_report.to_csv(out / "nan_replacement_report.csv", index=False)
    print(f"NaN avant remplissage : {int(nan_report['n_nan_before'].sum()):,} · remplacés : "
          f"{int(nan_report['n_nan_replaced'].sum()):,} · gardés : {int(nan_report['n_nan_after'].sum()):,}")

    if not walk and dedup_parallel and DEDUP_ATTRIBUTE in gdf.columns:
        gdf, removed, km = drop_parallel_duplicates(run, gdf)
        res.tables["doublons_km"] = km
        removed.to_crs(EXPORT_CRS).to_file(out / "step3_doublons_paralleles.gpkg",
                                           layer="step3_doublons_paralleles", driver="GPKG")
        no_data = no_data.loc[gdf.index]

    if walk:
        w_cols = run.weight_columns
        gdf["urbain"] = classify_urban(gdf, load_tache_urbaine(run, tache_urbaine_buffer_m))
        km_u = gdf.loc[gdf["urbain"] == 1, "length"].sum() / gdf["length"].sum()
        print(f"Tache urbaine dilatée de {tache_urbaine_buffer_m} m · segments urbains : {int(gdf['urbain'].sum()):,} / "
              f"{len(gdf):,} ({gdf['urbain'].mean():.1%} des segments, {km_u:.1%} de la longueur)")

    clip = clip_values(info, run)
    res.tables["statistiques"] = stats = attribute_statistics(gdf, attrs, clip)
    stats.to_csv(out / "attributes_statistics.csv", index=False)
    res.figures["histogrammes"] = plot_histograms(gdf, attrs, clip, out)

    normalize_attributes(gdf, info, clip)

    idx, unw = run.index_col, f"{run.index_col}_unweighted"
    if walk:
        w_u, w_nu = read_weights(info, w_cols["index_urban"]), read_weights(info, w_cols["index_non_urban"])
        gdf[idx] = regime_mean(gdf, w_u, w_nu, gdf["urbain"], nan_policy)
    else:
        w = read_weights(info, run.weight_columns["index"])
        gdf[idx] = weighted_sum(gdf, w, nan_policy)
    gdf[unw] = weighted_sum(gdf, {a: 1 for a in attrs}, nan_policy)
    gdf.loc[no_data, [idx, unw]] = np.nan
    gdf[idx], gdf[unw] = minmax(gdf[idx]), minmax(gdf[unw])
    for c in (idx, unw):
        print(f"{c:28s}: min={gdf[c].min():.4f}, max={gdf[c].max():.4f}, moyenne={gdf[c].mean():.4f}")

    specs = run.territory_config.get("rd_hors_agglo") or []
    if walk and rd_hors_agglo_mask_on and specs:
        ratios, report = rd_hors_agglo_mask(run, gdf, specs)
        report.to_csv(out / "rd_hors_agglo_route_sources.csv", index=False)
        res.tables["rd_hors_agglo"] = report
        gdf["rd_hors_agglo_masked"] = False
        gdf["rd_hors_agglo_overlap_ratio"] = np.nan
        if len(ratios):
            masked = gdf.loc[ratios.index, ["segment_id", idx, unw]].copy()
            masked["rd_hors_agglo_overlap_ratio"] = ratios.values
            masked.to_csv(out / "rd_hors_agglo_masked_segments.csv", index=False)
            gdf.loc[ratios.index, [idx, unw]] = np.nan
            gdf.loc[ratios.index, "rd_hors_agglo_masked"] = True
            gdf.loc[ratios.index, "rd_hors_agglo_overlap_ratio"] = ratios.values
        print(f"Masque RD hors agglo : {len(ratios):,} segments mis à NaN sur {idx} et {unw}")

    for cls in info["Class"].unique():
        sub = info[info["Class"] == cls]
        if walk:
            wu = dict(zip(sub["attribute"], sub[w_cols["class_urban"]]))
            wnu = dict(zip(sub["attribute"], sub[w_cols["class_non_urban"]]))
            gdf[f"Classe_{cls}"] = minmax(regime_mean(gdf, wu, wnu, gdf["urbain"], nan_policy).mask(no_data))
            gdf[f"Classe_{cls}_unweighted"] = minmax(
                weighted_sum(gdf, {a: 1 for a in sub["attribute"]}, nan_policy).mask(no_data))
        else:
            wc = dict(zip(sub["attribute"], sub[run.weight_columns["class"]]))
            gdf[f"Classe_{cls}"] = minmax(weighted_sum(gdf, wc, nan_policy).mask(no_data))
    print("Sous-indices : " + ", ".join(c for c in gdf.columns if c.startswith("Classe_")))

    ai = info.set_index("attribute")
    if walk:
        for regime, col, val in (("urbain", w_cols["index_urban"], 1), ("non_urbain", w_cols["index_non_urban"], 0)):
            m = gdf["urbain"] == val
            if m.any():
                res.tables[f"poids_effectifs_{regime}"] = effective_weights(
                    gdf.loc[m, attrs], pd.to_numeric(ai[col]), gdf.loc[m, idx])
    else:
        res.tables["poids_effectifs"] = effective_weights(gdf[attrs], pd.to_numeric(ai[run.weight_columns["index"]]),
                                                          gdf[idx])
    for name, tab in res.tables.items():
        if name.startswith("poids_effectifs"):
            tab.to_csv(out / f"{name}.csv")

    if not walk and hierarchised:
        hier = hierarchised_score(gdf, info, run, threshold=socle_threshold, delta=socle_delta,
                                  agg=socle_agg, bonus_minmax=bonus_minmax)
        hier.loc[no_data] = np.nan
        for c in hier.columns:
            gdf[c] = hier[c]
        ok = gdf["seuil_atteint"] == 1
        km = gdf["length"] / 1000
        print(f"Seuil T = {socle_threshold} (delta = {socle_delta}) : {km[ok].sum():,.0f} km sur "
              f"{km[gdf['classe_socle'].notna()].sum():,.0f} km atteignent le socle")
        print(f"Spearman {idx} / {idx}_hierarchised : {gdf[idx].corr(gdf[f'{idx}_hierarchised'], method='spearman'):.3f}")
        fig, tab = plot_socle(gdf, run, socle_threshold, socle_delta, socle_hist_thresholds)
        fig.savefig(out / "socle_histogramme.png", dpi=HIST_DPI, bbox_inches="tight")
        tab.to_csv(out / "socle_km_par_seuil.csv")
        res.figures["socle"], res.tables["socle_km_par_seuil"] = fig, tab

    common = {"max_missing_share": max_missing_share, "nan_policy": nan_policy}
    if walk:
        params = {**common, "tache_urbaine_buffer_m": tache_urbaine_buffer_m,
                  "rd_hors_agglo_mask_on": rd_hors_agglo_mask_on}
    else:
        params = {**common, "dedup_parallel": dedup_parallel, "hierarchised": hierarchised,
                  "socle_threshold": socle_threshold, "socle_delta": socle_delta, "socle_agg": socle_agg,
                  "bonus_minmax": bonus_minmax}
    write_parameters(run, params)

    res.index = gdf
    if export:
        export_index(run, gdf)
    return res
