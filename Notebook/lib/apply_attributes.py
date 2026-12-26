# apply_attributes.py
"""Application des attributs aux segments (notebooks 2_2_walk et 2_2_bike).

    from lib.apply_attributes import apply_all
    features = apply_all(run)

1. Pour chaque ligne de l'Excel traitée en 2_2 (include_in_index ou compute_step2 vrai) et
   how ≠ derived : lit la couche préparée par 1_1 (step-1/attributs/<attribut>.parquet),
   applique filter_column / filter_values, puis la méthode `how` (feature_to_network,
   feature_rectangle, edge_join). Colonne <attribut>_<buffer_size> dans les segments.
2. Attributs dérivés (how = derived : traversées, coupure), calculés sur ces colonnes par
   derive() du module de l'attribut (lib/attributes/, dossiers du territoire).
3. Export step-2/step2_features (parquet, et gpkg si WRITE_GPKG).

Aucune préparation de données ici : tout est fait en 1_1 (prepare_attributes.prepare_all).
"""
from __future__ import annotations

import time

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from config import EXPORT_CRS, OPERATION_CRS
from lib import attributs_info

# =============================================================================
# Paramètres
# =============================================================================
BUFFER_RESOLUTION = 2
ROUND_DECIMALS = 3                  # arrondi de tous les floats
MIN_VALID_SHARE = 0.5               # weighted_length : part minimale couverte, sinon NaN
RECT_MAX_ANGLE_DEG = 45             # rectangle_weighted_mean : lignes plus obliques écartées (None = pas de filtre)
RECT_MIN_COVERED_SHARE = 0.0        # rectangle_weighted_mean : part couverte minimale, sinon NaN (0 = désactivé)
NAN_KEEPING_HOWS = ("weighted_length", "rectangle_weighted_mean")   # NaN gardés + colonne _valid_share
# Moyennes sans donnée dans le buffer, edge_join sans valeur en 1_1 : NaN (traité en 3_1 par
# missing_value_strategy).
# Les autres how à buffer (count, presence, sum, max, area_ratio...) donnent 0 : rien à proximité.
NAN_IF_NO_DATA_HOWS = ("mean", "raster", "edge_join")
EDGE_JOIN_KEYS = ["u", "v", "key"]
FEATURES_STEM = "step2_features"
WRITE_GPKG = True


# =============================================================================
# Méthodes how
# =============================================================================
def _num(value, default=np.nan) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return default if np.isnan(v) else v


