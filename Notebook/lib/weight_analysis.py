# weight_analysis.py
"""Étape 4_1 : poids des attributs dans l'indice, au sein de chaque classe et dans l'indice.

Même méthode pour les deux réseaux (reprise de l'analyse vélo) :
- les attributs des sorties de step 3 sont dans [0, 1] et orientés « plus = mieux » ;
- un attribut NaN ne compte pas pour son unité : les poids sont renormalisés sur les attributs
  présents (même règle que nan_policy = "ignore" dans 3_1) ; seules les unités sans indice sont retirées ;
- 3_1 min-maxe une somme pondérée : l'indice est une fonction affine de la moyenne pondérée
  reconstruite. On estime Y ≈ alpha + beta * Ŷ pour que la décomposition de variance reste exacte.

Une « couche » = un jeu d'unités (carreaux, segments) et les colonnes de poids qui ont servi à son
indice. Marche : couches urbaine et non urbaine, chacune avec les poids de son régime.
Vélo : carreaux et segments, plus la classe socle (section 8).

Sections : 0 contrôles (orientation, fidélité de la reconstruction), 1 distribution, 2 contribution
moyenne, 3 décomposition de variance (3 bis covariances dans chaque classe, 3 ter classes -> indice),
4 déficit, 5 Spearman, 6 pondéré vs non pondéré, 8 classe socle (vélo), synthèse et export Excel.

Point d'entrée : `WeightAnalysis(run, layers, ...)`, une méthode par section, ou `analyse_weights`
pour tout enchaîner. Sorties dans step-4/analyse_poids.
"""
from __future__ import annotations

import warnings
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

from lib import attributs_info
from lib.index_compute import read_parameters

# =============================================================================
# Paramètres de méthode
# =============================================================================
OUT_SUBDIR = "analyse_poids"         # sous-dossier de step-4
DPI = 150
PALETTE = ["#2471a3", "#c0392b", "#27ae60", "#8e44ad"]
CLASS_COL = "Classe_{cls}"           # nom de la colonne d'une classe dans les sorties de step 3
SOCLE_COLS = ["classe_socle", "classe_bonus", "seuil_atteint"]   # + {network}_index_hierarchised
SOCLE_COMPARE_CLASSES = ["infrastructure", "securite"]           # classes tracées à côté de classe_socle
DEFAULT_SOCLE_THRESHOLD = 0.7        # si step3_parametres.json est absent

# Alertes de la synthèse
ALERT_DEAD_ZERO_PCT = 90             # « quasi mort » : poids > 0 et plus de 90 % d'unités à 0
ALERT_UNDER_RATIO = 0.25             # « sous-représenté » : part du score moyen < 25 % du poids nominal
ALERT_REVERSE_RHO = -0.05            # « sens inverse » : Spearman avec l'indice < -0,05
DEFICIT_QUANTILE = 0.25              # déficit calculé aussi sur le quartile inférieur de l'indice
QUINTILES = 5                        # section 6 : part des unités qui changent de quintile


# =============================================================================
# Couches par défaut
# =============================================================================
def default_layers(run, which=None) -> dict:
    """Couches à analyser. Clés possibles :
    marche : carreau200_urban, carreau200_non_urban (défaut), segments_urban, segments_non_urban ;
    vélo   : carreau200, segments (défaut)."""
    step3 = run.step_dir(3, create=False)
    carreaux_gpkg = step3 / "step3_aggregated_index_carreau200.gpkg"
    segments = step3 / "step3_index.parquet"
    wc = run.weight_columns
    if run.network == "walk":
        layers = {}
        for regime, value in (("urban", 1), ("non_urban", 0)):
            w = {"index_weight": wc[f"index_{regime}"], "class_weight": wc[f"class_{regime}"]}
            layers[f"carreau200_{regime}"] = {"path": carreaux_gpkg,
                                              "layer": f"step3_aggregated_index_carreau200_{regime}",
                                              "id_col": "GRID_ID", "unit": "carreaux", **w}
            layers[f"segments_{regime}"] = {"path": segments, "filter": ("urbain", value),
                                            "id_col": "segment_id", "unit": "segments", **w}
        default = ["carreau200_urban", "carreau200_non_urban"]
    else:
        w = {"index_weight": wc["index"], "class_weight": wc["class"], "socle_col": wc.get("socle")}
        layers = {"carreau200": {"path": step3 / "step3_aggregated_index_carreau200.parquet",
                                 "id_col": "GRID_ID", "unit": "carreaux", **w},
                  "segments": {"path": segments, "id_col": "segment_id", "unit": "segments", **w}}
        default = list(layers)
    which = default if which is None else list(which)
    unknown = sorted(set(which) - set(layers))
    if unknown:
        raise KeyError(f"Couche(s) inconnue(s) : {unknown} (possibles : {list(layers)})")
    return {k: layers[k] for k in which}


# =============================================================================
# Briques de calcul
# =============================================================================
def load_weights(run, cfg: dict, available_cols) -> pd.DataFrame:
    """Poids de l'Excel du réseau pour les attributs de l'indice (même filtre que 3_1) présents dans la couche.
    Colonnes : Class, poids_index, poids_classe, impact_attribut (+ socle si la couche en a une)."""
    w = attributs_info.rows_for_index(attributs_info.load(run))
    absent = sorted(set(w["attribute"]) - set(available_cols))
    if absent:
        print(f"   attributs inclus dans l'Excel mais absents de la couche : {absent}")
    w = w[w["attribute"].isin(available_cols)].copy()
    out = pd.DataFrame({"Class": w["Class"].values, "attribute": w["attribute"].values,
                        "poids_index": pd.to_numeric(w[cfg["index_weight"]], errors="coerce").fillna(0.0).values,
                        "poids_classe": pd.to_numeric(w[cfg["class_weight"]], errors="coerce").fillna(0.0).values,
                        "impact_attribut": (w["impact_attribut"].values if "impact_attribut" in w
                                            else np.full(len(w), np.nan))})
    socle_col = cfg.get("socle_col")
    if socle_col and socle_col in w.columns:
        out["socle"] = w[socle_col].values
    return out.drop_duplicates("attribute").set_index("attribute")


def weighted_contrib(X: pd.DataFrame, w: pd.Series) -> pd.DataFrame:
    """Contributions c_a = w̃_a * x_a, NaN ignorés comme dans 3_1 : pour chaque unité, les poids sont
    renormalisés sur les attributs présents et un attribut NaN contribue 0. Somme des c_a = moyenne
    pondérée sur les attributs présents (score de 3_1 à une fonction affine près). Unité sans
    attribut présent : NaN."""
    present = X.notna()
    w_pres = present.mul(w.values, axis=1).sum(axis=1)
    return X.fillna(0).mul(w.values, axis=1).div(w_pres.where(w_pres > 0), axis=0)


