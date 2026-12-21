import os
import xml.etree.ElementTree as ET

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import networkx as nx
from shapely.geometry import LineString, MultiLineString
from shapely.ops import linemerge
import shapely
from shapely import STRtree
import scipy.sparse as sp
from scipy.sparse.linalg import spsolve
from scipy.sparse.csgraph import connected_components

# Paramètres (valeurs utilisées en 1_1)
SMOOTH_SIGMA = 1.0              # lissage gaussien de la pente sur le voisinage topologique
SMOOTH_HOPS = 2                 # voisins topologiques pris dans le lissage de la pente
# Correction des ponts et tunnels (altitude interpolée au lieu du MNT), par réseau
CORRECT_STRUCTURES = {"bike": True, "walk": False}
STRUCTURES_CACHE = "osm_ouvrages_ponts_tunnels.parquet"   # dans run.cache_dir, partagé avec la coupure
STRUCTURE_BUFFER_M = 1.5        # distance max nœud -> pont / tunnel OSM
STRUCTURE_MAX_ANGLE_DEG = 15.0  # angle max entre l'arête et l'ouvrage
STRUCTURE_TANGENT_M = 2.0       # longueur de la tangente pour mesurer l'angle
# Valeurs de bridge=* / tunnel=* exclues : ouvrages au niveau du sol, où le MNT est déjà juste
BRIDGE_EXCLUDE = {"no", "boardwalk", "low_water_crossing"}
TUNNEL_EXCLUDE = {"no", "building_passage", "culvert", "avalanche_protector", "covered", "colonnade"}


def _as_linestring(geom):
    if geom is None or geom.is_empty:
        return None
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString):
        merged = linemerge(geom)
        if isinstance(merged, LineString):
            return merged
        if isinstance(merged, MultiLineString) and len(merged.geoms) > 0:
            return max(merged.geoms, key=lambda part: part.length)
    return None


def _endpoint_coords(geom):
    line = _as_linestring(geom)
    if line is None:
        return (np.nan, np.nan), (np.nan, np.nan)
    coords = list(line.coords)
    if len(coords) < 2:
        return (np.nan, np.nan), (np.nan, np.nan)
    start_xy = coords[0][:2]
    end_xy = coords[-1][:2]
    return start_xy, end_xy


def _sample_band(src, coords):
    sampled = list(src.sample(coords, indexes=1, masked=True))
    values = np.empty(len(sampled), dtype="float64")
    values.fill(np.nan)

    for index, value in enumerate(sampled):
        scalar = value[0]
        if np.ma.is_masked(scalar):
            continue
        values[index] = float(scalar)

    nodata = src.nodata
    if nodata is not None:
        values[np.isclose(values, nodata)] = np.nan

    return values


def _endpoint_node_ids(geom, precision: int = 3):
    start_xy, end_xy = _endpoint_coords(geom)

    def _node_id(xy):
        x, y = xy
        if np.isnan(x) or np.isnan(y):
            return None
        return (round(float(x), precision), round(float(y), precision))

    return _node_id(start_xy), _node_id(end_xy)


def _gaussian_topology_smoothing(values: pd.Series, segment_nodes: pd.DataFrame, sigma: float, hops: int) -> pd.Series:
    graph = nx.Graph()

    for row in segment_nodes.itertuples(index=False):
        graph.add_node(row.segment_id)

    node_to_segments: dict[tuple[float, float], list[str]] = {}
    for row in segment_nodes.itertuples(index=False):
        for node in (row.u, row.v):
            if node is None:
                continue
            node_to_segments.setdefault(node, []).append(row.segment_id)

    for segment_ids in node_to_segments.values():
        if len(segment_ids) < 2:
            continue
        for index, segment_id in enumerate(segment_ids):
            for other_segment_id in segment_ids[index + 1:]:
                graph.add_edge(segment_id, other_segment_id)

    smooth_values = pd.Series(index=values.index, dtype="float64")
    min_weight = np.exp(-(hops ** 2) / (2.0 * sigma ** 2)) if hops > 0 else 1.0

    for segment_id in values.index:
        if pd.isna(values.loc[segment_id]):
            smooth_values.loc[segment_id] = np.nan
            continue

        lengths = nx.single_source_shortest_path_length(graph, segment_id, cutoff=hops)
        weights = []
        neighbor_values = []

        for neighbor_id, distance in lengths.items():
            neighbor_value = values.loc[neighbor_id]
            if pd.isna(neighbor_value):
                continue
            weight = np.exp(-((distance ** 2) / (2.0 * sigma ** 2)))
            if weight < min_weight:
                continue
            weights.append(weight)
            neighbor_values.append(float(neighbor_value))

        if not weights:
            smooth_values.loc[segment_id] = values.loc[segment_id]
            continue

        smooth_values.loc[segment_id] = np.average(neighbor_values, weights=weights)

    return smooth_values