def apply_how(segments: gpd.GeoDataFrame, layer: gpd.GeoDataFrame, row, run, *,
              segment_edge_keys: pd.DataFrame | None = None) -> pd.DataFrame:
    """Valeurs d'un attribut par segment (colonnes segment_id, <attribut>[, <attribut>_valid_share])."""
    from lib.feature_rectangle import extract_rectangle_weighted_mean
    from lib.feature_to_network import extract_buffer_feature, extract_length_weighted_feature

    name = row["attribute"]
    how = str(row[run.col("how")]).strip()
    value_column = row.get(run.col("value_column"))
    value_column = None if value_column is None or pd.isna(value_column) else str(value_column)
    buffer_size = _num(row[run.col("buffer_size")], 0.0 if how in ("weighted_length", "edge_join") else np.nan)
    geometry_type = str(row[run.col("geometry_type")]).lower().strip()
    rectangle_extend = _num(row.get(run.col("extend_m")), 0.0)
    seg = segments.reset_index(drop=True)

    if how == "weighted_length":
        return extract_length_weighted_feature(
            segments_gdf=seg, cells_gdf=layer, feature_name=name, value_column=value_column,
            min_valid_share=MIN_VALID_SHARE, crs_meter_epsg=OPERATION_CRS)
    if how == "edge_join":
        join_keys = ["segment_id"] if "segment_id" in layer.columns else EDGE_JOIN_KEYS
        if join_keys == EDGE_JOIN_KEYS and segment_edge_keys is None:
            raise KeyError(f"edge_join : colonnes {EDGE_JOIN_KEYS} absentes de step1_all_segments")
        missing = [k for k in join_keys if k not in layer.columns]
        if missing or not value_column:
            raise KeyError(f"edge_join : couche {name} sans {missing or 'value_column'}")
        vals = layer[join_keys + [value_column]].copy()
        vals[value_column] = pd.to_numeric(vals[value_column], errors="coerce")
        n_dup = int(vals.duplicated(join_keys).sum())
        if n_dup:
            print(f"  {n_dup:,} doublons sur {join_keys} : valeur max gardée")
        vals = vals.groupby(join_keys, as_index=False)[value_column].max()
        base = seg[["segment_id"]] if join_keys == ["segment_id"] else segment_edge_keys
        out = base.merge(vals, on=join_keys, how="left")[["segment_id", value_column]] \
                  .rename(columns={value_column: name})
        n_miss = int(out[name].isna().sum())
        if n_miss:
            print(f"  {n_miss:,} segments sans valeur -> NaN")
        return out
    if how == "rectangle_weighted_mean":
        return extract_rectangle_weighted_mean(
            segments_gdf=seg, lines_gdf=layer, feature_name=name, value_column=value_column,
            half_width=buffer_size, max_angle_deg=RECT_MAX_ANGLE_DEG,
            min_covered_share=RECT_MIN_COVERED_SHARE, crs_meter_epsg=OPERATION_CRS)
    return extract_buffer_feature(
        segments_gdf=seg, feature_gdf=layer, feature_name=name, geom_kind=geometry_type, how=how,
        buffer_radius=buffer_size, value_column=value_column, crs_meter_epsg=OPERATION_CRS,
        predicate=row.get("predicate", None), feature_query=None, segment_length_col="length",
        zero_for_missing=how not in NAN_IF_NO_DATA_HOWS, raster_stats=row.get("raster_stats", "mean"),
        buffer_resolution=BUFFER_RESOLUTION, rectangle_extend=rectangle_extend)


def filtered_layer(layer: gpd.GeoDataFrame, row) -> gpd.GeoDataFrame:
    """filter_column / filter_values de l'Excel, géométries vides retirées, géométries réparées."""
    from lib.feature_query import make_feature_query
    expr = make_feature_query(row.get("filter_column"), row.get("filter_values"))
    if expr:
        layer = layer.query(expr)
    layer = layer[layer.geometry.notna() & ~layer.geometry.is_empty].copy()
    if not layer.geometry.is_valid.all():
        layer["geometry"] = shapely.make_valid(layer.geometry.values)
    return layer


# =============================================================================
# Orchestrateur
# =============================================================================
def load_segments_for_step2(run):
    """Segments (segment_id, geometry, length) indexés par segment_id, et table segment -> u, v, key."""
    from lib.network_segment import load_segments
    seg = load_segments(run)
    keys = (seg[["segment_id"] + EDGE_JOIN_KEYS].drop_duplicates("segment_id")
            if all(k in seg.columns for k in EDGE_JOIN_KEYS) else None)
    seg = seg[["segment_id", "geometry", "length"]].drop_duplicates("segment_id")
    return seg.set_index("segment_id", drop=False), keys


