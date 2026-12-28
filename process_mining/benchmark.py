"""Process-mining benchmark (Person B): the same pipeline on two logs.

- INTERNAL validation: our simulated stainless sheet-metal shop (data/event_log.csv), where we know which
  problems we planted, so we can check that process mining finds them again.
- EXTERNAL validation: a real job-shop log from 4TU (Levy 2014, "Production Analysis with Process Mining
  Technology", DOI 10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399): 225 work orders of a precision CNC
  machining shop, Jan-Mar 2012. It is not committed (4TU terms of use); see data/external/README.md.

Everything here is generic: it works on any event log in the standard columns
    case_id, activity, start_time, end_time, resource, is_rework
plus wait_h / process_h (added by the loaders). Only `load_shop` and the internal validation read factory.yaml.

Time basis: the shop log is in WORKING hours (16 h/day, like factory.yaml); the 4TU log is in CLOCK hours,
because its shift calendar is unknown.

`run_benchmark()` writes CSVs per log plus BENCHMARK.md into benchmark_results/; `load_results()` reads them
back for the Process Mining Lab page, so the UI never has to recompute.
"""
from __future__ import annotations

import json
import re
import time
import warnings
from pathlib import Path

import pandas as pd

from process_mining import mining as m
from process_mining.analysis import load_event_log, load_orders

ROOT = Path(__file__).resolve().parent.parent
FOURTU_CSV = ROOT / "data" / "external" / "Production_Data.csv"
RESULTS_DIR = ROOT / "benchmark_results"
FOURTU_DOI = "10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399"

IMF_NOISE = (0.0, 0.1, 0.2, 0.3, 0.4)
HM_DEPENDENCY = (0.5, 0.7, 0.9)
DFG_MIN_COUNTS = (1, 3, 5, 10)
MIN_SIMPLICITY = 0.6          # selection rule: a usable model must score at least this on simplicity
MIN_VISITS = 30               # a stage needs this many visits before it can be called the bottleneck

_REWORK_NAME = re.compile(r"rework|\bfix\b", re.I)


def _pm4py():
    return m._pm4py()


# =========================================================================== loading

def abstract_activity(label: str) -> str:
    """Machine-level 4TU label -> activity.
    'Turning & Milling - Machine 4' -> 'Turning & Milling'; 'Round Grinding - Manual' -> 'Round Grinding';
    'Round Grinding - Q.C.' -> 'Round Grinding Q.C.'; 'SETUP  Turning & Milling - Machine 5' -> 'Turning & Milling'
    (a setup report belongs to the production step it prepares); 'Setup - Machine 8' -> 'Setup'."""
    s = re.sub(r"\s+", " ", str(label)).strip()
    if re.fullmatch(r"setup\s*-\s*machine\s*\w+", s, flags=re.I):
        return "Setup"
    s = re.sub(r"^setup\s+", "", s, flags=re.I)
    s = re.sub(r"\s*-\s*(machine\s*\w+|manual)$", "", s, flags=re.I)
    s = re.sub(r"\s*-\s*Q\.C\.$", " Q.C.", s)
    return s


def _add_timing(ev: pd.DataFrame, hours_factor: float) -> pd.DataFrame:
    """wait_h = start of this visit - end of the previous visit of the same case (0 for the first visit);
    process_h = end - start. Both multiplied by hours_factor (1 = clock hours, 16/24 = working hours)."""
    ev = ev.sort_values(["case_id", "start_time", "end_time"]).reset_index(drop=True)
    prev_end = ev.groupby("case_id")["end_time"].shift(1)
    wait = (ev["start_time"] - prev_end).dt.total_seconds() / 3600
    ev["overlap"] = wait < 0                         # this visit started before the previous one ended
    ev["wait_h"] = wait.fillna(0).clip(lower=0) * hours_factor
    ev["process_h"] = (ev["end_time"] - ev["start_time"]).dt.total_seconds() / 3600 * hours_factor
    return ev