# ---------------------------------------------------------------------------
# Ouvrages d'art (ponts, tunnels)
# Un MNT « terrain nu » ne contient ni tablier ni tunnel : au milieu d'un pont il
# donne l'eau ou le fond du vallon, au-dessus d'un tunnel la surface de la colline.
# On remplace l'altitude MNT des nœuds situés sur un ouvrage par une interpolation
# harmonique (pondérée par l'inverse des longueurs) entre les nœuds hors ouvrage
# voisins (« ancres »). Sur une chaîne simple, c'est exactement une interpolation
# linéaire selon la longueur cumulée entre les deux culées / portails.
# ---------------------------------------------------------------------------

def _structure_kind(tags: dict):
    """'pont', 'tunnel' ou None pour un way OSM (seulement les highway=*)."""
    if "highway" not in tags:
        return None
    bridge = tags.get("bridge")
    tunnel = tags.get("tunnel")
    if bridge is not None and bridge not in BRIDGE_EXCLUDE:
        return "pont"
    if tunnel is not None and tunnel not in TUNNEL_EXCLUDE:
        return "tunnel"
    return None


def load_osm_structures(osm_path: str, cache_path: str | None = None, *, force: bool = False,
                        verbose: bool = True) -> gpd.GeoDataFrame:
    """
    Extrait du fichier .osm (XML) les ways highway=* portant bridge=* ou tunnel=*.
    Deux passes en streaming (ways puis nœuds) pour tenir en mémoire.
    Résultat mis en cache (parquet) si cache_path est donné.
    Colonnes : osm_id, ouvrage ('pont'|'tunnel'), valeur (tag), highway, layer, name, geometry (EPSG:4326).
    """
    if cache_path is not None and not force and os.path.exists(cache_path):
        gdf = gpd.read_parquet(cache_path)
        if verbose:
            print(f"Ouvrages OSM lus depuis le cache : {cache_path} ({len(gdf):,} ways)")
        return gdf

    # Passe 1 : ways ponts / tunnels et liste des nœuds nécessaires
    ways, needed = [], set()
    context = ET.iterparse(osm_path, events=("start", "end"))
    _, root = next(context)
    for event, elem in context:
        if event != "end":
            continue
        if elem.tag == "way":
            tags = {t.get("k"): t.get("v") for t in elem.findall("tag")}
            kind = _structure_kind(tags)
            if kind is not None:
                refs = [int(nd.get("ref")) for nd in elem.findall("nd")]
                if len(refs) >= 2:
                    ways.append((int(elem.get("id")), kind,
                                 tags.get("bridge") if kind == "pont" else tags.get("tunnel"),
                                 tags.get("highway"), tags.get("layer"), tags.get("name"), refs))
                    needed.update(refs)
            root.clear()
        elif elem.tag in ("node", "relation"):
            root.clear()

    # Passe 2 : coordonnées des nœuds utiles (les nœuds précèdent les ways dans un .osm)
    coords = {}
    context = ET.iterparse(osm_path, events=("start", "end"))
    _, root = next(context)
    for event, elem in context:
        if event == "start":
            if elem.tag == "way":
                break
            continue
        if elem.tag == "node":
            node_id = int(elem.get("id"))
            if node_id in needed:
                coords[node_id] = (float(elem.get("lon")), float(elem.get("lat")))
            root.clear()

    records, geoms = [], []
    for osm_id, kind, value, highway, layer, name, refs in ways:
        pts = [coords[r] for r in refs if r in coords]
        if len(pts) < 2:
            continue
        records.append({"osm_id": osm_id, "ouvrage": kind, "valeur": value,
                        "highway": highway, "layer": layer, "name": name})
        geoms.append(LineString(pts))
    cols = ["osm_id", "ouvrage", "valeur", "highway", "layer", "name"]
    gdf = gpd.GeoDataFrame(pd.DataFrame(records, columns=cols), geometry=geoms, crs="EPSG:4326")

    if verbose:
        print(f"Ouvrages OSM extraits : {len(gdf):,} ways "
              f"({gdf['ouvrage'].value_counts().to_dict()})")
    if cache_path is not None:
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        gdf.to_parquet(cache_path)
        if verbose:
            print(f"Cache écrit : {cache_path}")
    return gdf