def calibrate(y: pd.Series, yhat: pd.Series) -> tuple[float, float]:
    """Y ≈ alpha + beta * Ŷ (moindres carrés, sur les unités où les deux existent)."""
    m = np.isfinite(y) & np.isfinite(yhat)
    beta, alpha = np.polyfit(yhat[m], y[m], 1)
    return alpha, beta


def fidelity(y, yhat, alpha, beta) -> dict:
    m = np.isfinite(y) & np.isfinite(yhat)
    y, yhat = y[m], yhat[m]
    yc = alpha + beta * yhat
    return {"pearson_r": np.corrcoef(y, yhat)[0, 1], "alpha": alpha, "beta": beta,
            "R2_calibre": 1 - ((y - yc) ** 2).sum() / ((y - y.mean()) ** 2).sum(),
            "MAE_calibre": (y - yc).abs().mean(),
            "MAE_brut (sans calibration)": (y - yhat).abs().mean()}


def variance_decomp(contrib_df: pd.DataFrame, y: pd.Series, alpha=0.0, beta=1.0) -> pd.Series:
    """Part de variance Cov(beta c_a, Y) / Var(Y) en %, résidu inclus (somme = 100 %)."""
    m = y.notna() & contrib_df.notna().all(axis=1)
    contrib_df, y = contrib_df[m], y[m]
    var = y.var()
    shares = contrib_df.apply(lambda c: np.cov(beta * c, y)[0, 1]) / var * 100
    resid = y - alpha - beta * contrib_df.sum(axis=1)
    shares["(résidu)"] = np.cov(resid, y)[0, 1] / var * 100
    return shares


def effective_weights_ols(X: pd.DataFrame, y: pd.Series) -> pd.Series:
    """Coefficients OLS de Y sur les attributs (unités complètes), ramenés en %."""
    m = X.notna().all(axis=1) & y.notna()
    X, y = X[m], y[m]
    b, *_ = np.linalg.lstsq(np.c_[X.values, np.ones(len(X))], y.values, rcond=None)
    coef = pd.Series(b[:-1], index=X.columns)
    return coef / coef.sum() * 100


def mean_contrib(contrib_df: pd.DataFrame) -> pd.DataFrame:
    m = contrib_df.mean()
    return pd.DataFrame({"contrib_moy": m, "part_%": m / m.sum() * 100})


def grouped_barh(table, title, xlabel, ax=None, order=None, colors=None):
    """table : index = attributs, colonnes = couches."""
    order = order if order is not None else table.index
    table = table.reindex(order)
    ax = ax or plt.gca()
    n = table.shape[1]
    h = 0.8 / n
    y = np.arange(len(table))
    for i, k in enumerate(table.columns):
        ax.barh(y + (i - (n - 1) / 2) * h, table[k].values, height=h, label=k, color=(colors or {}).get(k))
    ax.set_yticks(y, table.index)
    ax.invert_yaxis()
    ax.set_title(title)
    ax.set_xlabel(xlabel)
    ax.grid(axis="x", alpha=.3)
    if n > 1:
        ax.legend()
    return ax