def load_4tu(path: str | Path = FOURTU_CSV, drop_boundary: bool = False, boundary_days: float = 2.0) -> pd.DataFrame:
    """The 4TU production log as one row per STAGE VISIT, in the standard columns plus
    activity_raw, part, worker, qty, qty_completed, qty_rejected, qty_mrb, rows, external.

    Preprocessing (each step is counted in ev.attrs['preprocessing']):
    1. parse 'YYYY/MM/DD HH:MM:SS.fff' timestamps;
    2. abstract activities (strip machine numbers, normalise spaces); keep the raw label in activity_raw;
    3. merge consecutive rows of the same activity within a case (setup + production reports) into one visit:
       start = min, end = max, quantities summed, resource/worker = the most frequent one;
    4. is_rework = Rework == 'Y' on any merged row, or the activity name contains 'Rework' / 'Fix';
    5. optional boundary cleanup: drop cases cut off by the log window (started in its first `boundary_days`
       days, or still open in its last `boundary_days` days without reaching Packing);
    6. waiting / working time in CLOCK hours (shift calendar unknown)."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Download data.zip from https://doi.org/{FOURTU_DOI} "
                                "and put Production_Data.csv in data/external/ (see data/external/README.md).")
    raw = pd.read_csv(path)
    raw.columns = [re.sub(r"\s+", " ", c).strip() for c in raw.columns]
    pre = {"raw_rows": len(raw), "raw_cases": raw["Case ID"].nunique(), "raw_activities": raw["Activity"].nunique(),
           "resources": raw["Resource"].nunique(), "workers": raw["Worker ID"].nunique()}

    fmt = "%Y/%m/%d %H:%M:%S.%f"
    d = pd.DataFrame({
        "case_id": raw["Case ID"].str.strip(),
        "activity_raw": raw["Activity"].map(lambda s: re.sub(r"\s+", " ", s).strip()),
        "activity": raw["Activity"].map(abstract_activity),
        "resource": raw["Resource"].map(lambda s: re.sub(r"\s+", " ", str(s)).strip()),
        "start_time": pd.to_datetime(raw["Start Timestamp"], format=fmt),
        "end_time": pd.to_datetime(raw["Complete Timestamp"], format=fmt),
        "part": raw["Part Desc."].str.strip(), "worker": raw["Worker ID"], "qty": raw["Work Order Qty"],
        "qty_completed": raw["Qty Completed"], "qty_rejected": raw["Qty Rejected"], "qty_mrb": raw["Qty for MRB"],
        "rework_flag": raw["Rework"].astype(str).str.strip().eq("Y"),
    })
    d["busy_h"] = (d["end_time"] - d["start_time"]).dt.total_seconds() / 3600   # reported work, no gaps
    pre["activities"] = d["activity"].nunique()
    pre["end_before_start_rows"] = int((d["end_time"] < d["start_time"]).sum())

    d = d.sort_values(["case_id", "start_time", "end_time"], kind="stable").reset_index(drop=True)
    d["visit"] = (d["activity"] != d.groupby("case_id")["activity"].shift()).cumsum()
    mode = lambda s: s.mode().iat[0] if s.notna().any() else None  # noqa: E731
    ev = d.groupby("visit").agg(
        case_id=("case_id", "first"), activity=("activity", "first"),
        activity_raw=("activity_raw", mode), resource=("resource", mode), worker=("worker", mode),
        start_time=("start_time", "min"), end_time=("end_time", "max"), part=("part", "first"),
        qty=("qty", "first"), qty_completed=("qty_completed", "sum"), qty_rejected=("qty_rejected", "sum"),
        qty_mrb=("qty_mrb", "sum"), rework_flag=("rework_flag", "any"), busy_h=("busy_h", "sum"),
        rows=("case_id", "size"),
        machines=("resource", "nunique")).reset_index(drop=True)
    ev["is_rework"] = ev["rework_flag"] | ev["activity"].str.contains(_REWORK_NAME)
    ev = ev.drop(columns="rework_flag")
    ev["external"] = False
    pre["visits"] = len(ev)
    pre["rows_merged"] = pre["raw_rows"] - pre["visits"]

    first = ev.groupby("case_id")["start_time"].min()
    last = ev.groupby("case_id")["end_time"].max()
    last_act = ev.sort_values("end_time").groupby("case_id")["activity"].last()
    lo, hi = ev["start_time"].min(), ev["end_time"].max()
    day = pd.Timedelta(days=boundary_days)
    cut_start = first.index[first < lo + day]
    cut_end = last.index[(last > hi - day) & (last_act != "Packing")]
    pre["boundary_cases_start"] = len(cut_start)
    pre["boundary_cases_end"] = len(cut_end)
    pre["boundary_dropped"] = drop_boundary
    if drop_boundary:
        ev = ev[~ev["case_id"].isin(set(cut_start) | set(cut_end))]
    ev = _add_timing(ev, 1.0)
    pre["overlapping_visits"] = int(ev["overlap"].sum())
    pre["cases"] = ev["case_id"].nunique()
    pre["visits_after_cleanup"] = len(ev)
    pre["period"] = f"{lo:%d %b %Y} – {hi:%d %b %Y}"
    ev.attrs.update(name="4TU production log (real)", time_basis="clock hours", hours_factor=1.0, preprocessing=pre)
    return ev


def load_shop() -> pd.DataFrame:
    """Our simulated shop (data/event_log.csv) in WORKING hours, with order attributes joined."""
    ev = load_event_log()
    orders = load_orders().rename(columns={"order_id": "case_id"})
    ev = ev.merge(orders[["case_id", "material", "thickness_mm", "is_rush", "on_time", "part_name"]],
                  on="case_id", how="left").rename(columns={"part_name": "part"})
    ev["is_rework"] = ev["is_rework"].astype(bool)
    pre = {"raw_rows": len(ev), "cases": ev["case_id"].nunique(), "activities": ev["activity"].nunique(),
           "resources": ev["resource"].nunique(), "visits": len(ev), "visits_after_cleanup": len(ev),
           "period": f"{ev['start_time'].min():%d %b %Y} – {ev['end_time'].max():%d %b %Y}"}
    ev.attrs.update(name="Simulated SS sheet-metal shop", time_basis="working hours (16 h/day)",
                    hours_factor=16 / 24, preprocessing=pre)
    return ev


# =========================================================================== descriptive statistics

def _factor(ev: pd.DataFrame) -> float:
    return float(ev.attrs.get("hours_factor", 1.0))


def stage_stats_generic(ev: pd.DataFrame, min_visits: int = MIN_VISITS) -> pd.DataFrame:
    """Per activity: visits, cases, avg / p90 wait before it, avg work, rework visits and share, resources,
    utilisation (busy hours / (resources x log span), in the log's own time basis), and whether it is
    eligible as a bottleneck (enough visits, not external, not a rework step).
    Busy hours = reported work (column busy_h, 4TU: sum of report durations without the gaps inside a
    merged visit) or, without it, end - start of each visit. Utilisation above 100% means several workers
    or parts were processed in parallel on the same resource."""
    g = ev.groupby("activity")
    span_h = (ev["end_time"].max() - ev["start_time"].min()).total_seconds() / 3600 * _factor(ev)
    busy = ev["busy_h"] * _factor(ev) if "busy_h" in ev else ev["process_h"]
    s = pd.DataFrame({
        "visits": g.size(), "cases": g["case_id"].nunique(),
        "avg_wait_h": g["wait_h"].mean(), "p90_wait_h": g["wait_h"].quantile(0.9),
        "avg_work_h": g["process_h"].mean(), "busy_h": busy.groupby(ev["activity"]).sum(),
        "rework_visits": g["is_rework"].sum(), "resources": g["resource"].nunique(),
        "external": g["external"].any() if "external" in ev else False,
    })
    s["rework_share"] = s["rework_visits"] / s["visits"]
    s["utilisation"] = (s["busy_h"] / (s["resources"] * span_h)).where(~s["external"])
    s["rework_stage"] = s.index.str.contains(_REWORK_NAME)
    s["eligible"] = (s["visits"] >= min_visits) & ~s["external"] & ~s["rework_stage"]
    return s.sort_values("avg_wait_h", ascending=False)


def bottleneck(stats: pd.DataFrame) -> str | None:
    """The eligible stage with the longest average wait before it (queue time, not machine time)."""
    el = stats[stats["eligible"]]
    return el["avg_wait_h"].idxmax() if len(el) else None


def bottleneck_ranking(stats: pd.DataFrame, top: int = 3) -> list[str]:
    return list(stats[stats["eligible"]].sort_values("avg_wait_h", ascending=False).index[:top])


def variants(ev: pd.DataFrame, top: int | None = 10) -> pd.DataFrame:
    """Variant = the case's activity sequence. Cases, share and average case duration (log's time basis)."""
    o = ev.sort_values(["case_id", "start_time", "end_time"])
    seq = o.groupby("case_id")["activity"].agg(" → ".join)
    dur = (o.groupby("case_id")["end_time"].max() - o.groupby("case_id")["start_time"].min()
           ).dt.total_seconds() / 3600 * _factor(ev)
    c = pd.DataFrame({"variant": seq, "duration_h": dur})
    t = c.groupby("variant").agg(cases=("duration_h", "size"), avg_duration_h=("duration_h", "mean"))
    t["share"] = t["cases"] / len(c)
    t["steps"] = [v.count(" → ") + 1 for v in t.index]
    t = t.sort_values(["cases", "avg_duration_h"], ascending=[False, True]).reset_index()
    t.insert(0, "rank", range(1, len(t) + 1))
    return t.head(top) if top else t


def dfg_edges(ev: pd.DataFrame) -> pd.DataFrame:
    """Directly-follows pairs with counts (PM4Py), plus whether the edge goes BACK in the typical order
    (target usually comes earlier than source in a case): rework loops such as QC -> production."""
    pm4py = _pm4py()
    dfg, _, _ = pm4py.discover_dfg(m.to_pm4py(ev))
    e = pd.DataFrame([(a, b, n) for (a, b), n in dfg.items()], columns=["from", "to", "count"])
    o = ev.sort_values(["case_id", "start_time", "end_time"]).copy()
    o["pos"] = o.groupby("case_id").cumcount() / o.groupby("case_id")["activity"].transform("size")
    typical = o.groupby("activity")["pos"].median()
    e["back_edge"] = e["to"].map(typical) < e["from"].map(typical)
    e["self_loop"] = e["from"] == e["to"]
    return e.sort_values("count", ascending=False).reset_index(drop=True)


def dfg_filter_effect(edges: pd.DataFrame, min_counts=DFG_MIN_COUNTS) -> pd.DataFrame:
    """What an edge-frequency filter does to the DFG: edges kept and the share of directly-follows
    observations they still cover."""
    total = edges["count"].sum()
    return pd.DataFrame([{"min_count": k, "edges": int((edges["count"] >= k).sum()),
                          "edges_removed": int((edges["count"] < k).sum()),
                          "observations_covered": edges.loc[edges["count"] >= k, "count"].sum() / total}
                         for k in min_counts])


# =========================================================================== discovery + model quality

SOUNDNESS_TIMEOUT_S = 30


def _woflan_worker(net, im, fm, q) -> None:          # top level: picklable for multiprocessing on Windows
    import pm4py
    try:
        q.put(bool(pm4py.check_soundness(net, im, fm)[0]))
    except Exception:            # noqa: BLE001  (Woflan can fail on malformed nets: not sound)
        q.put(False)


def soundness(model: m.Model, timeout_s: float = SOUNDNESS_TIMEOUT_S) -> tuple[bool | None, str]:
    """(sound?, how we know). Inductive Miner nets come from a process tree and are sound by construction.
    Other nets are checked with Woflan (pm4py.check_soundness) in a separate process, because its state
    space can explode; after timeout_s the answer is None (unknown), which the selection rule treats as
    not proven sound."""
    if model.tree is not None:
        return True, "by construction (process tree)"
    import multiprocessing as mp
    q = mp.Queue()
    p = mp.Process(target=_woflan_worker, args=(model.net, model.im, model.fm, q), daemon=True)
    p.start()
    p.join(timeout_s)
    if p.is_alive():
        p.terminate()
        p.join()
        return None, f"Woflan timeout ({timeout_s:.0f} s)"
    try:
        return q.get(timeout=5), "Woflan"
    except Exception:            # noqa: BLE001
        return None, "Woflan failed"


def _score(ev: pd.DataFrame, algorithm: str, params: dict) -> tuple[dict, m.Model]:
    t = time.perf_counter()
    model = m.discover(ev, algorithm, params)
    row = {"algorithm": {"alpha": "Alpha Miner", "heuristics": "Heuristics Miner",
                         "inductive": "Inductive Miner (IMf)"}[algorithm],
           "key": algorithm, "parameter": ", ".join(f"{k}={v}" for k, v in params.items()) or "-",
           "value": next(iter(params.values()), None), "discovery_s": round(model.seconds, 3)}
    row["sound"], row["sound_check"] = soundness(model)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            q = m.quality(ev, model)
        row.update({k: q[k] for k in ("fitness", "fitting_cases", "precision", "f1", "generalization",
                                      "simplicity", "places", "transitions", "silent", "arcs")})
        row["error"] = ""
    except Exception as exc:     # noqa: BLE001  (e.g. replay impossible on an Alpha net)
        row["error"] = f"{type(exc).__name__}: {exc}"[:120]
    row["runtime_s"] = round(time.perf_counter() - t, 3)
    return row, model


def compare_algorithms(ev: pd.DataFrame, imf_noise=IMF_NOISE, hm_dep=HM_DEPENDENCY) -> pd.DataFrame:
    """One row per (algorithm, parameter): token-replay fitness and precision, their F1, generalization,
    simplicity, net size, soundness (pm4py.check_soundness) and runtime (discovery + scoring)."""
    runs = [("alpha", {})] + [("heuristics", {"dependency_threshold": v}) for v in hm_dep] + \
           [("inductive", {"noise_threshold": v}) for v in imf_noise]
    return pd.DataFrame([_score(ev, a, p)[0] for a, p in runs])


def select_model(comp: pd.DataFrame, min_simplicity: float = MIN_SIMPLICITY) -> pd.Series:
    """Selection rule: highest F1 among SOUND models with simplicity >= min_simplicity
    (ties: fewer arcs). Falls back to the best F1 overall if no model qualifies."""
    ok = comp[comp["sound"].eq(True) & (comp["simplicity"] >= min_simplicity) & comp["f1"].notna()]
    pool = ok if len(ok) else comp[comp["f1"].notna()]
    return pool.sort_values(["f1", "arcs"], ascending=[False, True]).iloc[0]


def verdicts(comp: pd.DataFrame, chosen: pd.Series, min_simplicity: float = MIN_SIMPLICITY) -> pd.Series:
    """Why each setting was chosen or rejected, in one short sentence (from the numbers only)."""
    out = []
    for _, r in comp.iterrows():
        if r.get("error"):
            out.append("Rejected: could not be scored (" + r["error"].split(":")[0] + ").")
        elif r["algorithm"] == chosen["algorithm"] and r["parameter"] == chosen["parameter"]:
            out.append("CHOSEN: highest F1 among sound, simple-enough models.")
        elif r["sound"] is False or r["sound"] == "False":
            out.append("Rejected: unsound net (deadlocks or unreachable end), so replay and alignments "
                       "are unreliable.")
        elif pd.isna(r["sound"]):
            out.append(f"Rejected: soundness not proven ({r['sound_check']}).")
        elif r["simplicity"] < min_simplicity:
            out.append(f"Rejected: simplicity {r['simplicity']:.3f} < {min_simplicity} (too complex to read).")
        elif abs(r["f1"] - chosen["f1"]) < 0.005:
            out.append(f"Runner-up: same F1 ({r['f1']:.3f}) but more arcs ({int(r['arcs'])} vs "
                       f"{int(chosen['arcs'])}).")
        elif r["precision"] < 0.35 and r["fitness"] > 0.95:
            out.append(f"Rejected: 'flower' behaviour, fits ({r['fitness']:.2f}) but allows far too much "
                       f"(precision {r['precision']:.2f}).")
        else:
            out.append(f"Rejected: lower F1 ({r['f1']:.3f} vs {chosen['f1']:.3f}).")
    return pd.Series(out, index=comp.index)


def discover_chosen(ev: pd.DataFrame, chosen: pd.Series) -> m.Model:
    params = {} if chosen["key"] == "alpha" else (
        {"dependency_threshold": chosen["value"]} if chosen["key"] == "heuristics" else
        {"noise_threshold": chosen["value"]})
    return m.discover(ev, chosen["key"], params)


# =========================================================================== conformance

def strict_sequence_model(route: list[str]) -> m.Model:
    """A reference model that allows exactly one path: the route as a strict sequence.
    Any skipped, extra or repeated step (including every rework loop) is a deviation."""
    pm4py = _pm4py()
    from pm4py.objects.process_tree.utils.generic import parse
    tree = parse("->( " + ", ".join("'" + a.replace("'", "") + "'" for a in route) + " )")
    net, im, fm = pm4py.convert_to_petri_net(tree)
    return m.Model("strict sequence", {}, 0.0, net=net, im=im, fm=fm, tree=tree)


ALIGN_TRACE_LIMIT_S = 5.0


def alignments_capped(ev: pd.DataFrame, model: m.Model, trace_limit_s: float = ALIGN_TRACE_LIMIT_S) -> pd.DataFrame:
    """Optimal alignments (A*, PM4Py) with a time cap per trace. A* explodes on very long traces with a
    loop-heavy model (a 96-step 4TU work order does not finish in 60 s), so traces over the cap are
    returned with aligned=False instead of blocking the run. Same columns as mining.alignment_diagnostics."""
    pm4py = _pm4py()
    from pm4py.algo.conformance.alignments.petri_net import algorithm as al
    log = pm4py.convert_to_event_log(m.to_pm4py(ev))
    res = al.apply(log, model.net, model.im, model.fm,
                   parameters={al.Parameters.PARAM_MAX_ALIGN_TIME_TRACE: trace_limit_s})
    rows = []
    for trace, r in zip(log, res):
        cid = trace.attributes["concept:name"]
        if r is None:
            rows.append({"case_id": cid, "aligned": False, "length": len(trace), "fitness": None, "cost": None,
                         "is_fit": False, "unexpected": [], "skipped": []})
            continue
        log_moves = [lg for lg, md in r["alignment"] if md == ">>"]
        model_moves = [md for lg, md in r["alignment"] if lg == ">>" and md is not None]
        rows.append({"case_id": cid, "aligned": True, "length": len(trace), "fitness": r["fitness"],
                     "cost": r["cost"], "is_fit": not log_moves and not model_moves,
                     "unexpected": log_moves, "skipped": model_moves})
    return pd.DataFrame(rows)


def conformance(ev: pd.DataFrame, reference: m.Model, top: int = 10) -> tuple[dict, pd.DataFrame]:
    """Alignment-based conformance against a reference net: average trace fitness, share of fully
    fitting cases, number of deviating cases (over the aligned cases), plus token-replay log fitness over
    ALL cases; and the top deviations (Skipped = model move, Unexpected = log move)."""
    pm4py = _pm4py()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        diag = alignments_capped(ev, reference)
        tbr = pm4py.fitness_token_based_replay(m.to_pm4py(ev), reference.net, reference.im, reference.fm)
    ok = diag[diag["aligned"]]
    dev = m.deviation_counts(ok).head(top)
    summary = {"cases": len(diag), "aligned_cases": len(ok),
               "not_aligned_timeout": int((~diag["aligned"]).sum()),
               "longest_not_aligned_trace": int(diag.loc[~diag["aligned"], "length"].max())
               if (~diag["aligned"]).any() else 0,
               "avg_trace_fitness": float(ok["fitness"].mean()),
               "fully_fitting_share": float(ok["is_fit"].mean()),
               "deviating_cases": int((~ok["is_fit"]).sum()),
               "token_replay_log_fitness": float(tbr["log_fitness"])}
    return summary, dev


# =========================================================================== sensitivity

def sensitivity(ev: pd.DataFrame, comp: pd.DataFrame | None = None, windows: list[tuple] | None = None,
                min_visits_values=(10, 30, 50)) -> dict[str, pd.DataFrame]:
    """(1) noise threshold vs fitness / precision / arcs (Inductive Miner);
    (2) bottleneck ranking for different min_visits;
    (3) bottleneck ranking per time window [(label, from, to)] on case start date
        (default: first and second half of the log)."""
    comp = comp if comp is not None else compare_algorithms(ev, hm_dep=())
    noise = comp[comp["key"] == "inductive"][["value", "fitness", "precision", "f1", "arcs",
                                             "transitions", "simplicity"]].rename(columns={"value": "noise"})
    rows = []
    for mv in min_visits_values:
        st = stage_stats_generic(ev, mv)
        rk = bottleneck_ranking(st)
        rows.append({"min_visits": mv, "bottleneck": rk[0] if rk else None, "ranking_top3": " > ".join(rk),
                     "avg_wait_h": st.loc[rk[0], "avg_wait_h"] if rk else None})
    by_mv = pd.DataFrame(rows)

    start = ev.groupby("case_id")["start_time"].min()
    if windows is None:
        mid = start.min() + (start.max() - start.min()) / 2
        windows = [("first half", start.min(), mid), ("second half", mid, start.max() + pd.Timedelta(seconds=1))]
    rows = []
    for label, lo, hi in windows:
        ids = start.index[(start >= pd.Timestamp(lo)) & (start < pd.Timestamp(hi))]
        sub = ev[ev["case_id"].isin(ids)]
        sub.attrs = ev.attrs
        st = stage_stats_generic(sub, 10)       # smaller windows: lower the visit floor
        rk = bottleneck_ranking(st)
        rows.append({"window": label, "cases": len(ids), "bottleneck": rk[0] if rk else None,
                     "ranking_top3": " > ".join(rk), "avg_wait_h": st.loc[rk[0], "avg_wait_h"] if rk else None})
    return {"noise": noise.reset_index(drop=True), "min_visits": by_mv, "windows": pd.DataFrame(rows)}


# =========================================================================== validation

def validate_shop(ev: pd.DataFrame, stats: pd.DataFrame, edges: pd.DataFrame) -> pd.DataFrame:
    """INTERNAL validation: is each problem we planted in the simulation found again by mining?"""
    rows = []
    bn = bottleneck(stats)
    cnc = stats.loc["CNC Bending"]
    rows.append({"planted_problem": "Press-brake bottleneck (CNC Bending, 1 machine)",
                 "evidence": f"bottleneck = {bn}; avg wait {cnc['avg_wait_h']:.1f} h; "
                             f"utilisation {cnc['utilisation']:.0%}",
                 "rediscovered": bn == "CNC Bending"})

    tig = ev[ev["activity"] == "TIG Welding"]
    thin = tig[tig["thickness_mm"] <= m.THIN_MM]["is_rework"].mean()
    thick = tig[tig["thickness_mm"] > m.THIN_MM]["is_rework"].mean()
    loop = edges[(edges["from"] == "Quality Inspection") & (edges["to"] == "TIG Welding")]["count"].sum()
    rows.append({"planted_problem": "Thin-sheet weld rework (QC sends thin parts back to TIG Welding)",
                 "evidence": f"TIG rework share {stats.loc['TIG Welding', 'rework_share']:.0%} "
                             f"(thin ≤{m.THIN_MM} mm {thin:.0%} vs thick {thick:.0%}); "
                             f"QC → TIG Welding loop {loop}×",
                 "rediscovered": bool(loop > 0 and thin > thick)})

    pas = stats.loc["Passivation"]
    tot = (stats["avg_wait_h"] + stats["avg_work_h"])
    rank = int(tot.rank(ascending=False)["Passivation"])
    rows.append({"planted_problem": "Slow outsourced passivation (vendor)",
                 "evidence": f"wait + work {pas['avg_wait_h'] + pas['avg_work_h']:.1f} h per visit, rank {rank} "
                             f"of {len(stats)} stages; median stage {tot.median():.1f} h",
                 "rediscovered": rank <= 3})

    c = ev[ev["activity"] == "CNC Bending"]
    w_rush, w_norm = c[c["is_rush"]]["wait_h"].mean(), c[~c["is_rush"]]["wait_h"].mean()
    cases = ev.drop_duplicates("case_id")
    ot_rush, ot_norm = cases[cases["is_rush"]]["on_time"].mean(), cases[~cases["is_rush"]]["on_time"].mean()
    rows.append({"planted_problem": "Rush orders jump the press-brake queue",
                 "evidence": f"wait at CNC Bending rush {w_rush:.1f} h vs normal {w_norm:.1f} h; "
                             f"on time rush {ot_rush:.0%} vs normal {ot_norm:.0%}",
                 "rediscovered": bool(w_rush < w_norm / 2)})
    return pd.DataFrame(rows)


def shop_route_deviations(ev: pd.DataFrame) -> pd.DataFrame:
    """INTERNAL validation of conformance: the three route deviations planted in data/generate_history.py,
    checked against the documented procedure (SOP process tree)."""
    diag = alignments_capped(ev, m.reference_model())
    dev = m.deviation_counts(diag)
    o = ev.sort_values(["case_id", "start_time"])
    seqs = o.groupby("case_id")["activity"].agg(list)

    def before(seq, a, b):
        return a in seq and b in seq and seq.index(a) < seq.index(b)

    rush_ids = set(ev.loc[ev["is_rush"], "case_id"])
    truth = {
        "Rush orders skip Quality Inspection":
            sum(1 for cid, s in seqs.items() if cid in rush_ids and "Quality Inspection" not in s),
        "CNC Bending before Deburring": sum(before(s, "CNC Bending", "Deburring") for s in seqs),
        # planted as Grinding inserted DIRECTLY after Passivation (a normal rework loop goes back to QC first)
        "Grinding and Polishing after Passivation":
            sum(any(a == "Passivation" and b == "Grinding and Polishing" for a, b in zip(s, s[1:])) for s in seqs),
    }
    rows = []
    for name, n in truth.items():
        acts = {"Rush orders skip Quality Inspection": ["Quality Inspection"],
                "CNC Bending before Deburring": ["CNC Bending", "Deburring"],
                "Grinding and Polishing after Passivation": ["Grinding and Polishing", "Passivation"]}[name]
        hit = dev[dev["activity"].isin(acts)]
        rows.append({"planted_deviation": name, "cases_in_log": n,
                     "flagged_by_alignments": ", ".join(f"{r.type.split(' ')[0]} {r.activity} ({r.cases})"
                                                        for r in hit.itertuples()) or "none",
                     "rediscovered": bool(n == 0 or len(hit))})
    return pd.DataFrame(rows)


FIRST_PASS_4TU = {   # Person A's quick first pass, to verify or correct
    "visits": 2481, "activities": 30, "variants": 198, "top_variant_share": 0.04, "dfg_edges": 207,
    "bottleneck": "Lapping", "bottleneck_wait_h": 72, "grinding_rework_wait_h": 115, "qty_rejected": 593,
    "tm_qc_back_to_tm": 190,
}


def validate_4tu(ev: pd.DataFrame, stats: pd.DataFrame, edges: pd.DataFrame, var_all: pd.DataFrame) -> pd.DataFrame:
    """EXTERNAL validation: our numbers next to Person A's first pass."""
    bn = bottleneck(stats)
    gr = stats["avg_wait_h"].get("Grinding Rework")
    back = edges[(edges["from"] == "Turning & Milling Q.C.") & (edges["to"] == "Turning & Milling")]["count"].sum()
    ours = {"visits": len(ev), "activities": ev["activity"].nunique(), "variants": len(var_all),
            "top_variant_share": float(var_all["share"].iloc[0]), "dfg_edges": len(edges), "bottleneck": bn,
            "bottleneck_wait_h": float(stats.loc[bn, "avg_wait_h"]) if bn else None,
            "grinding_rework_wait_h": float(gr) if gr is not None else None,
            "qty_rejected": int(ev["qty_rejected"].sum()), "tm_qc_back_to_tm": int(back)}
    rows = []
    why = {"activities": "abstraction: SETUP reports belong to their step, spacing variants of one label merged",
           "visits": "follows from the activity abstraction (more same-activity rows merge)",
           "variants": "follows from the activity abstraction",
           "dfg_edges": "follows from the activity abstraction"}
    for k, first in FIRST_PASS_4TU.items():
        v = ours[k]
        if isinstance(first, str):
            agree = v == first
        else:   # counts must match exactly; hours and shares up to the first pass's rounding
            tol = 0.5 if k.endswith("_h") else (0.005 if isinstance(first, float) else 0)
            agree = v is not None and abs(v - first) <= tol
        rows.append({"measure": k, "first_pass": first, "benchmark": v,
                     "verdict": "confirmed" if agree else "corrected",
                     "note": "" if agree else why.get(k, "")})
    return pd.DataFrame(rows)