def _flag_nodes_on_structures(node_xy: np.ndarray, structures_metric: gpd.GeoDataFrame,
                              buffer_m: float, seg_geoms=None, ui=None, vi=None,
                              max_angle_deg: float = STRUCTURE_MAX_ANGLE_DEG, tangent_m: float = STRUCTURE_TANGENT_M) -> np.ndarray:
    """
    Pour chaque nœud : 'pont', 'tunnel' ou None.
    Un nœud est sur un ouvrage si (1) il est à moins de buffer_m du way OSM de l'ouvrage
    et (2) au moins un des segments qui le touchent part dans la direction de l'ouvrage
    (angle <= max_angle_deg). Le test (2) écarte les nœuds d'une route qui passe SOUS
    un pont (ou au-dessus d'un tunnel) : vus en plan ils sont sur l'ouvrage, mais leur
    altitude MNT est juste. Sans segments fournis, seul le test (1) est appliqué.
    """
    node_kind = np.full(len(node_xy), None, dtype=object)
    if len(node_xy) == 0 or len(structures_metric) == 0:
        return node_kind
    struct_geoms = structures_metric.geometry.values
    struct_kind = structures_metric["ouvrage"].to_numpy()
    tree = STRtree(struct_geoms)
    pts = shapely.points(node_xy)
    pt_idx, geom_idx = tree.query(pts, predicate="dwithin", distance=buffer_m)

    if seg_geoms is not None and len(pt_idx):
        # Incidences nœud -> (segment, extrémité) ; extrémité 0 = début, 1 = fin
        inc = pd.concat([
            pd.DataFrame({"node": ui, "seg": np.arange(len(ui)), "end": 0}),
            pd.DataFrame({"node": vi, "seg": np.arange(len(vi)), "end": 1}),
        ])
        inc = inc[inc["node"] >= 0]
        pairs = pd.DataFrame({"node": pt_idx, "geom": geom_idx, "pair": np.arange(len(pt_idx))})
        trip = pairs.merge(inc, on="node", how="inner")
        if len(trip):
            seg_g = np.asarray(seg_geoms)[trip["seg"].to_numpy()]
            seg_len = shapely.length(seg_g)
            step = np.minimum(tangent_m, seg_len)
            at_end = trip["end"].to_numpy() == 1
            # direction du segment au départ du nœud
            p0 = shapely.line_interpolate_point(seg_g, np.where(at_end, seg_len, 0.0))
            p1 = shapely.line_interpolate_point(seg_g, np.where(at_end, seg_len - step, step))
            v_seg = shapely.get_coordinates(p1) - shapely.get_coordinates(p0)
            # tangente de l'ouvrage au droit du nœud
            st_g = struct_geoms[trip["geom"].to_numpy()]
            st_len = shapely.length(st_g)
            proj = shapely.line_locate_point(st_g, pts[trip["node"].to_numpy()])
            q0 = shapely.line_interpolate_point(st_g, np.maximum(proj - tangent_m, 0.0))
            q1 = shapely.line_interpolate_point(st_g, np.minimum(proj + tangent_m, st_len))
            v_st = shapely.get_coordinates(q1) - shapely.get_coordinates(q0)
            norm = np.linalg.norm(v_seg, axis=1) * np.linalg.norm(v_st, axis=1)
            with np.errstate(invalid="ignore", divide="ignore"):
                cos = np.abs((v_seg * v_st).sum(axis=1)) / norm
            parallel = np.nan_to_num(cos, nan=0.0) >= np.cos(np.radians(max_angle_deg))
            ok_pairs = np.unique(trip.loc[parallel, "pair"].to_numpy())
            pt_idx, geom_idx = pt_idx[ok_pairs], geom_idx[ok_pairs]
        else:
            pt_idx, geom_idx = pt_idx[:0], geom_idx[:0]

    kinds = struct_kind[geom_idx]
    for kind in ("tunnel", "pont"):          # pont écrase tunnel si les deux
        node_kind[pt_idx[kinds == kind]] = kind
    return node_kind