def apply_all(run, only=None) -> gpd.GeoDataFrame:
    """Colonnes de tous les attributs sur les segments, puis attributs dérivés ; export step-2."""
    from lib.prepare_attributes import check_modules, load_attribute

    info = attributs_info.load(run)
    rows = attributs_info.rows_for_step2(info)
    how = rows[run.col("how")].astype(str).str.strip()
    plain, derived = rows[how.ne("derived")], rows[how.eq("derived")]
    if only is not None:
        only = [only] if isinstance(only, str) else list(only)
        plain, derived = plain[plain["attribute"].isin(only)], derived[derived["attribute"].isin(only)]

    check_modules(list(derived["attribute"]), run)

    segments, edge_keys = load_segments_for_step2(run)
    print(f"{run.network} : {len(segments):,} segments · {len(plain)} attributs · {len(derived)} dérivés\n")
    report = []
    for _, row in plain.iterrows():
        name, t0 = row["attribute"], time.perf_counter()
        try:
            layer = filtered_layer(load_attribute(run, name), row)
            values = apply_how(segments, layer, row, run, segment_edge_keys=edge_keys)
        except Exception as e:   # noqa: BLE001 — noté, les autres continuent
            print(f"⚠️ {name} : {e}")
            report.append({"attribut": name, "statut": f"erreur : {e}"})
            continue
        colname = attributs_info.colname(info, name, run)
        _store(segments, values, name, colname, str(row[run.col("how")]).strip())
        report.append({"attribut": name, "colonne": colname, "statut": "ok", "objets": len(layer),
                       "segments > 0": int((segments[colname].fillna(0) > 0).sum()),
                       "durée s": round(time.perf_counter() - t0, 1)})
        print(f"{name} -> {colname} ({report[-1]['durée s']} s)")

    features = segments.reset_index(drop=True)
    features = apply_derived(run, features, info, derived, report)
    features = round_floats(features.to_crs(EXPORT_CRS))
    export_features(run, features)
    print(pd.DataFrame(report).to_string(index=False))
    return features


def _store(segments, values, name, colname, how) -> None:
    if values.duplicated("segment_id").any():
        print(f"  ⚠️ {name} : segment_id en double, premier gardé")
        values = values.drop_duplicates("segment_id", keep="first")
    values = values.set_index("segment_id")
    keep_nan = how in NAN_KEEPING_HOWS
    if colname not in segments.columns:
        segments[colname] = np.nan if keep_nan or how in NAN_IF_NO_DATA_HOWS else 0.0
    share_col = f"{colname}_valid_share"
    if keep_nan and share_col not in segments.columns:
        segments[share_col] = np.nan
    ix = segments.index.intersection(values.index)
    segments.loc[ix, colname] = np.around(values.loc[ix, name].to_numpy(dtype="float64"), ROUND_DECIMALS)
    if keep_nan:
        shares = values.loc[ix, f"{name}_valid_share"].to_numpy(dtype="float64")
        segments.loc[ix, share_col] = np.around(shares, ROUND_DECIMALS)


def segment_speed(run) -> pd.Series:
    """Vitesse (km/h) par segment_id, depuis step-1/vitesse_edges (via edge_id)."""
    from lib.network_segment import SEGMENTS_STEM
    from lib.speed import load_speed
    seg = pd.read_parquet(run.step_dir(1, create=False) / f"{SEGMENTS_STEM}.parquet",
                          columns=["segment_id", "edge_id"]).drop_duplicates("segment_id")
    return seg.merge(load_speed(run), on="edge_id", how="left").set_index("segment_id")["speed_kph"]


def apply_derived(run, features, info, derived_rows, report):
    from lib.prepare_attributes import attribute_module
    if derived_rows.empty:
        return features
    speed = segment_speed(run)
    colname = lambda attr: attributs_info.colname(info, attr, run)   # noqa: E731
    for _, row in derived_rows.iterrows():
        name = row["attribute"]
        mod = attribute_module(name, run)
        func = getattr(mod, "derive", None)
        if func is None:
            print(f"⚠️ {name} : pas de derive() dans {mod.__name__}, ignoré")
            continue
        ctx = {"colname": colname, "segment_speed": speed, "out_name": colname(name), "row": row, "run": run}
        try:
            new_cols = func(features, ctx)
        except Exception as e:   # noqa: BLE001
            print(f"⚠️ {name} : {e}")
            report.append({"attribut": name, "statut": f"erreur : {e}"})
            continue
        features = features.drop(columns=[c for c in new_cols.columns if c in features.columns]).join(new_cols)
        report.append({"attribut": name, "colonne": ctx["out_name"], "statut": "ok (dérivé)"})
        print(f"{name} (dérivé) -> {ctx['out_name']}")
    return features


def round_floats(df):
    cols = df.select_dtypes(include=["float"]).columns
    df[cols] = df[cols].astype("float64").round(ROUND_DECIMALS)
    return df