# =========================================================================== run everything

def _run_log(ev: pd.DataFrame, out: Path, tag: str, reference: m.Model | None, windows=None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    stats = stage_stats_generic(ev)
    edges = dfg_edges(ev)
    var_all = variants(ev, top=None)
    comp = compare_algorithms(ev)
    chosen = select_model(comp)
    comp["verdict"] = verdicts(comp, chosen)
    chosen_model = discover_chosen(ev, chosen)
    ref = reference or chosen_model
    conf, dev = conformance(ev, ref)
    sens = sensitivity(ev, comp, windows)
    rework = stats[["visits", "rework_visits", "rework_share", "avg_wait_h"]].sort_values("rework_visits",
                                                                                        ascending=False)

    stats.to_csv(out / f"{tag}_stage_stats.csv")
    var_all.head(10).to_csv(out / f"{tag}_variants_top10.csv", index=False)
    edges.to_csv(out / f"{tag}_dfg_edges.csv", index=False)
    dfg_filter_effect(edges).to_csv(out / f"{tag}_dfg_filter.csv", index=False)
    comp.to_csv(out / f"{tag}_algorithms.csv", index=False)
    dev.to_csv(out / f"{tag}_deviations.csv", index=False)
    rework.to_csv(out / f"{tag}_rework.csv")
    for k, df in sens.items():
        df.to_csv(out / f"{tag}_sensitivity_{k}.csv", index=False)

    summary = {
        "log": ev.attrs.get("name"), "time_basis": ev.attrs.get("time_basis"),
        "preprocessing": ev.attrs.get("preprocessing", {}),
        "cases": int(ev["case_id"].nunique()), "visits": len(ev), "activities": int(ev["activity"].nunique()),
        "variants": len(var_all), "top_variant_share": float(var_all["share"].iloc[0]),
        "dfg_edges": len(edges), "back_edges": int(edges["back_edge"].sum()),
        "bottleneck": bottleneck(stats), "bottleneck_ranking": bottleneck_ranking(stats, 5),
        "chosen_model": {"algorithm": chosen["algorithm"], "parameter": chosen["parameter"],
                         **{k: float(chosen[k]) for k in ("fitness", "precision", "f1", "simplicity",
                                                          "generalization")},
                         "sound": bool(chosen["sound"])},
        "reference": "designed route (strict sequence)" if reference is not None else
                     f"chosen model ({chosen['algorithm']}, {chosen['parameter']})",
        "conformance": conf, "runtime_s": round(time.perf_counter() - t0, 1),
    }
    return {"summary": summary, "stats": stats, "edges": edges, "variants": var_all, "comp": comp,
            "deviations": dev, "sensitivity": sens, "rework": rework}


def run_benchmark(out_dir: str | Path = RESULTS_DIR, fourtu_path: str | Path = FOURTU_CSV) -> dict:
    """Run the full pipeline on both logs, write CSVs + summary.json + BENCHMARK.md, return the summaries."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    results = {}

    shop = load_shop()
    designed = m.REFERENCE_ROUTE
    r = _run_log(shop, out, "shop", strict_sequence_model(designed))
    r["validation"] = validate_shop(shop, r["stats"], r["edges"])
    r["route_deviations"] = shop_route_deviations(shop)
    r["validation"].to_csv(out / "shop_validation.csv", index=False)
    r["route_deviations"].to_csv(out / "shop_route_deviations.csv", index=False)
    results["shop"] = r

    if Path(fourtu_path).exists():
        ev = load_4tu(fourtu_path)
        windows = [("Jan–Feb 2012", "2012-01-01", "2012-03-01"), ("Mar 2012", "2012-03-01", "2012-04-01")]
        r = _run_log(ev, out, "4tu", None, windows)
        r["validation"] = validate_4tu(ev, r["stats"], r["edges"], r["variants"])
        r["validation"].to_csv(out / "4tu_validation.csv", index=False)
        r["parts"] = ev.groupby("part").agg(cases=("case_id", "nunique"), visits=("case_id", "size"),
                                            qty_rejected=("qty_rejected", "sum")).sort_values("cases",
                                                                                         ascending=False)
        r["parts"].to_csv(out / "4tu_parts.csv")
        cleaned = load_4tu(fourtu_path, drop_boundary=True)
        r["boundary"] = {"cases": int(cleaned["case_id"].nunique()),
                         "bottleneck": bottleneck(stage_stats_generic(cleaned)),
                         "ranking": bottleneck_ranking(stage_stats_generic(cleaned), 3)}
        results["4tu"] = r

    (out / "summary.json").write_text(json.dumps({k: v["summary"] for k, v in results.items()} |
                                                 {"4tu_boundary": results.get("4tu", {}).get("boundary")},
                                                 indent=2, default=str), encoding="utf-8")
    (out / "BENCHMARK.md").write_text(write_report(results), encoding="utf-8")
    if "4tu" in results and Path(out).resolve() == RESULTS_DIR.resolve():
        from process_mining import discover_sim      # re-adds the 4TU simulation validation section
        discover_sim.main()
    return {k: v["summary"] for k, v in results.items()}


def load_results(out_dir: str | Path = RESULTS_DIR) -> dict:
    """Read the cached benchmark (for the Lab page): {'summary': dict, '<tag>_<table>': DataFrame}."""
    out = Path(out_dir)
    if not (out / "summary.json").exists():
        return {}
    res = {"summary": json.loads((out / "summary.json").read_text(encoding="utf-8"))}
    for f in out.glob("*.csv"):
        res[f.stem] = pd.read_csv(f)
    return res


# =========================================================================== report

def _md(df: pd.DataFrame, floatfmt: str = "{:.3f}", index: bool = False) -> str:
    d = df.reset_index() if index else df
    def cell(v):
        if isinstance(v, float):
            return "–" if pd.isna(v) else floatfmt.format(v)
        if v is None:
            return "unknown"
        if isinstance(v, (bool,)) or str(v) in ("True", "False"):
            return "yes" if str(v) == "True" else "no"
        return str(v).replace("|", "/")
    lines = ["| " + " | ".join(map(str, d.columns)) + " |", "|" + "---|" * len(d.columns)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in d.itertuples(index=False)]
    return "\n".join(lines)


def _algo_section(r: dict) -> str:
    comp = r["comp"]
    cols = ["parameter", "fitness", "precision", "f1", "generalization", "simplicity", "places", "transitions",
            "arcs", "sound", "sound_check", "runtime_s", "verdict"]
    parts = []
    about = {
        "Alpha Miner": ("Baseline. Builds a Petri net from ordering relations (follows, causal, parallel). "
                        "No parameters. Known to fail on short loops, rework and noise."),
        "Heuristics Miner": ("Keeps only arcs whose dependency score passes a threshold, so rare paths "
                             "(noise) are dropped. Main comparison. Can produce unsound nets."),
        "Inductive Miner (IMf)": ("Splits the log recursively into sequence / choice / parallel / loop blocks; "
                                  "the infrequent variant drops behaviour below a noise threshold. Sound by "
                                  "construction (a process tree), handles loops and rework."),
    }
    for name, text in about.items():
        sub = comp[comp["algorithm"] == name]
        if sub.empty:
            continue
        best = sub.sort_values("f1", ascending=False).iloc[0] if sub["f1"].notna().any() else None
        parts.append(f"**{name}.** {text}\n\n" + _md(sub[[c for c in cols if c in sub]]) +
                     (f"\n\nBest setting: {best['parameter']} (F1 {best['f1']:.3f})." if best is not None else ""))
    return "\n\n".join(parts)


def _log_section(r: dict, title: str) -> str:
    s = r["summary"]
    st = r["stats"]
    ch = s["chosen_model"]
    conf = s["conformance"]
    sens = r["sensitivity"]
    stats_cols = ["visits", "avg_wait_h", "p90_wait_h", "avg_work_h", "rework_share", "utilisation", "eligible"]
    out = [f"## {title}", "",
           f"Time basis: {s['time_basis']}. Cases {s['cases']}, stage visits {s['visits']}, activities "
           f"{s['activities']}, variants {s['variants']} (top variant {s['top_variant_share']:.1%}), "
           f"DFG edges {s['dfg_edges']} ({s['back_edges']} go backwards = loops/rework).", "",
           "### Discovery: algorithms, parameters, scores", "", _algo_section(r), "",
           f"**Chosen model:** {ch['algorithm']}, {ch['parameter']}: fitness {ch['fitness']:.3f}, precision "
           f"{ch['precision']:.3f}, F1 {ch['f1']:.3f}, simplicity {ch['simplicity']:.3f}, sound: "
           f"{'yes' if ch['sound'] else 'no'}.", "",
           "**DFG (the visual, not scored).** Effect of an edge-frequency filter:", "",
           _md(dfg_filter_effect(r["edges"])), "",
           "### Conformance", "",
           f"Reference: {s['reference']}.", "",
           _md(pd.DataFrame([conf])), "",
           "Top deviations (Skipped = the model needed a step the case did not do; Unexpected = the case did a "
           "step the model does not allow):", "", _md(r["deviations"], "{:.1%}"), "",
           "### Variants (top 10)", "",
           _md(r["variants"].head(10)[["rank", "cases", "share", "steps", "avg_duration_h", "variant"]], "{:.2f}"),
           "", "### Bottleneck and rework", "",
           f"Bottleneck (longest average wait among stages with ≥ {MIN_VISITS} visits, excluding external and "
           f"rework stages): **{s['bottleneck']}**. Ranking: {' > '.join(s['bottleneck_ranking'])}.", "",
           _md(st[stats_cols].head(12), "{:.2f}", index=True), "",
           "Rework by stage:", "", _md(r["rework"].head(8), "{:.2f}", index=True), "",
           "Top back-edges (loops):", "",
           _md(r["edges"][r["edges"]["back_edge"] | r["edges"]["self_loop"]].head(8)[["from", "to", "count"]]), "",
           "### Sensitivity", "", "Inductive Miner noise threshold:", "", _md(sens["noise"]), "",
           "Bottleneck vs minimum visits:", "", _md(sens["min_visits"], "{:.1f}"), "",
           "Bottleneck vs time window (cases by start date, min 10 visits):", "", _md(sens["windows"], "{:.1f}")]
    return "\n".join(out)


def write_report(results: dict) -> str:
    shop, real = results["shop"], results.get("4tu")
    pre = real["summary"]["preprocessing"] if real else {}
    out = [
        "# ApexMill OS – Process-mining benchmark", "",
        "_Generated by `process_mining/benchmark.py` (`run_benchmark()`). Every number below is computed by "
        "Python / PM4Py from the event logs; nothing is typed in by hand._", "",
        "Two logs, one pipeline:", "",
        "| | Internal validation | External validation |", "|---|---|---|",
        f"| Log | Simulated SS sheet-metal shop (`data/event_log.csv`) | 4TU real CNC job shop (Levy 2014, "
        f"DOI {FOURTU_DOI}) |",
        f"| Cases / visits | {shop['summary']['cases']} / {shop['summary']['visits']} | "
        + (f"{real['summary']['cases']} / {real['summary']['visits']} |" if real else "not downloaded |"),
        "| Ground truth | Planted problems (known) | None: compared with a first pass and Levy's slides |",
        "| Time basis | Working hours (16 h/day) | Clock hours (shift calendar unknown) |", "",
        "## 1. Data and preprocessing", "",
        "**Simulated shop.** Already one row per stage visit with start and end; times converted to working "
        "hours (×16/24). No cleaning needed.", "",
    ]
    if real:
        out += [
            "**4TU log.** Steps, in order:", "",
            "| Step | What | Result |", "|---|---|---|",
            f"| 1 | Read CSV, parse `YYYY/MM/DD HH:MM:SS.fff` timestamps | {pre['raw_rows']} rows, "
            f"{pre['raw_cases']} cases, {pre['resources']} resources, {pre['workers']} workers; "
            f"{pre['end_before_start_rows']} rows end before they start |",
            f"| 2 | Activity abstraction: strip machine numbers / 'Manual', normalise spaces, '- Q.C.' → ' Q.C.', "
            f"a 'SETUP …' report belongs to its production step | {pre['raw_activities']} raw labels → "
            f"{pre['activities']} activities (raw label kept in `activity_raw`) |",
            f"| 3 | Merge consecutive rows of the same activity in a case into one visit (start=min, end=max, "
            f"quantities summed) | {pre['raw_rows']} rows → {pre['visits']} visits ({pre['rows_merged']} merged) |",
            "| 4 | `is_rework` = Rework == 'Y' on any merged row, or the activity name contains Rework / Fix | "
            f"{int(real['stats']['rework_visits'].sum())} rework visits |",
            f"| 5 | Boundary check (cases started in the first 2 days, or open in the last 2 days without Packing) "
            f"| {pre['boundary_cases_start']} cut at start, {pre['boundary_cases_end']} cut at end; kept in the "
            f"main run, dropped in a robustness run |",
            f"| 6 | Waiting = start − end of previous visit (clock hours, overlaps clipped to 0); "
            f"working = end − start | {pre['overlapping_visits']} visits overlap their predecessor |",
            "", f"Period: {pre['period']}. Columns mapped to `case_id, activity, start_time, end_time, resource, "
            "is_rework` plus `part, worker, qty, qty_rejected`.", "",
            "Parts in the log (top 8):", "", _md(real["parts"].head(8), index=True), "",
        ]
    out += [
        "## 2. Model selection rule", "",
        f"Main model = **highest F1 (fitness × precision, harmonic mean) among SOUND models with simplicity ≥ "
        f"{MIN_SIMPLICITY}**; ties go to fewer arcs. Fitness and precision are token-based replay "
        "(PM4Py); soundness is `pm4py.check_soundness`. Alpha Miner is the naive baseline, Heuristics Miner "
        "the main comparison, Inductive Miner infrequent the expected winner.", "",
        "Parameters tested: Inductive Miner noise threshold " + ", ".join(map(str, IMF_NOISE)) +
        "; Heuristics Miner dependency threshold " + ", ".join(map(str, HM_DEPENDENCY)) +
        "; DFG edge filter min count " + ", ".join(map(str, DFG_MIN_COUNTS)) + ".", "",
        _log_section(shop, "3. Internal validation: simulated sheet-metal shop"), "",
        "### Planted problems: rediscovered?", "", _md(shop["validation"]), "",
        "Planted route deviations (checked against the documented procedure as a process tree):", "",
        _md(shop["route_deviations"]), "",
    ]
    if real:
        b = real["boundary"]
        out += [_log_section(real, "4. External validation: 4TU real job-shop log"), "",
                "### First pass vs benchmark", "", _md(real["validation"], "{:.3f}"), "",
                f"Robustness, boundary cases dropped ({b['cases']} cases left): bottleneck **{b['bottleneck']}** "
                f"(ranking {' > '.join(b['ranking'])}).", ""]
    s_chosen = shop["summary"]["chosen_model"]
    r_chosen = real["summary"]["chosen_model"] if real else None
    out += [
        "## 5. Conclusions", "",
        f"- Simulated shop: chosen model {s_chosen['algorithm']} ({s_chosen['parameter']}), F1 "
        f"{s_chosen['f1']:.3f}; bottleneck {shop['summary']['bottleneck']}; "
        f"{int(shop['validation']['rediscovered'].sum())} of {len(shop['validation'])} planted problems and "
        f"{int(shop['route_deviations']['rediscovered'].sum())} of {len(shop['route_deviations'])} planted "
        "route deviations rediscovered.",
    ]
    if real:
        out.append(f"- 4TU real log: chosen model {r_chosen['algorithm']} ({r_chosen['parameter']}), F1 "
                   f"{r_chosen['f1']:.3f}; bottleneck {real['summary']['bottleneck']}; "
                   f"{real['summary']['variants']} variants for {real['summary']['cases']} cases.")
        imf = real["comp"][real["comp"]["key"] == "inductive"].set_index("value")
        if 0.2 in imf.index:
            e = imf.loc[0.2]
            same = abs(e["f1"] - r_chosen["f1"]) < 0.005
            out.append(f"- Expected main model IMf noise 0.2: F1 {e['f1']:.3f} vs chosen {r_chosen['f1']:.3f} "
                       + ("→ **confirmed** (same F1; the rule's tie-break picks the setting with fewer arcs)."
                          if same and "0.2" not in r_chosen["parameter"] else
                          "→ **confirmed**." if "0.2" in r_chosen["parameter"] else "→ **rejected** by the numbers."))
        hm = real["comp"][real["comp"]["key"] == "heuristics"]
        out.append(f"- Heuristics Miner reaches F1 up to {hm['f1'].max():.3f} on the real log but every tested "
                   f"net is {'unsound' if (hm['sound'] == False).all() else 'not always sound'}, "  # noqa: E712
                   "so it is the comparison, not the main model. Alpha Miner fails as expected "
                   f"(fitness {real['comp'].loc[real['comp']['key'] == 'alpha', 'fitness'].iloc[0]:.3f}).")
    for tag, r in [("Simulated shop", shop)] + ([("4TU real log", real)] if real else []):
        sens = r["sensitivity"]
        bns = set(sens["min_visits"]["bottleneck"]) | set(sens["windows"]["bottleneck"])
        if tag.startswith("4TU"):
            bns.add(r["boundary"]["bottleneck"])
        ranks = set(sens["min_visits"]["ranking_top3"]) | set(sens["windows"]["ranking_top3"])
        where = "minimum-visit thresholds and time windows" + (" and boundary cleanup" if tag.startswith("4TU")
                                                              else "")
        out.append(f"- Robustness, {tag}: the bottleneck is "
                   + (f"**stable** ({next(iter(bns))}) across {where}."
                      if len(bns) == 1 else f"**not stable**: {', '.join(sorted(map(str, bns)))}.")
                   + (" The whole top-3 ranking is unchanged too." if len(ranks) == 1 else
                      " Lower-ranked stages do change places (see the sensitivity tables)."))
    out += [
        "", "## 6. Limitations", "",
        "- The 4TU log validates the METHOD on real data. It does not prove our sheet-metal numbers.",
        "- 4TU has no due dates, materials or prices, so lateness and cost analysis are internal only.",
        "- 4TU times are clock hours (no shift calendar): waits include nights and weekends; utilisation is on "
        "a 24/7 basis and therefore low.",
        "- 4TU has no planned routing, so its conformance reference is the chosen discovered model; that "
        "measures how regular the shop is, not compliance with a procedure.",
        "- The shop's strict reference route flags every legitimate part-family route difference and every "
        "rework loop as a deviation, by design.",
        "- Wait before the first visit of a case is unknown (no release timestamp in 4TU) and set to 0.",
        "- Token-based replay fitness/precision are approximations; alignments are exact but slower and are "
        "used for conformance only.",
        f"- Alignments are capped at {ALIGN_TRACE_LIMIT_S:.0f} s per trace: A* does not finish on the longest "
        "4TU work orders (up to 96 steps) against a loop-heavy model. Those cases are counted as 'not aligned' "
        "and are still covered by the token-replay fitness.",
        "- Soundness: Inductive Miner nets are sound by construction (process tree); Alpha and Heuristics nets "
        f"are checked with Woflan, capped at {SOUNDNESS_TIMEOUT_S} s (a timeout counts as not proven sound).",
        "",
    ]
    return "\n".join(out)


if __name__ == "__main__":
    import sys
    s = run_benchmark(sys.argv[1] if len(sys.argv) > 1 else RESULTS_DIR)
    print(json.dumps(s, indent=2, default=str))