def _harmonic_interpolation(node_z: np.ndarray, flagged: np.ndarray, ui: np.ndarray,
                            vi: np.ndarray, lengths_m: np.ndarray):
    """
    Résout, pour les nœuds marqués (inconnus), Σ_j w_ij (z_i - z_j) = 0 avec w_ij = 1 / L_ij,
    les nœuds non marqués ayant une altitude valide étant fixés (ancres).
    Retourne (nouvelles altitudes, statut par nœud : 'mnt' | 'interpole' | 'sans_ancre').
    """
    n = len(node_z)
    new_z = node_z.copy()
    status = np.where(flagged, "sans_ancre", "mnt").astype(object)
    if not flagged.any():
        return new_z, status

    ok = (ui >= 0) & (vi >= 0) & (ui != vi) & np.isfinite(lengths_m) & (lengths_m > 0)
    a, b, w = ui[ok], vi[ok], 1.0 / lengths_m[ok]
    anchor = (~flagged) & np.isfinite(node_z)

    unk = np.flatnonzero(flagged)
    m = len(unk)
    pos = np.full(n, -1)
    pos[unk] = np.arange(m)

    uu = flagged[a] & flagged[b]            # inconnu – inconnu
    ua = flagged[a] & anchor[b]             # inconnu – ancre
    au = anchor[a] & flagged[b]             # ancre – inconnu

    diag = np.zeros(m)
    rhs = np.zeros(m)
    np.add.at(diag, pos[a[uu]], w[uu])
    np.add.at(diag, pos[b[uu]], w[uu])
    np.add.at(diag, pos[a[ua]], w[ua])
    np.add.at(rhs, pos[a[ua]], w[ua] * node_z[b[ua]])
    np.add.at(diag, pos[b[au]], w[au])
    np.add.at(rhs, pos[b[au]], w[au] * node_z[a[au]])

    rows = np.concatenate([pos[a[uu]], pos[b[uu]]])
    cols = np.concatenate([pos[b[uu]], pos[a[uu]]])
    vals = -np.concatenate([w[uu], w[uu]])

    # Composantes connexes d'inconnus : on ne résout que celles reliées à au moins une ancre
    adj = sp.coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(m, m)).tocsr()
    n_comp, labels = connected_components(adj, directed=False)
    touches_anchor = np.zeros(m, dtype=bool)
    touches_anchor[pos[a[ua]]] = True
    touches_anchor[pos[b[au]]] = True
    comp_ok = np.zeros(n_comp, dtype=bool)
    comp_ok[labels[touches_anchor]] = True
    keep = comp_ok[labels]
    if not keep.any():
        return new_z, status

    k_idx = np.flatnonzero(keep)
    kpos = np.full(m, -1)
    kpos[k_idx] = np.arange(len(k_idx))
    sel = keep[rows] & keep[cols]
    A = sp.coo_matrix(
        (np.concatenate([vals[sel], diag[k_idx]]),
         (np.concatenate([kpos[rows[sel]], np.arange(len(k_idx))]),
          np.concatenate([kpos[cols[sel]], np.arange(len(k_idx))]))),
        shape=(len(k_idx), len(k_idx)),
    ).tocsr()
    sol = spsolve(A, rhs[k_idx])
    new_z[unk[k_idx]] = sol
    status[unk[k_idx]] = "interpole"
    return new_z, status