def class_axes(n, ncols=3, size=(6, 5)):
    """Grille de sous-graphiques pour n classes (cases en trop masquées)."""
    nrows = int(np.ceil(n / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(size[0] * ncols, size[1] * nrows), squeeze=False)
    for ax in axes.flat[n:]:
        ax.set_visible(False)
    return fig, axes.flat[:n]


def plot_matrix(ax, M, title, fmt="{:.1f}"):
    lim = np.nanmax(np.abs(M.values)) or 1
    im = ax.imshow(M.values, cmap="RdBu_r", vmin=-lim, vmax=lim)
    ax.set_xticks(range(len(M)), M.columns, rotation=45, ha="right")
    ax.set_yticks(range(len(M)), M.index)
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            ax.text(j, i, fmt.format(M.iat[i, j]), ha="center", va="center", fontsize=8,
                    fontweight="bold" if i == j else "normal")
    ax.set_title(title)
    return im


def _stats_row(s: pd.Series) -> dict:
    s = s.dropna()
    q = s.quantile([.05, .25, .5, .75, .95])
    return {"mean": s.mean(), "std": s.std(), "min": s.min(), "P5": q[.05], "P25": q[.25], "median": q[.5],
            "P75": q[.75], "P95": q[.95], "max": s.max(), "IQR": q[.75] - q[.25], "skew": s.skew()}


def _alerts(row) -> str:
    a = []
    if row["poids_nominal_%"] > 0 and row["%zero"] > ALERT_DEAD_ZERO_PCT:
        a.append("quasi mort")
    if row["poids_nominal_%"] > 0 and row["part_score_moy_%"] < ALERT_UNDER_RATIO * row["poids_nominal_%"]:
        a.append("sous-représenté")
    if row["poids_classe"] > 0 and not row["poids_nominal_%"] > 0:
        a.append("classe seulement")
    if row["poids_classe"] == 0 and row["poids_nominal_%"] > 0:
        a.append("indice seulement")
    if row["spearman_index"] < ALERT_REVERSE_RHO:
        a.append("sens inverse")
    return ", ".join(a)


# =============================================================================
# Analyse
# =============================================================================
class WeightAnalysis:
    """Toutes les sections de l'analyse des poids pour un réseau. Chaque méthode calcule ses tableaux
    (dans self.tables), enregistre ses figures dans out_dir et renvoie le tableau principal."""

    def __init__(self, run, layers: dict | None = None, *, socle_threshold: float | None = None,
                 out_dir: Path | None = None):
        warnings.filterwarnings("ignore", category=RuntimeWarning)
        self.run = run
        self.network = run.network
        self.layers = layers if layers is not None else default_layers(run)
        self.index_col = run.index_col
        self.unweighted_col = f"{run.index_col}_unweighted"
        self.hier_col = f"{run.index_col}_hierarchised"
        params = read_parameters(run)
        self.step3_params = params
        if socle_threshold is None:
            socle_threshold = params.get("socle_threshold", DEFAULT_SOCLE_THRESHOLD)
        self.socle_threshold = socle_threshold
        self.out_dir = Path(out_dir) if out_dir else run.step_dir(4) / OUT_SUBDIR
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.colors = {k: PALETTE[i % len(PALETTE)] for i, k in enumerate(self.layers)}
        self.tables: dict = {}
        self.figures: dict = {}
        self.data = {k: self._load_layer(k) for k in self.layers}
        self.first = next(iter(self.data))
        self.classes = list(dict.fromkeys(c for d in self.data.values() for c in d["classes"]))
        print("Classes :", self.classes)
        if params:
            print(f"Paramètres de 3_1 (step3_parametres.json) : {params}")
        else:
            print("step3_parametres.json absent : relancer 3_1 pour le produire "
                  f"(seuil socle par défaut = {self.socle_threshold})")

    # --- chargement ------------------------------------------------------------
    def _load_layer(self, key: str) -> dict:
        cfg = self.layers[key]
        path = Path(cfg["path"])
        filt = cfg.get("filter")
        if path.suffix == ".parquet":
            import pyarrow.parquet as pq
            cols_file = pq.read_schema(path).names
            weights = load_weights(self.run, cfg, cols_file)
            classes = list(dict.fromkeys(weights["Class"]))
            want = ([cfg["id_col"]] + list(weights.index) + [CLASS_COL.format(cls=c) for c in classes]
                    + [self.index_col, self.unweighted_col, *SOCLE_COLS, self.hier_col]
                    + ([filt[0]] if filt else []))
            gdf = pd.read_parquet(path, columns=[c for c in dict.fromkeys(want) if c in cols_file])
        else:
            gdf = gpd.read_file(path, layer=cfg.get("layer"), ignore_geometry=True)
            weights = load_weights(self.run, cfg, gdf.columns)
        if filt:
            gdf = gdf[gdf[filt[0]] == filt[1]]

        classes = list(dict.fromkeys(weights["Class"]))
        class_cols = {c: CLASS_COL.format(cls=c) for c in classes}
        attrs = list(weights.index)
        extra = [c for c in [self.unweighted_col, *SOCLE_COLS, self.hier_col] if c in gdf.columns]
        used = attrs + list(class_cols.values()) + [self.index_col] + extra
        missing = [c for c in used if c not in gdf.columns]
        if missing:
            raise KeyError(f"[{key}] colonnes absentes : {missing}")

        df = gdf[[cfg["id_col"]] + used].copy()
        df[used] = df[used].apply(pd.to_numeric, errors="coerce")
        print(f"[{key}] {len(df):,} {cfg['unit']} | {len(attrs)} attributs | {len(classes)} classes | "
              f"poids {cfg['index_weight']} / {cfg['class_weight']}")
        nan_attr = df[attrs].isna().sum()[lambda s: s > 0]
        if len(nan_attr):
            print("   attributs NaN (ignorés unité par unité, comme dans 3_1) :", nan_attr.to_dict())
        no_target = df[self.index_col].isna()
        if no_target.any():
            print(f"   unités sans {self.index_col} (retirées) : {int(no_target.sum()):,}")
        df = df.loc[~no_target].reset_index(drop=True)
        return {"df": df, "weights": weights, "attrs": attrs, "classes": classes, "class_cols": class_cols,
                "unit": cfg["unit"], "index_weight": cfg["index_weight"]}

    # --- utilitaires -------------------------------------------------------------
    def class_order(self, index) -> list:
        """Attributs triés par classe (ordre de l'Excel) puis dans l'ordre de l'Excel."""
        w = self.data[self.first]["weights"]
        pos = {a: i for i, a in enumerate(w.index)}
        cls = {c: i for i, c in enumerate(self.classes)}
        return sorted(index, key=lambda a: (cls.get(w["Class"].get(a), 99), pos.get(a, 999)))

    def _target_col(self, d, key):
        return self.index_col if key[0] == "index" else d["class_cols"][key[1]]

    @staticmethod
    def _nominal_share(d, level, cls=None) -> pd.Series:
        w = d["weights"]
        if level == "index":
            s = w[w["poids_index"] > 0]["poids_index"]
        else:
            s = w[(w["Class"] == cls) & (w["poids_classe"] > 0)]["poids_classe"]
        return s / s.sum() * 100

    def _save(self, fig, name: str):
        fig.tight_layout()
        fig.savefig(self.out_dir / name, dpi=DPI, bbox_inches="tight")
        self.figures[name] = fig
        return fig

    # --- 0. contrôles -------------------------------------------------------------
    def weights_table(self) -> pd.DataFrame:
        """Poids de chaque couche (poids_classe, poids_index)."""
        data = self.data
        wcmp = pd.concat({k: d["weights"][["poids_classe", "poids_index"]] for k, d in data.items()}, axis=1)
        wcmp.insert(0, "Class", pd.concat([d["weights"]["Class"] for d in data.values()]).groupby(level=0).first())
        wcmp.insert(1, "impact", pd.concat([d["weights"]["impact_attribut"] for d in data.values()])
                    .groupby(level=0).first())
        wcmp = wcmp.loc[wcmp["Class"].map({c: i for i, c in enumerate(self.classes)}).sort_values(kind="stable").index]
        self.tables["poids"] = wcmp
        return wcmp

    def orientation_check(self) -> pd.DataFrame:
        """Spearman de chaque attribut avec sa classe : un attribut défavorable doit déjà être inversé (rho > 0)."""
        rows = []
        for k, d in self.data.items():
            df, w = d["df"], d["weights"]
            for a, r in w[w["poids_classe"] > 0].iterrows():
                rho = stats.spearmanr(df[a], df[d["class_cols"][r["Class"]]], nan_policy="omit").statistic
                rows.append((k, a, r["Class"], r["impact_attribut"], rho))
        chk = pd.DataFrame(rows, columns=["layer", "attribut", "classe", "impact", "spearman_avec_classe"])
        self.tables["orientation"] = chk
        bad = chk[(chk.impact == "defavorable") & (chk.spearman_avec_classe < 0)]
        print(f"Attributs défavorables avec corrélation négative à leur classe (non inversés ?) : {len(bad)}")
        return chk[chk.spearman_avec_classe < 0]

    def one_level_attributes(self) -> pd.DataFrame:
        """Attributs qui comptent à un seul des deux niveaux (classe ou indice)."""
        out = {k: d["weights"][(d["weights"]["poids_classe"] > 0) != (d["weights"]["poids_index"] > 0)]
               for k, d in self.data.items()}
        out = pd.concat(out, names=["layer"]) if any(len(v) for v in out.values()) else pd.DataFrame()
        self.tables["un_seul_niveau"] = out
        return out

    def reconstruction(self) -> pd.DataFrame:
        """Contributions c_a par classe et pour l'indice, calibration affine et fidélité."""
        fid = []
        for k, d in self.data.items():
            df, w = d["df"], d["weights"]
            contrib = {}
            for c in d["classes"]:
                wk = w[(w["Class"] == c) & (w["poids_classe"] > 0)]["poids_classe"]
                contrib[("class", c)] = weighted_contrib(df[wk.index], wk) if len(wk) else pd.DataFrame(index=df.index)
            wi = w[w["poids_index"] > 0]["poids_index"]
            contrib[("index", None)] = weighted_contrib(df[wi.index], wi)
            d["contrib"], d["calib"] = contrib, {}
            for key, cb in contrib.items():
                if not cb.shape[1]:
                    continue
                y, yhat = df[self._target_col(d, key)], cb.sum(axis=1, min_count=1)
                d["calib"][key] = calibrate(y, yhat)
                fid.append({"layer": k, "cible": key[1] or self.index_col, **fidelity(y, yhat, *d["calib"][key])})
        fid = pd.DataFrame(fid).set_index(["layer", "cible"])
        self.tables["fidelite"] = fid
        self._class_weights()
        return fid

    def ols_diagnostic(self) -> pd.DataFrame:
        """Somme des coefficients OLS bruts de chaque score : doit être proche de beta."""
        rows = []
        for k, d in self.data.items():
            for key, cb in d["contrib"].items():
                if not cb.shape[1]:
                    continue
                tcol = self._target_col(d, key)
                m = d["df"][cb.columns].notna().all(axis=1) & d["df"][tcol].notna()
                X, y = d["df"].loc[m, cb.columns].values, d["df"].loc[m, tcol].values
                b, *_ = np.linalg.lstsq(np.c_[X, np.ones(len(X))], y, rcond=None)
                rows.append({"layer": k, "cible": key[1] or self.index_col, "n_attributs": cb.shape[1],
                             "somme_coefs": b[:-1].sum(), "beta_calibration": d["calib"][key][1], "constante": b[-1]})
        out = pd.DataFrame(rows).set_index(["layer", "cible"])
        self.tables["ols_diagnostic"] = out
        return out

    def _class_weights(self) -> pd.DataFrame:
        """Poids implicite de chaque classe dans l'indice (somme des poids d'indice de ses attributs)."""
        cls_w = pd.DataFrame({
            k: d["weights"][d["weights"]["poids_index"] > 0].groupby("Class")["poids_index"].sum()
               .pipe(lambda s: s / s.sum()).reindex(self.classes)
            for k, d in self.data.items()})
        cls_w.columns.name = "poids de la classe dans l'indice"
        self.tables["poids_classes"] = self.cls_w = cls_w
        return cls_w

    # --- 1. distribution ------------------------------------------------------------
    @staticmethod
    def _describe(d) -> pd.DataFrame:
        df, w = d["df"], d["weights"]
        attrs = w.index
        X = df[attrs]
        return pd.DataFrame({
            "classe": w.loc[attrs, "Class"], "poids_classe": w.loc[attrs, "poids_classe"],
            "poids_index": w.loc[attrs, "poids_index"],
            "mean": X.mean(), "median": X.median(), "std": X.std(),
            "%NaN": X.isna().mean() * 100,
            "%zero": (X == 0).where(X.notna()).mean() * 100, "%one": (X == 1).where(X.notna()).mean() * 100,
            "IQR": X.quantile(.75) - X.quantile(.25), "P5-P95": X.quantile(.95) - X.quantile(.05),
            "skew": X.skew()})

    def distribution(self) -> pd.DataFrame:
        data = self.data
        self.desc = {k: self._describe(d) for k, d in data.items()}
        desc_cmp = pd.concat(self.desc, axis=1)
        desc_cmp = desc_cmp.loc[self.class_order(desc_cmp.index)]
        self.tables["distribution"] = desc_cmp
        order_all = desc_cmp.index

        fig, axes = plt.subplots(1, 3, figsize=(17, 9), sharey=True)
        for ax, m, lab in zip(axes, ["%zero", "%one", "P5-P95"], ["% unités", "% unités", "plage P5–P95"]):
            grouped_barh(pd.DataFrame({k: self.desc[k][m] for k in data}), m, lab, ax=ax, order=order_all,
                         colors=self.colors)
        self._save(fig, "1_distribution.png")

        attrs_box = [a for a in order_all if any(a in data[k]["weights"].index
                                                 and data[k]["weights"].loc[a, "poids_index"] > 0 for k in data)]
        n = len(data)
        wbox = 0.8 / n
        fig, ax = plt.subplots(figsize=(16, 5))
        pos = np.arange(len(attrs_box))
        for i, k in enumerate(data):
            vals = [data[k]["df"][a].dropna().values if a in data[k]["df"] else [] for a in attrs_box]
            bp = ax.boxplot(vals, positions=pos + (i - (n - 1) / 2) * wbox, widths=wbox * .85,
                            patch_artist=True, showfliers=False)
            for b in bp["boxes"]:
                b.set_facecolor(self.colors[k])
                b.set_alpha(.6)
        ax.set_xticks(pos, attrs_box, rotation=60, ha="right")
        if n > 1:
            ax.legend([plt.Rectangle((0, 0), 1, 1, color=self.colors[k], alpha=.6) for k in data], list(data))
        ax.set_title("Distribution des attributs (sans outliers)")
        ax.grid(axis="y", alpha=.3)
        self._save(fig, "1_boxplots.png")
        return desc_cmp

    # --- 2. contribution moyenne ---------------------------------------------------------
    def contributions(self) -> pd.DataFrame:
        data = self.data
        rows = {}
        for k, d in data.items():
            t = mean_contrib(d["contrib"][("index", None)])
            t["poids_nominal_%"] = self._nominal_share(d, "index")
            t["ratio_part/nominal"] = t["part_%"] / t["poids_nominal_%"]
            t["classe"] = d["weights"].loc[t.index, "Class"]
            rows[k] = t
        m2_index = pd.concat(rows, axis=1)
        m2_index = m2_index.loc[self.class_order(m2_index.index)]
        self.tables["contrib_index"] = self.m2_index = m2_index

        fig, axes = plt.subplots(1, 2, figsize=(15, 8), sharey=True)
        order = m2_index.index
        grouped_barh(pd.DataFrame({k: m2_index[(k, "poids_nominal_%")] for k in data}),
                     "Poids nominal dans l'indice", "%", ax=axes[0], order=order, colors=self.colors)
        grouped_barh(pd.DataFrame({k: m2_index[(k, "part_%")] for k in data}),
                     "Part du score moyen de l'indice", "%", ax=axes[1], order=order, colors=self.colors)
        self._save(fig, "2_contrib_index.png")

        self.m2_class = {}
        fig, axes = class_axes(len(self.classes))
        for ax, c in zip(axes, self.classes):
            t = {}
            for k, d in data.items():
                cb = d["contrib"].get(("class", c), pd.DataFrame())
                if cb.shape[1]:
                    tt = mean_contrib(cb)
                    tt["poids_nominal_%"] = self._nominal_share(d, "class", c)
                    t[k] = tt
            self.m2_class[c] = pd.concat(t, axis=1)
            tab = pd.DataFrame({k: self.m2_class[c][(k, "part_%")] for k in t})
            nom = pd.DataFrame({k: self.m2_class[c][(k, "poids_nominal_%")] for k in t})
            grouped_barh(tab, f"{c} — part du score moyen", "%", ax=ax, colors=self.colors)
            ax.scatter(nom.iloc[:, 0].reindex(tab.index).values, np.arange(len(tab)), marker="|", s=300,
                       color="k", zorder=3, label="poids nominal")
        self._save(fig, "2_contrib_classes.png")
        self.tables["contrib_classes"] = self.m2_class
        return m2_index

    # --- 3. variance ------------------------------------------------------------------
    def variance(self) -> pd.DataFrame:
        data = self.data
        m3 = {}
        for k, d in data.items():
            y = d["df"][self.index_col]
            cb = d["contrib"][("index", None)]
            m3[k] = pd.DataFrame({
                "part_variance_%": variance_decomp(cb, y, *d["calib"][("index", None)]),
                "poids_nominal_%": self._nominal_share(d, "index"),
                "poids_effectif_OLS_%": effective_weights_ols(d["df"][cb.columns], y)})
        m3_index = pd.concat(m3, axis=1)
        m3_index = m3_index.loc[self.class_order([a for a in m3_index.index if a != "(résidu)"]) + ["(résidu)"]]
        self.tables["variance_index"] = self.m3_index = m3_index

        fig, axes = plt.subplots(1, 2, figsize=(15, 8), sharey=True)
        order = m3_index.index
        grouped_barh(pd.DataFrame({k: m3_index[(k, "part_variance_%")] for k in data}),
                     f"{self.index_col} — part de variance expliquée", "%", ax=axes[0], order=order, colors=self.colors)
        grouped_barh(pd.DataFrame({k: m3_index[(k, "poids_effectif_OLS_%")] for k in data}),
                     f"{self.index_col} — poids effectif (OLS)", "%", ax=axes[1], order=order, colors=self.colors)
        for ax in axes:
            ax.axvline(0, color="k", lw=.8)
        self._save(fig, "3_variance_index.png")

        self.m3_class = {}
        fig, axes = class_axes(len(self.classes))
        for ax, c in zip(axes, self.classes):
            t = {}
            for k, d in data.items():
                cb = d["contrib"].get(("class", c), pd.DataFrame())
                if cb.shape[1]:
                    y = d["df"][d["class_cols"][c]]
                    t[k] = pd.DataFrame({"part_variance_%": variance_decomp(cb, y, *d["calib"][("class", c)]),
                                         "poids_nominal_%": self._nominal_share(d, "class", c),
                                         "poids_effectif_OLS_%": effective_weights_ols(d["df"][cb.columns], y)})
            self.m3_class[c] = pd.concat(t, axis=1)
            grouped_barh(pd.DataFrame({k: self.m3_class[c][(k, "part_variance_%")] for k in t}),
                         f"{c} — part de variance", "%", ax=ax, colors=self.colors)
            ax.axvline(0, color="k", lw=.8)
        self._save(fig, "3_variance_classes.png")
        self.tables["variance_classes"] = self.m3_class
        return m3_index

    def _class_cov_decomp(self, d, cls):
        w = d["weights"]
        s = w[(w["Class"] == cls) & (w["poids_classe"] > 0)]["poids_classe"]
        if not len(s):
            return None
        alpha, beta = d["calib"][("class", cls)]
        Cc = d["contrib"][("class", cls)][s.index]
        y = d["df"][d["class_cols"][cls]]
        m = y.notna() & Cc.notna().all(axis=1)
        Cc, y = Cc[m], y[m]
        X = d["df"].loc[m, s.index]
        var_y = y.var()
        M = Cc.cov() * beta ** 2 / var_y * 100
        resid = y - alpha - beta * Cc.sum(axis=1)
        res = pd.Series({a: beta * np.cov(Cc[a], resid)[0, 1] / var_y * 100 for a in s.index})
        table = pd.DataFrame({"effet_propre_%": np.diag(M), "covariance_autres_%": M.sum(axis=1) - np.diag(M),
                              "residu_%": res}, index=s.index)
        table["total_%"] = table.sum(axis=1)
        return {"cov": X.cov(), "corr": X.corr(), "M": M, "table": table}

    def covariances(self) -> dict:
        """3 bis : décomposition effet propre / covariance / résidu dans chaque classe."""
        self.cov_results = {}
        for c in self.classes:
            res = {k: self._class_cov_decomp(d, c) for k, d in self.data.items() if c in d["classes"]}
            res = {k: v for k, v in res.items() if v is not None and len(v["M"]) > 1}
            self.cov_results[c] = res
            if not res:
                print(f"{c} : un seul attribut, pas de covariance à afficher.")
                continue
            fig, axes = plt.subplots(1, len(res), figsize=(7 * len(res), 6), squeeze=False)
            for ax, (k, r) in zip(axes[0], res.items()):
                im = plot_matrix(ax, r["M"], f"{c} — {k}\ncontribution à Var(classe), %")
                fig.colorbar(im, ax=ax, shrink=.7)
            self._save(fig, f"3bis_covariance_{c}.png")
        self.tables["covariances"] = self.cov_results
        return self.cov_results

    def classes_to_index(self) -> pd.DataFrame:
        """3 ter : contribution de chaque score de classe à la variance de l'indice."""
        rows = {}
        for k, d in self.data.items():
            y = d["df"][self.index_col]
            cls_k = [c for c in self.classes if c in d["classes"] and pd.notna(self.cls_w.loc[c, k])]
            Cdf = pd.DataFrame({c: d["df"][d["class_cols"][c]] * self.cls_w.loc[c, k] for c in cls_k})
            a, b = calibrate(y, Cdf.sum(axis=1))
            rows[k] = pd.DataFrame({
                "poids_nominal_%": self.cls_w[k] * 100,
                "part_variance_%": variance_decomp(Cdf, y, a, b),
                "poids_effectif_OLS_%": effective_weights_ols(
                    d["df"][[d["class_cols"][c] for c in cls_k]].set_axis(cls_k, axis=1), y)})
        out = pd.concat(rows, axis=1)
        self.tables["classes_vers_index"] = self.m3_classes_to_index = out
        return out

    # --- 4. déficit ------------------------------------------------------------------
    def _deficit_table(self, d, level="index", cls=None):
        w, df = d["weights"], d["df"]
        if level == "index":
            s = w[w["poids_index"] > 0]["poids_index"]
            y = df[self.index_col]
        else:
            s = w[(w["Class"] == cls) & (w["poids_classe"] > 0)]["poids_classe"]
            y = df[d["class_cols"][cls]]
        if not len(s):
            return None
        D = weighted_contrib(1 - df[s.index], s)
        q1 = y <= y.quantile(DEFICIT_QUANTILE)
        return pd.DataFrame({
            "deficit_moy": D.mean(), "part_deficit_%": D.mean() / D.mean().sum() * 100,
            "deficit_moy_Q1": D[q1].mean(), "part_deficit_Q1_%": D[q1].mean() / D[q1].mean().sum() * 100})

    def deficit(self) -> pd.DataFrame:
        data = self.data
        m4_index = pd.concat({k: self._deficit_table(d) for k, d in data.items()}, axis=1)
        m4_index = m4_index.loc[self.class_order(m4_index.index)]
        self.tables["deficit_index"] = self.m4_index = m4_index
        fig, axes = plt.subplots(1, 2, figsize=(15, 8), sharey=True)
        order = m4_index.index
        grouped_barh(pd.DataFrame({k: m4_index[(k, "part_deficit_%")] for k in data}),
                     "Part du déficit — toutes unités", "%", ax=axes[0], order=order, colors=self.colors)
        grouped_barh(pd.DataFrame({k: m4_index[(k, "part_deficit_Q1_%")] for k in data}),
                     "Part du déficit — quartile inférieur", "%", ax=axes[1], order=order, colors=self.colors)
        self._save(fig, "4_deficit_index.png")

        self.m4_class = {}
        fig, axes = class_axes(len(self.classes))
        for ax, c in zip(axes, self.classes):
            t = {k: self._deficit_table(d, "class", c) for k, d in data.items() if c in d["classes"]}
            t = {k: v for k, v in t.items() if v is not None}
            self.m4_class[c] = pd.concat(t, axis=1)
            grouped_barh(pd.DataFrame({k: self.m4_class[c][(k, "part_deficit_%")] for k in t}),
                         f"{c} — part du déficit", "%", ax=ax, colors=self.colors)
        self._save(fig, "4_deficit_classes.png")
        self.tables["deficit_classes"] = self.m4_class
        return m4_index

    # --- 5. Spearman ------------------------------------------------------------------
    def spearman(self) -> pd.DataFrame:
        self.m5 = {}
        for k, d in self.data.items():
            df = d["df"]
            targets = {**{c: d["class_cols"][c] for c in d["classes"]}, self.index_col: self.index_col}
            attrs = self.class_order(d["weights"].index)
            self.m5[k] = pd.DataFrame({t: [stats.spearmanr(df[a], df[col], nan_policy="omit").statistic
                                           for a in attrs] for t, col in targets.items()}, index=attrs)
        fig, axes = plt.subplots(1, len(self.m5), figsize=(8 * len(self.m5), 10), squeeze=False)
        for ax, (k, M) in zip(axes[0], self.m5.items()):
            im = ax.imshow(M.values, cmap="RdBu_r", vmin=-1, vmax=1, aspect="auto")
            ax.set_xticks(range(M.shape[1]), M.columns, rotation=45, ha="right")
            ax.set_yticks(range(M.shape[0]), M.index)
            w = self.data[k]["weights"]
            for lbl in ax.get_yticklabels():
                if w.loc[lbl.get_text(), "poids_index"] == 0:
                    lbl.set_color("grey")
                    lbl.set_style("italic")
            for i in range(M.shape[0]):
                for j in range(M.shape[1]):
                    ax.text(j, i, f"{M.iat[i, j]:.2f}", ha="center", va="center", fontsize=7)
            ax.set_title(f"Spearman — {k} (gris = poids 0 dans l'indice)")
        fig.colorbar(im, ax=axes, shrink=.6)
        fig.savefig(self.out_dir / "5_spearman.png", dpi=DPI, bbox_inches="tight")
        self.figures["5_spearman.png"] = fig
        out = pd.concat(self.m5, axis=1)
        self.tables["spearman"] = out
        return out

    # --- 6. pondéré vs non pondéré -------------------------------------------------------
    def weighted_vs_unweighted(self) -> dict:
        self.m6 = {}
        for k, d in self.data.items():
            df = d["df"]
            if self.unweighted_col not in df:
                print(f"[{k}] pas de colonne {self.unweighted_col} : section ignorée")
                continue
            y_w, y_u = df[self.index_col], df[self.unweighted_col]
            rho = stats.spearmanr(y_w, y_u).statistic
            q_w = pd.qcut(y_w, QUINTILES, labels=False, duplicates="drop")
            q_u = pd.qcut(y_u, QUINTILES, labels=False, duplicates="drop")
            print(f"[{k}] Spearman pondéré / non pondéré = {rho:.3f} | "
                  f"unités qui changent de quintile : {(q_w != q_u).mean():.1%}")
            attrs = list(d["weights"].index)
            cb_u = weighted_contrib(df[attrs], pd.Series(1.0, index=attrs))
            a, b = calibrate(y_u, cb_u.sum(axis=1))
            t = pd.DataFrame({
                "poids_nominal_%": self._nominal_share(d, "index"),
                "poids_egal_%": pd.Series(100 / len(attrs), index=attrs),
                "part_variance_pondere_%": self.m3_index[k]["part_variance_%"],
                "part_variance_non_pondere_%": variance_decomp(cb_u, y_u, a, b)})
            self.m6[k] = t.loc[self.class_order([i for i in t.index if i != "(résidu)"]) + ["(résidu)"]]

            fig, axes = plt.subplots(1, 2, figsize=(16, 8), gridspec_kw={"width_ratios": [1, 1.4]})
            axes[0].hexbin(y_u, y_w, gridsize=60, bins="log", cmap="Blues", mincnt=1)
            axes[0].set_xlabel(self.unweighted_col)
            axes[0].set_ylabel(self.index_col)
            axes[0].set_title(f"{k} — pondéré vs non pondéré (ρ = {rho:.2f})")
            tab = self.m6[k][["part_variance_pondere_%", "part_variance_non_pondere_%"]].fillna(0)
            yy, h = np.arange(len(tab)), .4
            axes[1].barh(yy - h / 2, tab.iloc[:, 0], height=h, label="pondéré", color=self.colors[k])
            axes[1].barh(yy + h / 2, tab.iloc[:, 1], height=h, label="poids égaux", color="grey")
            axes[1].set_yticks(yy, tab.index)
            axes[1].invert_yaxis()
            axes[1].axvline(0, color="k", lw=.8)
            axes[1].set_title("Part de variance expliquée")
            axes[1].set_xlabel("%")
            axes[1].legend()
            axes[1].grid(axis="x", alpha=.3)
            self._save(fig, f"6_pondere_vs_non_pondere_{k}.png")
        self.tables["pondere_vs_egal"] = self.m6
        return self.m6

    # --- 8. classe socle (vélo) -------------------------------------------------------
    def socle(self) -> dict:
        """Classe socle de 3_1 : composition, distribution et seuil, variance, lien avec l'indice hiérarchisé,
        corrélations. Suppose socle_agg = "mean" dans 3_1 (sinon la reconstruction n'est plus exacte)."""
        self.m8 = {}
        T = self.socle_threshold
        agg = self.step3_params.get("socle_agg", "mean")
        if agg != "mean":
            print(f"socle_agg = {agg!r} dans 3_1 : la reconstruction de classe_socle n'est pas exacte")
        hier_col = self.hier_col
        for k, d in self.data.items():
            df, w = d["df"], d["weights"]
            unit = d["unit"]
            if "socle" not in w.columns:
                print(f"[{k}] pas de colonne socle dans l'Excel : section ignorée")
                continue
            is_socle = attributs_info.is_true(w["socle"])
            ws = w.loc[is_socle & (w["poids_index"] > 0), "poids_index"]
            ws = ws.loc[self.class_order(ws.index)]
            if not len(ws):
                print(f"[{k}] aucun attribut socle avec un poids > 0 : section ignorée")
                continue
            cb = weighted_contrib(df[ws.index], ws)
            F_hat = cb.sum(axis=1, min_count=1)
            has_F = "classe_socle" in df
            F = df["classe_socle"] if has_F else F_hat
            alpha, beta = calibrate(F, F_hat) if has_F else (0.0, 1.0)

            compo = pd.DataFrame({"classe_origine": w.loc[ws.index, "Class"], d["index_weight"]: ws,
                                  "poids_dans_socle_%": ws / ws.sum() * 100})
            print(f"[{k}] classe socle : {len(ws)} attributs ({', '.join(dict.fromkeys(compo['classe_origine']))})")
            if has_F:
                fid_s = fidelity(F, F_hat, alpha, beta)
                print(f"   fidélité de la reconstruction : R² = {fid_s['R2_calibre']:.4f}, "
                      f"MAE brute = {fid_s['MAE_brut (sans calibration)']:.4f}")
            above = F >= T
            share_above = above[F.notna()].mean() * 100

            series = {"classe_socle": F,
                      **{f"Classe_{c}": df[d["class_cols"][c]] for c in SOCLE_COMPARE_CLASSES if c in d["class_cols"]},
                      self.index_col: df[self.index_col]}
            if hier_col in df:
                series[hier_col] = df[hier_col]
            dist = pd.DataFrame({n: _stats_row(s) for n, s in series.items()}).T

            fig, axes = plt.subplots(2, 2, figsize=(16, 11))
            ax = axes[0, 0]
            ax.hist(F.dropna(), bins=80, color=self.colors[k], alpha=.8)
            ax.axvline(T, color="#c0392b", lw=2, label=f"seuil T = {T} ({share_above:.1f} % des {unit} au-dessus)")
            for v, ls, lbl in [(F.mean(), "-", "moyenne"), (F.median(), "--", "médiane")]:
                ax.axvline(v, color="k", ls=ls, lw=1.2, label=f"{lbl} = {v:.3f}")
            ax.set_title(f"{k} — distribution de classe_socle ({int(F.notna().sum()):,} {unit})")
            ax.set_xlabel("classe_socle")
            ax.set_ylabel(f"nombre de {unit}")
            ax.legend(fontsize=8)
            ax.grid(alpha=.3)

            ax = axes[0, 1]
            bins = np.linspace(0, 1, 81)
            for (n, s), col in zip(series.items(), [self.colors[k], "#e67e22", "#8e44ad", "grey", "#16a085"]):
                ax.hist(s.dropna(), bins=bins, histtype="step", lw=2 if n == "classe_socle" else 1.3,
                        density=True, label=n, color=col)
            ax.axvline(T, color="#c0392b", lw=1, ls=":")
            ax.set_title("Comparaison des distributions (densité)")
            ax.set_xlabel("score")
            ax.legend(fontsize=8)
            ax.grid(alpha=.3)

            var_F = variance_decomp(cb, F, alpha, beta)
            nom = compo["poids_dans_socle_%"]
            v_attr = var_F.drop("(résidu)")
            ax = axes[1, 0]
            yy, h = np.arange(len(v_attr)), .4
            ax.barh(yy - h / 2, nom.reindex(v_attr.index), height=h, color="lightgrey", label="poids nominal")
            ax.barh(yy + h / 2, v_attr, height=h, color=self.colors[k], label="part de variance")
            ax.set_yticks(yy, [f"{a}  [{compo.loc[a, 'classe_origine'][:5]}]" for a in v_attr.index])
            ax.invert_yaxis()
            ax.axvline(0, color="k", lw=.8)
            ax.set_xlabel("%")
            ax.legend()
            ax.grid(axis="x", alpha=.3)
            ax.set_title(f"classe_socle — poids nominal vs part de variance (résidu {var_F['(résidu)']:.1f} %)")

            ax = axes[1, 1]
            if hier_col in df:
                _m = F.notna() & df[hier_col].notna()
                rho = stats.spearmanr(F[_m], df.loc[_m, hier_col]).statistic
                hb = ax.hexbin(F[_m], df.loc[_m, hier_col], gridsize=60, bins="log", cmap="Blues", mincnt=1)
                fig.colorbar(hb, ax=ax, label=f"nombre de {unit} (log)")
                ax.axvline(T, color="#c0392b", lw=1.2, ls="--", label="seuil T")
                ax.plot([0, 1], [0, 1], color="k", lw=.8, ls=":", label="y = x (pas de bonus)")
                ax.set_xlabel("classe_socle")
                ax.set_ylabel(hier_col)
                ax.legend(fontsize=8)
                ax.set_title(f"classe_socle vs {hier_col} (Spearman ρ = {rho:.2f})")
            else:
                ax.set_visible(False)
            self._save(fig, f"8_socle_{k}.png")

            var_tab = pd.DataFrame({"classe_origine": compo["classe_origine"], "poids_nominal_%": nom,
                                    "part_variance_%": v_attr,
                                    "%NaN": df[ws.index].isna().mean() * 100,
                                    "%zero": (df[ws.index] == 0).where(df[ws.index].notna()).mean() * 100})
            part_cls = var_tab.groupby("classe_origine")[["poids_nominal_%", "part_variance_%"]].sum()
            seuil = pd.DataFrame({"seuil_T": [T], f"%_{unit}_au_dessus": [share_above],
                                  "classe_socle_moyenne": [F.mean()], "classe_socle_mediane": [F.median()]})
            corr_cols = list(ws.index) + ["classe_socle"] + ([hier_col] if hier_col in df else [])
            corr_df = pd.concat([df[ws.index], F.rename("classe_socle")]
                                + ([df[hier_col]] if hier_col in df else []), axis=1)[corr_cols]
            corr_s = corr_df.corr(method="spearman")
            fig, ax = plt.subplots(figsize=(1.1 * len(corr_s) + 3, 0.9 * len(corr_s) + 2))
            im = plot_matrix(ax, corr_s, f"{k} — corrélations de Spearman (classe socle)", fmt="{:.2f}")
            im.set_clim(-1, 1)
            fig.colorbar(im, ax=ax, shrink=.8)
            self._save(fig, f"8_socle_correlations_{k}.png")
            self.m8[k] = {"composition": compo, "distribution": dist, "variance": var_tab, "par_classe": part_cls,
                          "seuil": seuil, "correlations": corr_s}
        self.tables["socle"] = self.m8
        return self.m8

    # --- synthèse et export ---------------------------------------------------------------
    def synthesis(self) -> pd.DataFrame:
        """Par couche et par attribut : métriques dans l'indice et alertes automatiques."""
        synth = {}
        for k, d in self.data.items():
            s = pd.concat([
                self.desc[k][["classe", "poids_classe", "%zero", "%one", "P5-P95"]],
                self.m2_index[k][["poids_nominal_%", "part_%"]].rename(columns={"part_%": "part_score_moy_%"}),
                self.m3_index[k][["part_variance_%", "poids_effectif_OLS_%"]].drop(index="(résidu)", errors="ignore"),
                self.m4_index[k][["part_deficit_%", "part_deficit_Q1_%"]],
                self.m5[k][[self.index_col]].rename(columns={self.index_col: "spearman_index"}),
            ], axis=1)
            s["poids_nominal_%"] = s["poids_nominal_%"].fillna(0)
            s["alertes"] = s.apply(_alerts, axis=1)
            synth[k] = s.loc[self.class_order(s.index)]
        self.synth = synth
        out = pd.concat(synth, axis=1)
        self.tables["synthese"] = self.synth_cmp = out
        for k, s in synth.items():
            flagged = s[s["alertes"] != ""]
            print(f"\n[{k}] {len(flagged)} attribut(s) avec alerte :")
            for a, r in flagged.iterrows():
                print(f"  - {a:30s} ({r['classe']}) : {r['alertes']}")
        return out

    def export(self) -> Path:
        """analyse_poids_{network}.xlsx : synthèse, fidélité, classes -> indice, pondéré vs égal,
        socle, un onglet par classe, covariances."""
        xlsx_out = self.out_dir / f"analyse_poids_{self.network}.xlsx"
        with pd.ExcelWriter(xlsx_out) as xw:
            self.synth_cmp.to_excel(xw, sheet_name="synthese_index")
            self.tables["fidelite"].to_excel(xw, sheet_name="fidelite_reconstruction")
            self.m3_classes_to_index.to_excel(xw, sheet_name="classes_vers_index")
            for k, t in getattr(self, "m6", {}).items():
                t.to_excel(xw, sheet_name=f"pondere_vs_egal_{k}"[:31])
            for k, t in getattr(self, "m8", {}).items():
                sh, r0 = f"socle_{k}"[:31], 0
                for name in ["composition", "seuil", "distribution", "variance", "par_classe", "correlations"]:
                    pd.DataFrame([[name]]).to_excel(xw, sheet_name=sh, startrow=r0, header=False, index=False)
                    t[name].to_excel(xw, sheet_name=sh, startrow=r0 + 1)
                    r0 += len(t[name]) + 4
            for c in self.classes:
                pd.concat({"contrib": self.m2_class[c], "variance": self.m3_class[c], "deficit": self.m4_class[c]},
                          axis=1).to_excel(xw, sheet_name=c[:31])
                for k, r in self.cov_results.get(c, {}).items():
                    sh = f"cov_{c[:10]}_{k}"[:31]
                    r["table"].to_excel(xw, sheet_name=sh)
                    r["M"].to_excel(xw, sheet_name=sh, startrow=len(r["table"]) + 3)
                    r["cov"].to_excel(xw, sheet_name=sh, startrow=2 * len(r["table"]) + 6)
        print("Exporté :", xlsx_out)
        return xlsx_out

    def run_all(self, socle: bool | None = None) -> "WeightAnalysis":
        """Toutes les sections dans l'ordre, puis l'export. socle : par défaut seulement pour le vélo."""
        self.weights_table()
        self.orientation_check()
        self.one_level_attributes()
        self.reconstruction()
        self.ols_diagnostic()
        self.distribution()
        self.contributions()
        self.variance()
        self.covariances()
        self.classes_to_index()
        self.deficit()
        self.spearman()
        self.weighted_vs_unweighted()
        if socle if socle is not None else self.network == "bike":
            self.socle()
        self.synthesis()
        self.export()
        return self


def analyse_weights(run, layers=None, *, socle_threshold=None, socle=None) -> WeightAnalysis:
    """4_1 complet : layers = liste de clés de default_layers (ou dict de couches), None = défaut du réseau."""
    if layers is None or not isinstance(layers, dict):
        layers = default_layers(run, layers)
    return WeightAnalysis(run, layers, socle_threshold=socle_threshold).run_all(socle=socle)