def export_features(run, features) -> None:
    out = run.step_dir(2) / f"{FEATURES_STEM}.parquet"
    features.to_parquet(out, index=False)
    if WRITE_GPKG:
        features.to_file(run.step_dir(2) / f"{FEATURES_STEM}.gpkg", driver="GPKG")
    print(f"\n{FEATURES_STEM} : {len(features):,} segments, {features.shape[1]} colonnes -> {run.step_dir(2)}")


def load_features(run) -> gpd.GeoDataFrame:
    return gpd.read_parquet(run.step_dir(2, create=False) / f"{FEATURES_STEM}.parquet")


# =============================================================================
# Contrôles
# =============================================================================
def coupure_summary(features, run, info=None) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    """Coupures (vélo) : segments et km par nombre de coupures, puis par classe du cycliste."""
    info = attributs_info.load(run) if info is None else info
    if "coupure" not in set(info["attribute"]):
        return None
    cp = attributs_info.colname(info, "coupure", run)
    if cp not in features.columns:
        print(f"{cp} absent de step2_features")
        return None
    km = (features["length"] if "length" in features.columns
          else features.geometry.to_crs(OPERATION_CRS).length) / 1000
    total = km.sum()

    def _row(mask):
        return {"segments": int(mask.sum()), "% segments": mask.mean() * 100,
                "km": km[mask].sum(), "% km": km[mask].sum() / total * 100}

    n = features[f"{cp}_n"]
    n_ec = features[f"{cp}_n_ecart"] if f"{cp}_n_ecart" in features.columns else n
    bins = {"0": n == 0, "1": n == 1, "2": n == 2, "3": n == 3, "4 et plus": n >= 4}
    tab_n = pd.DataFrame({k: _row(m) for k, m in bins.items()}).T
    cls = features[f"{cp}_classe_cycliste"]
    labels = {1: "1 primaire", 2: "2 secondaire", 3: "3 tertiaire", 4: "4 hors hiérarchie"}
    tab_c = pd.DataFrame({labels[k]: _row(cls == k) for k in labels}).T
    tab_c["% avec croisement"] = [((n > 0) & (cls == k)).sum() / max((cls == k).sum(), 1) * 100 for k in labels]
    tab_c["% coupés par plus intense"] = [((n_ec > 0) & (cls == k)).sum() / max((cls == k).sum(), 1) * 100
                                          for k in labels]
    print(f"Giratoire à proximité (coupure = NaN) : {int(features[cp].isna().sum()):,} segments ; "
          f"coupés par une route plus intense : {int((n_ec > 0).sum()):,} ({(n_ec > 0).mean():.1%})")
    return tab_n.round(2), tab_c.round(2)


def traversees_check(features, run, info=None) -> pd.DataFrame | None:
    """Compare les colonnes traversées de step2_features au contrôle de tools/control_traversees.py."""
    from lib.prepare_attributes import attribute_module
    info = attributs_info.load(run) if info is None else info
    path = run.output_dir / "traversees_control" / "traversees_control_segments.parquet"
    if not path.exists():
        print(f"Contrôle absent ({path}) : lancer tools/control_traversees.py")
        return None
    ctrl = pd.read_parquet(path)
    mod = attribute_module("traversees", run)
    pairs = [(mod.COUNT_COL, "n_traversees"), (mod.SIGNAL_COUNT_COL, "n_traversees_feux"),
             (attributs_info.colname(info, "traversees", run), "traversees")]
    cmp = features[["segment_id"] + [a for a, _ in pairs]].merge(
        ctrl[["segment_id"] + [b for _, b in pairs]], on="segment_id", how="inner")
    rows = []
    for a, b in pairs:
        x, y = cmp[a], cmp[b]
        rows.append({"colonne": a, "NaN différents": int((x.isna() != y.isna()).sum()),
                     "écarts > 0,001": int(((x - y).abs() > 1e-3).sum())})
    return pd.DataFrame(rows)