def _correct_structure_elevations(metric_gdf, start_z, end_z, lengths_m, structures, buffer_m=STRUCTURE_BUFFER_M,
                                  verbose=True):
    """Corrige les altitudes d'extrémités des segments situées sur un pont ou dans un tunnel."""
    node_pairs = metric_gdf.geometry.apply(_endpoint_node_ids)
    node_index: dict = {}

    def _idx(node):
        if node is None:
            return -1
        i = node_index.get(node)
        if i is None:
            i = len(node_index)
            node_index[node] = i
        return i

    ui = np.array([_idx(pair[0]) for pair in node_pairs], dtype=np.int64)
    vi = np.array([_idx(pair[1]) for pair in node_pairs], dtype=np.int64)
    n_nodes = len(node_index)
    node_xy = np.array(list(node_index.keys()), dtype="float64").reshape(-1, 2)

    # Altitude MNT par nœud (moyenne des échantillons des segments qui s'y touchent)
    z_sum = np.zeros(n_nodes)
    z_cnt = np.zeros(n_nodes)
    for idx, z in ((ui, start_z), (vi, end_z)):
        ok = (idx >= 0) & np.isfinite(z)
        np.add.at(z_sum, idx[ok], z[ok])
        np.add.at(z_cnt, idx[ok], 1)
    node_z = np.where(z_cnt > 0, z_sum / np.maximum(z_cnt, 1), np.nan)

    structures_metric = structures.to_crs(metric_gdf.crs)
    node_kind = _flag_nodes_on_structures(node_xy, structures_metric, buffer_m,
                                          seg_geoms=metric_gdf.geometry.values, ui=ui, vi=vi)
    flagged = pd.notna(node_kind)

    new_z, status = _harmonic_interpolation(node_z, flagged, ui, vi, np.asarray(lengths_m, dtype="float64"))

    def _back(idx, original):
        out = original.copy()
        ok = idx >= 0
        interp = np.zeros(len(idx), dtype=bool)
        interp[ok] = status[idx[ok]] == "interpole"
        out[interp] = new_z[idx[interp]]
        return out, interp

    start_new, s_int = _back(ui, start_z)
    end_new, e_int = _back(vi, end_z)

    seg_kind = np.full(len(ui), None, dtype=object)
    for idx in (vi, ui):                     # pont prioritaire : appliqué en dernier
        ok = idx >= 0
        k = np.full(len(idx), None, dtype=object)
        k[ok] = node_kind[idx[ok]]
        for kind in ("tunnel", "pont"):
            seg_kind[(k == kind)] = kind
    interpolated = s_int | e_int

    if verbose:
        n_flag = int(flagged.sum())
        n_int = int((status == "interpole").sum())
        corr = np.abs(new_z - node_z)[status == "interpole"]
        corr = corr[np.isfinite(corr)]
        print(f"Ouvrages : {n_flag:,} nœuds sur pont/tunnel "
              f"({pd.Series(node_kind[flagged]).value_counts().to_dict()}), "
              f"{n_int:,} interpolés, {n_flag - n_int:,} sans ancre (altitude MNT gardée)")
        if len(corr):
            print(f"  |z interpolé - z MNT| : médiane {np.median(corr):.1f} m, "
                  f"p90 {np.percentile(corr, 90):.1f} m, max {corr.max():.1f} m")
        print(f"  segments touchés : {int(interpolated.sum()):,} "
              f"({pd.Series(seg_kind[interpolated]).value_counts().to_dict()})")
    return start_new, end_new, seg_kind, interpolated


def compute_segment_slope(
    segmented_net: gpd.GeoDataFrame,
    raster_path: str,
    *,
    crs_meter_epsg: int | None = None,
    length_col: str | None = None,
    smooth_sigma: float | None = SMOOTH_SIGMA,
    smooth_hops: int = SMOOTH_HOPS,
    keep_original_cols: bool = True,
    structures: gpd.GeoDataFrame | None = None,
    structure_buffer_m: float = STRUCTURE_BUFFER_M,
) -> gpd.GeoDataFrame:
    """
    Calcule une pente moyenne par troncon a partir de l'altitude des deux extremites.

    Colonnes ajoutees:
      - elev_start_m
      - elev_end_m
      - elev_delta_m
      - slope_pct_signed
      - slope_pct_abs
            - slope_pct_abs_smoothed
      - elev_start_mnt_m, elev_end_mnt_m : altitudes brutes lues dans le MNT
      - ouvrage : 'pont' | 'tunnel' | None (si structures est fourni)
      - elev_interpolee : True si une extrémité a été interpolée sur un ouvrage

    structures : GeoDataFrame des ways OSM ponts/tunnels (load_osm_structures).
      Les nœuds à moins de structure_buffer_m d'un ouvrage voient leur altitude
      remplacée par une interpolation entre les nœuds hors ouvrage voisins.
    """
    original_cols = list(segmented_net.columns)
    gdf = segmented_net.copy()

    if "segment_id" not in gdf.columns:
        raise ValueError("segmented_net must contain 'segment_id'.")
    if gdf.crs is None:
        raise ValueError("segmented_net must have a CRS.")

    metric_gdf = gdf
    if crs_meter_epsg is not None:
        if metric_gdf.crs.to_epsg() != crs_meter_epsg:
            metric_gdf = metric_gdf.to_crs(crs_meter_epsg)
    elif not metric_gdf.crs.is_projected:
        raise ValueError("Pass crs_meter_epsg or provide segmented_net in a projected CRS.")

    if length_col and length_col in metric_gdf.columns:
        lengths_m = metric_gdf[length_col].astype("float64").to_numpy()
    else:
        lengths_m = metric_gdf.geometry.length.astype("float64").to_numpy()

    with rasterio.open(raster_path) as src:
        sample_gdf = gdf.to_crs(src.crs) if gdf.crs != src.crs else gdf

        endpoint_pairs = sample_gdf.geometry.apply(_endpoint_coords)
        start_coords = [pair[0] for pair in endpoint_pairs]
        end_coords = [pair[1] for pair in endpoint_pairs]

        start_z = _sample_band(src, start_coords)
        end_z = _sample_band(src, end_coords)

    raw_start_z = start_z.copy()
    raw_end_z = end_z.copy()
    seg_ouvrage = np.full(len(gdf), None, dtype=object)
    seg_interpolee = np.zeros(len(gdf), dtype=bool)
    if structures is not None and len(structures) > 0:
        start_z, end_z, seg_ouvrage, seg_interpolee = _correct_structure_elevations(
            metric_gdf, start_z, end_z, lengths_m, structures, buffer_m=structure_buffer_m,
        )

    delta_z = end_z - start_z

    lengths_safe = lengths_m.copy()
    lengths_safe[lengths_safe == 0] = np.nan
    slope_signed = np.divide(delta_z, lengths_safe) * 100.0
    slope_abs = np.abs(slope_signed)

    gdf["elev_start_m"] = start_z
    gdf["elev_end_m"] = end_z
    gdf["elev_delta_m"] = delta_z
    gdf["slope_pct_signed"] = slope_signed
    gdf["slope_pct_abs"] = slope_abs
    gdf["elev_start_mnt_m"] = raw_start_z
    gdf["elev_end_mnt_m"] = raw_end_z
    gdf["ouvrage"] = seg_ouvrage
    gdf["elev_interpolee"] = seg_interpolee

    if smooth_sigma is not None:
        if smooth_sigma <= 0:
            raise ValueError("smooth_sigma must be > 0.")
        if smooth_hops < 1:
            raise ValueError("smooth_hops must be >= 1.")

        node_pairs = metric_gdf.geometry.apply(_endpoint_node_ids)
        segment_nodes = pd.DataFrame({
            "segment_id": gdf["segment_id"].to_numpy(),
            "u": [pair[0] for pair in node_pairs],
            "v": [pair[1] for pair in node_pairs],
        })
        slope_series = pd.Series(gdf["slope_pct_abs"].to_numpy(), index=gdf["segment_id"].to_numpy())
        smoothed = _gaussian_topology_smoothing(
            slope_series,
            segment_nodes,
            sigma=smooth_sigma,
            hops=smooth_hops,
        )
        gdf["slope_pct_abs_smoothed"] = gdf["segment_id"].map(smoothed)
    else:
        gdf["slope_pct_abs_smoothed"] = gdf["slope_pct_abs"]

    if keep_original_cols:
        return gdf[original_cols + [
            "elev_start_m",
            "elev_end_m",
            "elev_delta_m",
            "slope_pct_signed",
            "slope_pct_abs",
            "slope_pct_abs_smoothed",
            "elev_start_mnt_m",
            "elev_end_mnt_m",
            "ouvrage",
            "elev_interpolee",
        ]]
    return gdf

def load_run_structures(run, *, force: bool = False) -> gpd.GeoDataFrame:
    """Ponts / tunnels OSM de l'extrait "network" du territoire, avec cache dans run.cache_dir."""
    return load_osm_structures(str(run.osm_path("network")), str(run.cache_dir / STRUCTURES_CACHE), force=force)
