"""Process Mining Lab engine (Person B): discovery, conformance, performance, resources, root cause.

Everything here is plain Python/PM4Py/pandas with no Streamlit, so it can be tested and reused.
All durations are WORKING hours (factory.yaml shift_hours_per_day), like the rest of the app.

The three questions of process mining, and where they are answered:
  1. Discovery   - what does the process really look like?      discover(), ALGORITHMS
  2. Conformance - does it follow the documented procedure?     reference_model(), alignment_diagnostics(),
                                                                  token_replay_diagnostics(), timing_deviations()
  3. Enhancement - where is time lost, who hands work to whom,
                   what makes orders late?                       performance_edges(), resource_*(), root_causes()

Models are drawn as Graphviz DOT text (st.graphviz_chart renders it in the browser; no Graphviz install).
"""
from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from factory.sim import load_config  # noqa: E402
from process_mining.analysis import add_timing, load_event_log, load_orders  # noqa: E402

THIN_MM = 1.5
EXTERNAL = {"Supplier", "Vendor"}


def _pm4py():
    import pm4py
    from pm4py.util import constants
    constants.SHOW_PROGRESS_BAR = False      # no tqdm bars in the server log
    return pm4py


# =========================================================================== event log + case table

def part_family(part_name: str) -> str:
    from data.generate_history import PART_FAMILY
    welded, hardware = PART_FAMILY.get(part_name, (True, True))
    return {(True, True): "Welded + inserts", (True, False): "Welded",
            (False, True): "Formed + inserts", (False, False): "Formed only"}[(welded, hardware)]


def history_log() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The 300-order simulated history: (events, cases)."""
    ev, orders = load_event_log(), load_orders()
    cases = pd.DataFrame({
        "case_id": orders["order_id"], "customer": orders["customer"], "part_name": orders["part_name"],
        "part_family": orders["part_name"].map(part_family), "material": orders["material"],
        "thickness_mm": orders["thickness_mm"], "is_rush": orders["is_rush"].astype(bool),
        "on_time": orders["on_time"].astype(bool), "rework_count": orders["rework_count"],
        "release": orders["release_date"], "due": orders["due_date"], "completed": orders["completion_date"],
    })
    return ev, _finish_cases(cases, ev)


def real_log() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The REAL 4TU machining job-shop log (Levy 2014), the app's primary log: (events, cases).
    Clock hours. Loader and preprocessing: process_mining.benchmark.load_4tu. The log has no customers,
    materials or due dates: due = release + P75 lead time of the part type (factory.promise_4tu.due_date_rule)."""
    from factory import promise_4tu as p4
    ev = p4.log().copy()
    ev["arrival_time"] = ev["start_time"] - pd.to_timedelta(ev["wait_h"], unit="h")
    c = p4.cases()
    cases = pd.DataFrame({
        "case_id": c.index, "customer": "not in log", "part_name": c["part"].values,
        "part_family": c["part"].values, "material": "n/a", "thickness_mm": float("nan"), "is_rush": False,
        "on_time": c["on_time"].values, "rework_count": c["rework_visits"].astype(int).values,
        "release": c["release"].values, "due": c["due"].values, "completed": c["finish"].values,
    })
    return ev, _finish_cases(cases, ev)


def live_log(con=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Project managers' real updates from the portal: (events, cases). Cases may still be running."""
    from portal import store
    con = con or store.connect()
    raw = store.event_log(con)
    ev = add_timing(raw) if not raw.empty else raw.assign(arrival_time=None, wait_h=0.0, process_h=0.0,
                                                          external=False)
    rows = []
    for p in store.projects_for(con, {"role": "factory_manager"}):
        rows.append({
            "case_id": p["project_id"], "customer": p["customer_name"], "part_name": p["part_name"],
            "part_family": part_family(p["part_name"]), "material": p["grade"],
            "thickness_mm": p["thickness_mm"], "is_rush": bool(p["is_rush"]),
            "on_time": p["expected_date"] <= p["promised_date"],
            "rework_count": int(ev.loc[ev["case_id"] == p["project_id"], "is_rework"].sum()) if len(ev) else 0,
            "release": pd.to_datetime(p["created_at"]), "due": pd.to_datetime(p["promised_date"]),
            "completed": pd.NaT if p["status"] != "Completed" else pd.to_datetime(p["updated_at"]),
        })
    return ev, _finish_cases(pd.DataFrame(rows), ev)


def _finish_cases(cases: pd.DataFrame, ev: pd.DataFrame) -> pd.DataFrame:
    if cases.empty:
        return cases
    cases = cases.copy()
    cases["thickness_band"] = cases["thickness_mm"].map(
        lambda t: "unknown" if pd.isna(t) else ("thin (<= 1.5 mm)" if t <= THIN_MM else "thick (> 1.5 mm)"))
    cases["outcome"] = cases["on_time"].map({True: "On time", False: "Late"})
    if len(ev):
        # Outside turnaround (supplier, vendor) is not value-adding work in our shop: count it as waiting.
        e = ev.assign(work=ev["process_h"].where(~ev["external"], 0.0),
                      idle=ev["wait_h"] + ev["process_h"].where(ev["external"], 0.0))
        span = e.groupby("case_id").agg(first=("start_time", "min"), last=("end_time", "max"),
                                        wait_h=("idle", "sum"), work_h=("work", "sum"),
                                        events=("activity", "size"))
        cases = cases.merge(span, left_on="case_id", right_index=True, how="left")
        shift = load_config()["shift_hours_per_day"]
        cases["lead_days"] = (cases["last"] - cases["first"]).dt.total_seconds() / 86400
        cases["flow_efficiency"] = cases["work_h"] / (cases["work_h"] + cases["wait_h"]).where(lambda s: s > 0)
        cases["lead_working_h"] = cases["lead_days"] * shift
        variants = variant_of_cases(ev)
        cases["variant"] = cases["case_id"].map(variants)
        steps = cases["variant"].fillna("").str.split(" → ")
        cases["skipped_review"] = steps.map(lambda s: "Engineering Review" not in s)
        cases["skipped_inspection"] = steps.map(lambda s: bool(s[0]) and "Quality Inspection" not in s
                                                and "Packing and Shipping" in s)
        cases["bend_before_deburr"] = steps.map(
            lambda s: "CNC Bending" in s and "Deburring" in s and s.index("CNC Bending") < s.index("Deburring"))
        cases["polish_after_passivation"] = steps.map(
            lambda s: "Passivation" in s and "Grinding and Polishing" in s[s.index("Passivation"):]
            and not any(a == "TIG Welding" for a in s[s.index("Passivation"):]))
    return cases


@dataclass(frozen=True)
class LogFilter:
    """Filters applied before mining. Empty tuple = no filter on that attribute."""
    materials: tuple[str, ...] = ()
    families: tuple[str, ...] = ()
    rush: str = "All"                 # All | Rush only | Normal only
    outcome: str = "All"              # All | Late only | On time only
    thickness: str = "All"            # All | thin (<= 1.5 mm) | thick (> 1.5 mm)
    variant_coverage: float = 1.0     # keep the most frequent variants covering this share of cases
    start: str | None = None          # ISO date, case released on/after
    end: str | None = None            # ISO date, case released on/before


def apply_filter(ev: pd.DataFrame, cases: pd.DataFrame, f: LogFilter) -> tuple[pd.DataFrame, pd.DataFrame]:
    c = cases
    if f.materials:
        c = c[c["material"].isin(f.materials)]
    if f.families:
        c = c[c["part_family"].isin(f.families)]
    if f.rush != "All":
        c = c[c["is_rush"] == (f.rush == "Rush only")]
    if f.outcome != "All":
        c = c[c["on_time"] == (f.outcome == "On time only")]
    if f.thickness != "All":
        c = c[c["thickness_band"] == f.thickness]
    if f.start:
        c = c[pd.to_datetime(c["release"]) >= pd.Timestamp(f.start)]
    if f.end:
        c = c[pd.to_datetime(c["release"]) <= pd.Timestamp(f.end) + pd.Timedelta(days=1)]
    if f.variant_coverage < 1.0 and "variant" in c and len(c):
        counts = c["variant"].value_counts()
        keep = counts.index[(counts.cumsum() / counts.sum()).shift(fill_value=0) < f.variant_coverage]
        c = c[c["variant"].isin(keep)]
    return ev[ev["case_id"].isin(c["case_id"])], c


def to_pm4py(ev: pd.DataFrame) -> pd.DataFrame:
    """PM4Py's standard column names (XES keys): case:concept:name, concept:name, time:timestamp, org:resource."""
    pm4py = _pm4py()
    d = ev[["case_id", "activity", "start_time", "end_time", "resource"]].rename(columns={"resource": "org:resource"})
    return pm4py.format_dataframe(d.copy(), case_id="case_id", activity_key="activity",
                                  timestamp_key="end_time", start_timestamp_key="start_time")


def log_summary(ev: pd.DataFrame, cases: pd.DataFrame) -> dict:
    if ev.empty:
        return {"cases": len(cases), "events": 0, "activities": 0, "variants": 0, "resources": 0,
                "start": None, "end": None, "avg_lead_days": None, "rework_cases": 0}
    return {
        "cases": int(ev["case_id"].nunique()), "events": len(ev), "activities": int(ev["activity"].nunique()),
        "variants": int(cases["variant"].nunique()) if "variant" in cases else 0,
        "resources": int(ev["resource"].nunique()),
        "start": ev["start_time"].min(), "end": ev["end_time"].max(),
        "avg_lead_days": float(cases["lead_days"].mean()) if "lead_days" in cases else None,
        "rework_cases": int(ev.loc[ev["is_rework"], "case_id"].nunique()),
    }


# =========================================================================== variants

def variant_of_cases(ev: pd.DataFrame) -> pd.Series:
    """case_id -> variant label 'Order Entry → ... → Packing and Shipping'."""
    return ev.sort_values(["case_id", "start_time"]).groupby("case_id")["activity"].agg(" → ".join)


def variants_table(cases: pd.DataFrame) -> pd.DataFrame:
    """One row per trace variant, most frequent first: cases, share, cumulative share, outcomes."""
    if cases.empty or "variant" not in cases:
        return pd.DataFrame()
    g = cases.groupby("variant")
    t = pd.DataFrame({
        "cases": g.size(), "on_time": g["on_time"].mean(), "avg_lead_days": g["lead_days"].mean(),
        "rework": g["rework_count"].apply(lambda s: (s > 0).mean()),
        "flow_efficiency": g["flow_efficiency"].mean(),
    }).sort_values("cases", ascending=False)
    t["share"] = t["cases"] / t["cases"].sum()
    t["cumulative"] = t["share"].cumsum()
    t["steps"] = [v.count("→") + 1 for v in t.index]
    t.insert(0, "id", [f"V{i + 1}" for i in range(len(t))])
    return t


def variant_diff(variant: str, reference: list[str]) -> str:
    """Short description of how a variant differs from the reference route."""
    steps = variant.split(" → ")
    missing = [s for s in reference if s not in steps]
    repeated = sorted({s for s in steps if steps.count(s) > 1})
    order = [s for s in steps if s in reference]
    dedup = list(dict.fromkeys(order))
    swapped = dedup != [s for s in reference if s in dedup]
    bits = []
    if missing:
        bits.append("skips " + ", ".join(missing))
    if repeated:
        bits.append("repeats " + ", ".join(repeated))
    if swapped:
        bits.append("different order")
    return "; ".join(bits) or "standard route"


# =========================================================================== discovery

@dataclass
class Algorithm:
    key: str
    name: str
    family: str
    how: str
    strengths: str
    weaknesses: str
    params: dict = field(default_factory=dict)   # name -> (label, min, max, default, step, help)


ALGORITHMS: dict[str, Algorithm] = {a.key: a for a in [
    Algorithm(
        "dfg", "Directly-Follows Graph (DFG)", "Graph",
        "Counts how often activity B comes right after activity A in a case, and draws every such pair as an "
        "arrow. This is what commercial tools (Celonis, Disco, Signavio) show as the 'process map'.",
        "Very fast, easy to read, shows frequencies and waiting times directly on the arrows.",
        "Not a formal model: it can't express choices vs. parallelism, and with many variants it becomes a "
        "'spaghetti' map, which is why the activity and path sliders exist.",
        {"activities_pct": ("Activities shown (%)", 0.1, 1.0, 1.0, 0.05,
                            "Keep only the most frequent activities."),
         "paths_pct": ("Paths shown (%)", 0.05, 1.0, 1.0, 0.05,
                       "Keep only the most frequent arrows (like Disco's path slider).")}),
    Algorithm(
        "alpha", "Alpha Miner", "Petri net",
        "The first formal discovery algorithm (van der Aalst, 2004). From the log it derives ordering relations: "
        "A→B causal, A||B parallel, A#B never adjacent. It then builds places between maximal sets of "
        "causally related activities.",
        "Simple, explainable, the textbook basis of process discovery.",
        "No parameters and no noise handling. It struggles with short loops (rework) and skipped steps, so "
        "the model often can't replay the log (low fitness) or isn't even a sound workflow net.",
        {}),
    Algorithm(
        "heuristics", "Heuristics Miner", "Heuristics net → Petri net",
        "Computes a dependency score for each pair: (|A>B| − |B>A|) / (|A>B| + |B>A| + 1). Only arrows "
        "scoring above the dependency threshold are kept. Separate thresholds decide AND-splits (parallel) and "
        "length-two loops (A→B→A).",
        "Robust to noise and infrequent behaviour, because frequency decides what is kept. Good for real logs.",
        "Thresholds are a trade-off: too high and real but rare routes disappear (fitness drops), too low and "
        "the noise comes back.",
        {"dependency_threshold": ("Dependency threshold", 0.0, 1.0, 0.5, 0.05,
                                  "Minimum dependency score for an arrow to be kept."),
         "and_threshold": ("AND threshold", 0.0, 1.0, 0.65, 0.05,
                           "Above this, two outgoing arrows are treated as parallel (AND) not a choice (XOR)."),
         "loop_two_threshold": ("Length-2 loop threshold", 0.0, 1.0, 0.5, 0.05,
                                "Minimum score to model A→B→A loops (e.g. rework).")}),
    Algorithm(
        "inductive", "Inductive Miner (IMf)", "Process tree → Petri net",
        "Recursively splits the activities into blocks by finding a 'cut' in the directly-follows graph: "
        "sequence (→), exclusive choice (×), parallel (∧) or loop (↺). The infrequent variant (IMf) first "
        "drops arrows below the noise threshold.",
        "Always gives a sound, block-structured model (no deadlocks). The most used algorithm in research and "
        "in PM4Py/ProM. The noise threshold tunes fitness vs. precision.",
        "With noise = 0 it tends to over-generalise (a 'flower' model that allows almost anything).",
        {"noise_threshold": ("Noise threshold", 0.0, 0.5, 0.2, 0.05,
                             "Share of infrequent behaviour to ignore. 0 = keep everything (perfect fitness).")}),
]}


@dataclass
class Model:
    algorithm: str
    params: dict
    seconds: float
    net: object | None = None
    im: object | None = None
    fm: object | None = None
    tree: object | None = None
    heuristics: object | None = None
    dfg: tuple | None = None          # (dfg, start_activities, end_activities)


def discover(ev: pd.DataFrame, algorithm: str, params: dict | None = None) -> Model:
    pm4py = _pm4py()
    params = dict(params or {})
    log = to_pm4py(ev)
    t = time.perf_counter()
    m = Model(algorithm, params, 0.0)
    if algorithm == "dfg":
        dfg, sa, ea = pm4py.discover_dfg(log)
        if params.get("activities_pct", 1.0) < 1.0:
            dfg, sa, ea = pm4py.filter_dfg_activities_percentage(dfg, sa, ea, params["activities_pct"])
        if params.get("paths_pct", 1.0) < 1.0:
            dfg, sa, ea = pm4py.filter_dfg_paths_percentage(dfg, sa, ea, params["paths_pct"])
        m.dfg = (dfg, sa, ea)
    elif algorithm == "alpha":
        m.net, m.im, m.fm = pm4py.discover_petri_net_alpha(log)
    elif algorithm == "heuristics":
        kw = {k: params.get(k, ALGORITHMS["heuristics"].params[k][3]) for k in ALGORITHMS["heuristics"].params}
        m.heuristics = pm4py.discover_heuristics_net(log, **kw)
        m.net, m.im, m.fm = pm4py.discover_petri_net_heuristics(log, **kw)
    elif algorithm == "inductive":
        noise = params.get("noise_threshold", 0.2)
        m.tree = pm4py.discover_process_tree_inductive(log, noise_threshold=noise)
        m.net, m.im, m.fm = pm4py.convert_to_petri_net(m.tree)
    else:
        raise ValueError(f"Unknown algorithm {algorithm!r}")
    m.seconds = time.perf_counter() - t
    return m


# =========================================================================== model quality

def quality(ev: pd.DataFrame, model: Model) -> dict:
    """The four quality dimensions of a discovered model (token-based replay):
    fitness (can the model replay the log?), precision (does it allow only what was seen?),
    generalization (will it fit future cases?), simplicity (how readable is it?), plus F1(fitness, precision)."""
    if model.net is None:
        return {}
    pm4py = _pm4py()
    log = to_pm4py(ev)
    n, im, fm = model.net, model.im, model.fm
    fit = pm4py.fitness_token_based_replay(log, n, im, fm)
    prec = pm4py.precision_token_based_replay(log, n, im, fm)
    gen = pm4py.generalization_tbr(log, n, im, fm)
    simp = pm4py.simplicity_petri_net(n, im, fm)
    f = fit["log_fitness"]
    return {"fitness": f, "fitting_cases": fit["percentage_of_fitting_traces"] / 100, "precision": prec,
            "generalization": gen, "simplicity": simp,
            "f1": 2 * f * prec / (f + prec) if f + prec else 0.0,
            "places": len(n.places), "transitions": len(n.transitions),
            "silent": sum(1 for t in n.transitions if t.label is None), "arcs": len(n.arcs)}


def compare_algorithms(ev: pd.DataFrame, settings: dict[str, dict] | None = None) -> pd.DataFrame:
    """Run every Petri-net algorithm with the given (or default) parameters and score each."""
    rows = []
    for key, algo in ALGORITHMS.items():
        if key == "dfg":
            continue
        params = (settings or {}).get(key) or {k: v[3] for k, v in algo.params.items()}
        m = discover(ev, key, params)
        q = quality(ev, m)
        rows.append({"algorithm": algo.name, "parameters": ", ".join(f"{k}={v}" for k, v in params.items()) or "-",
                     "seconds": round(m.seconds, 2), **q})
    return pd.DataFrame(rows).set_index("algorithm")


def noise_sweep(ev: pd.DataFrame, values=(0.0, 0.1, 0.2, 0.3, 0.4, 0.5)) -> pd.DataFrame:
    """Inductive Miner quality for a range of noise thresholds: the fitness/precision trade-off."""
    rows = []
    for v in values:
        q = quality(ev, discover(ev, "inductive", {"noise_threshold": v}))
        rows.append({"noise_threshold": v, **{k: q[k] for k in ("fitness", "precision", "generalization",
                                                                 "simplicity", "f1", "transitions")}})
    return pd.DataFrame(rows)


def dependency_sweep(ev: pd.DataFrame, values=(0.3, 0.5, 0.7, 0.8, 0.9, 0.95, 0.99)) -> pd.DataFrame:
    """Heuristics Miner quality for a range of dependency thresholds."""
    rows = []
    for v in values:
        q = quality(ev, discover(ev, "heuristics", {"dependency_threshold": v}))
        rows.append({"dependency_threshold": v, **{k: q[k] for k in ("fitness", "precision", "generalization",
                                                                      "simplicity", "f1", "transitions")}})
    return pd.DataFrame(rows)


# =========================================================================== conformance

# The documented procedure (SOP), written as a process tree:
#   -> sequence, X exclusive choice (tau = skip), * loop (do, redo).
# Engineering Review may be skipped (repeat orders), Hardware Insertion and TIG Welding depend on the part,
# and a failed inspection sends the part back through welding/grinding/passivation.
REFERENCE_TREE = (
    "->( 'Order Entry', X( 'Engineering Review', tau ), 'Material Procurement', 'Laser Cutting', "
    "'Deburring', 'CNC Bending', X( 'Hardware Insertion', tau ), "
    "*( ->( X( 'TIG Welding', tau ), 'Grinding and Polishing', 'Passivation', 'Quality Inspection' ), tau ), "
    "'Packing and Shipping' )"
)
REFERENCE_ROUTE = [s["name"] for s in load_config()["stages"]]


def reference_model() -> Model:
    pm4py = _pm4py()
    from pm4py.objects.process_tree.utils.generic import parse
    tree = parse(REFERENCE_TREE)
    net, im, fm = pm4py.convert_to_petri_net(tree)
    return Model("reference", {}, 0.0, net=net, im=im, fm=fm, tree=tree)


def alignment_diagnostics(ev: pd.DataFrame, model: Model) -> pd.DataFrame:
    """Optimal alignments (A* search): for each case, the cheapest way to match the trace to a model run.
    'Log move' = the case did something the model doesn't allow; 'model move' = the model required a step
    the case skipped. Returns one row per case with fitness, cost and the deviations."""
    pm4py = _pm4py()
    log = pm4py.convert_to_event_log(to_pm4py(ev))
    res = pm4py.conformance_diagnostics_alignments(log, model.net, model.im, model.fm)
    rows = []
    for trace, r in zip(log, res):
        log_moves, model_moves = [], []
        for lg, md in r["alignment"]:
            if md == ">>":
                log_moves.append(lg)
            elif lg == ">>" and md is not None:
                model_moves.append(md)
        rows.append({"case_id": trace.attributes["concept:name"], "fitness": r["fitness"], "cost": r["cost"],
                     "is_fit": not log_moves and not model_moves,
                     "unexpected": log_moves, "skipped": model_moves,
                     "moves": [(lg, md) for lg, md in r["alignment"]]})
    return pd.DataFrame(rows)


def deviation_counts(diag: pd.DataFrame) -> pd.DataFrame:
    """How many cases show each deviation, e.g. 'Skipped: Quality Inspection'."""
    rows = []
    for _, r in diag.iterrows():
        for a in set(r["unexpected"]):
            rows.append(("Unexpected (log move)", a, r["case_id"]))
        for a in set(r["skipped"]):
            rows.append(("Skipped (model move)", a, r["case_id"]))
    if not rows:
        return pd.DataFrame(columns=["type", "activity", "cases", "share"])
    d = pd.DataFrame(rows, columns=["type", "activity", "case_id"])
    t = d.groupby(["type", "activity"])["case_id"].nunique().rename("cases").reset_index()
    t["share"] = t["cases"] / diag["case_id"].nunique()
    return t.sort_values("cases", ascending=False).reset_index(drop=True)


def token_replay_diagnostics(ev: pd.DataFrame, model: Model) -> pd.DataFrame:
    """Token-based replay: play each trace on the Petri net, counting tokens that had to be invented
    (missing) or were left over (remaining). Faster than alignments, less exact about *where*."""
    pm4py = _pm4py()
    log = pm4py.convert_to_event_log(to_pm4py(ev))
    res = pm4py.conformance_diagnostics_token_based_replay(log, model.net, model.im, model.fm)
    return pd.DataFrame([{
        "case_id": t.attributes["concept:name"], "fit": r["trace_is_fit"], "fitness": r["trace_fitness"],
        "missing_tokens": r["missing_tokens"], "remaining_tokens": r["remaining_tokens"],
        "produced_tokens": r["produced_tokens"], "consumed_tokens": r["consumed_tokens"],
    } for t, r in zip(log, res)])


def timing_deviations(ev: pd.DataFrame, zeta: float = 2.0) -> pd.DataFrame:
    """Temporal profile conformance: for every pair of activities (A before B in a case) learn the mean
    and standard deviation of the time between them, then flag pairs more than `zeta` standard
    deviations away from the mean. Returns one row per flagged pair."""
    pm4py = _pm4py()
    log = to_pm4py(ev)
    profile = pm4py.discover_temporal_profile(log)
    res = pm4py.conformance_temporal_profile(log, profile, zeta=zeta)
    shift = load_config()["shift_hours_per_day"]
    to_h = shift / 24 / 3600
    case_ids = log.groupby("case:concept:name", sort=False)["@@case_index"].first().sort_values().index
    rows = []
    for cid, devs in zip(case_ids, res):
        for a, b, secs, score in devs:
            mean, std = profile[(a, b)]
            rows.append({"case_id": cid, "from": a, "to": b, "hours": secs * to_h,
                         "usual_hours": mean * to_h, "std_hours": std * to_h, "z": score})
    return pd.DataFrame(rows, columns=["case_id", "from", "to", "hours", "usual_hours", "std_hours", "z"])


# =========================================================================== performance

def performance_edges(ev: pd.DataFrame) -> pd.DataFrame:
    """Directly-follows pairs with how often they occur and the waiting time between them
    (start of B − end of A, working hours). This is the 'performance DFG'."""
    if ev.empty:
        return pd.DataFrame(columns=["from", "to", "count", "mean_wait_h", "median_wait_h", "p90_wait_h"])
    e = ev.sort_values(["case_id", "start_time"])
    nxt = e.groupby("case_id").shift(-1)
    pairs = pd.DataFrame({"from": e["activity"], "to": nxt["activity"], "wait_h": nxt["wait_h"]}).dropna(
        subset=["to"])
    g = pairs.groupby(["from", "to"])["wait_h"]
    return pd.DataFrame({"count": g.size(), "mean_wait_h": g.mean(), "median_wait_h": g.median(),
                         "p90_wait_h": g.quantile(0.9)}).reset_index().sort_values("count", ascending=False)


def activity_stats(ev: pd.DataFrame) -> pd.DataFrame:
    """Per activity: visits, cases, waiting and working time, rework visits."""
    g = ev.groupby("activity")
    t = pd.DataFrame({"visits": g.size(), "cases": g["case_id"].nunique(), "avg_wait_h": g["wait_h"].mean(),
                      "p90_wait_h": g["wait_h"].quantile(0.9), "avg_work_h": g["process_h"].mean(),
                      "rework_visits": g["is_rework"].sum()})
    t["rework_share"] = t["rework_visits"] / t["visits"]
    order = [a for a in REFERENCE_ROUTE if a in t.index] + [a for a in t.index if a not in REFERENCE_ROUTE]
    return t.reindex(order)


# =========================================================================== resources

def resource_stats(ev: pd.DataFrame) -> pd.DataFrame:
    """Per resource (machine, supplier, vendor or person): events, busy hours and utilisation over the log span."""
    if ev.empty:
        return pd.DataFrame()
    span_h = (ev["end_time"].max() - ev["start_time"].min()).total_seconds() / 3600 * \
        load_config()["shift_hours_per_day"] / 24
    g = ev.groupby("resource")
    t = pd.DataFrame({"activity": g["activity"].agg(lambda s: ", ".join(sorted(s.unique()))),
                      "events": g.size(), "cases": g["case_id"].nunique(), "busy_h": g["process_h"].sum(),
                      "avg_wait_before_h": g["wait_h"].mean(), "rework_events": g["is_rework"].sum()})
    t["external"] = t.index.isin(EXTERNAL)
    t["utilisation"] = (t["busy_h"] / span_h).where(~t["external"])
    return t.sort_values("busy_h", ascending=False)


def handover_network(ev: pd.DataFrame, min_count: int = 1) -> pd.DataFrame:
    """Handover of work: how often resource A finishes a step and resource B does the next step of the same
    case (PM4Py's social-network metric, as counts)."""
    if ev.empty:
        return pd.DataFrame(columns=["from", "to", "count"])
    e = ev.sort_values(["case_id", "start_time"])
    nxt = e.groupby("case_id")["resource"].shift(-1)
    h = pd.DataFrame({"from": e["resource"], "to": nxt}).dropna()
    h = h[h["from"] != h["to"]]
    t = h.value_counts().rename("count").reset_index()
    return t[t["count"] >= min_count]


def handover_pm4py(ev: pd.DataFrame, beta: int = 0) -> dict:
    """PM4Py's own handover-of-work network (relative weights). beta > 0 also counts indirect handovers."""
    pm4py = _pm4py()
    sna = pm4py.discover_handover_of_work_network(to_pm4py(ev), beta=beta)
    return dict(sna.connections)


# =========================================================================== root cause

ROOT_CAUSE_ATTRIBUTES = {"material": "Material", "part_family": "Part family", "thickness_band": "Sheet thickness",
                         "is_rush": "Rush order", "had_rework": "Had rework",
                         "skipped_review": "Skipped Engineering Review",
                         "skipped_inspection": "Shipped without inspection",
                         "bend_before_deburr": "Bent before deburring",
                         "polish_after_passivation": "Re-polished after passivation",
                         "customer": "Customer"}


def root_causes(cases: pd.DataFrame, min_cases: int = 10) -> pd.DataFrame:
    """For each attribute value: cases, late rate, and lift = late rate / overall late rate.
    Lift > 1 means this group is late more often than average: a candidate root cause."""
    if cases.empty:
        return pd.DataFrame()
    c = cases.copy()
    c["late"] = ~c["on_time"]
    c["had_rework"] = c["rework_count"] > 0
    overall = c["late"].mean()
    rows = []
    for col, label in ROOT_CAUSE_ATTRIBUTES.items():
        if col not in c:
            continue
        for value, grp in c.groupby(col):
            if len(grp) < min_cases:
                continue
            rate = grp["late"].mean()
            shown = {"True": "yes", "False": "no"}.get(str(value), str(value))
            rows.append({"attribute": label, "value": shown, "cases": len(grp), "late_rate": rate,
                         "lift": rate / overall if overall else 0.0,
                         "avg_lead_days": grp["lead_days"].mean() if "lead_days" in grp else None})
    return pd.DataFrame(rows).sort_values("lift", ascending=False).reset_index(drop=True)


# =========================================================================== drawing (Graphviz DOT)

def _q(s: str) -> str:
    return '"' + str(s).replace('"', '\\"') + '"'


def _heat(v: float, vmax: float) -> str:
    """White -> orange -> red fill for a value relative to vmax."""
    x = max(0.0, min(1.0, v / vmax)) if vmax > 0 else 0.0
    return f"#ff{int(255 - 140 * x):02x}{int(255 - 215 * x):02x}"


_DOT_HEAD = ['bgcolor="transparent"', 'node [fontname="Helvetica", fontsize=10]',
             'edge [fontname="Helvetica", fontsize=9, color="#7a7a7a", fontcolor="#7a7a7a"]']


def petri_to_dot(model: Model, frequency: dict[str, int] | None = None,
                 problems: dict[str, int] | None = None, rankdir: str = "LR") -> str:
    """Petri net: circles are places (the initial one holds a token), boxes are transitions (activities),
    small black boxes are silent transitions (τ). Optional: activity frequency in labels and
    conformance problems (red border + count)."""
    net, im, fm = model.net, model.im, model.fm
    frequency, problems = frequency or {}, problems or {}
    vmax = max(frequency.values(), default=0)
    ids = {}
    lines = ["digraph PN {", f"rankdir={rankdir}; nodesep=0.25; ranksep=0.35;", *_DOT_HEAD]
    for i, p in enumerate(net.places):
        ids[p] = f"p{i}"
        label = "●" if p in im else ("◉" if p in fm else "")
        fill = "#2e7d32" if p in im else ("#c62828" if p in fm else "white")
        font = "white" if p in im or p in fm else "black"
        lines.append(f'p{i} [shape=circle, width=0.3, fixedsize=true, label="{label}", style=filled, '
                     f'fillcolor="{fill}", fontcolor="{font}"];')
    for i, t in enumerate(net.transitions):
        ids[t] = f"t{i}"
        if t.label is None:
            lines.append(f't{i} [shape=box, width=0.15, height=0.35, label="", style=filled, fillcolor="#333333"];')
            continue
        n = frequency.get(t.label)
        bad = problems.get(t.label, 0)
        label = t.label + (f"\\n{n}" if n is not None else "") + (f"\\n⚠ {bad} deviations" if bad else "")
        fill = _heat(n, vmax) if n is not None else "#e8f0fe"
        border = ', color="#c62828", penwidth=2.5' if bad else ""
        lines.append(f't{i} [shape=box, style="rounded,filled", fillcolor="{fill}", label={_q(label)}{border}];')
    for a in net.arcs:
        lines.append(f"{ids[a.source]} -> {ids[a.target]};")
    lines.append("}")
    return "\n".join(lines)


_OP_SYMBOL = {"->": "→\nsequence", "X": "×\nchoice", "+": "∧\nparallel", "*": "↺\nloop", "O": "∨\nor"}


def tree_to_dot(tree) -> str:
    """Process tree: operator nodes (→ sequence, × choice, ∧ parallel, ↺ loop) with activities as leaves."""
    lines = ["digraph PT {", "rankdir=TB; nodesep=0.15; ranksep=0.3;", *_DOT_HEAD]
    counter = [0]

    def walk(node) -> str:
        nid = f"n{counter[0]}"
        counter[0] += 1
        if node.operator is None:
            if node.label is None:
                lines.append(f'{nid} [shape=box, style=filled, fillcolor="#333333", fontcolor=white, label="τ"];')
            else:
                lines.append(f'{nid} [shape=box, style="rounded,filled", fillcolor="#e8f0fe", label={_q(node.label)}];')
        else:
            sym = _OP_SYMBOL.get(str(node.operator), str(node.operator)).replace("\n", "\\n")
            lines.append(f'{nid} [shape=circle, style=filled, fillcolor="#fff3cd", label="{sym}", fontsize=9];')
            for child in node.children:
                lines.append(f"{nid} -> {walk(child)};")
        return nid

    walk(tree)
    lines.append("}")
    return "\n".join(lines)


def heuristics_to_dot(hn, rankdir: str = "LR") -> str:
    """Heuristics net: activity boxes with frequencies, arrows labelled dependency score / count."""
    lines = ["digraph HN {", f"rankdir={rankdir}; nodesep=0.3; ranksep=0.3;", *_DOT_HEAD]
    occ = hn.activities_occurrences
    vmax = max(occ.values(), default=1)
    for a in hn.nodes:
        lines.append(f'{_q(a)} [shape=box, style="rounded,filled", fillcolor="{_heat(occ.get(a, 0), vmax)}", '
                     f'label={_q(f"{a}\\n{occ.get(a, 0)}")}];')
    for a, node in hn.nodes.items():
        for other, edges in node.output_connections.items():
            for e in edges:
                dep = hn.dependency_matrix.get(a, {}).get(other.node_name, 0)
                lines.append(f'{_q(a)} -> {_q(other.node_name)} [label="{dep:.2f} / {e.repr_value}"];')
    lines.append('start [shape=circle, label="", style=filled, fillcolor="#2e7d32", width=0.25];')
    lines.append('end [shape=doublecircle, label="", style=filled, fillcolor="#c62828", width=0.2];')
    for a in hn.start_activities[0] if isinstance(hn.start_activities, list) else hn.start_activities:
        lines.append(f"start -> {_q(a)};")
    for a in hn.end_activities[0] if isinstance(hn.end_activities, list) else hn.end_activities:
        lines.append(f"{_q(a)} -> end;")
    lines.append("}")
    return "\n".join(lines)


def dfg_to_dot(edges: pd.DataFrame, acts: pd.DataFrame, metric: str = "frequency",
               start: dict | None = None, end: dict | None = None, rankdir: str = "TB") -> str:
    """Process map from performance_edges() and activity_stats(). metric = 'frequency' (arrow thickness and
    node colour by count) or 'performance' (arrow label and node colour by waiting time)."""
    lines = ["digraph DFG {", f"rankdir={rankdir}; nodesep=0.3; ranksep=0.3;", *_DOT_HEAD]
    perf = metric == "performance"
    nodes = set(edges["from"]) | set(edges["to"]) | set(start or {}) | set(end or {})
    acts = acts.reindex([a for a in acts.index if a in nodes])
    vmax = float(acts["avg_wait_h"].max() if perf else acts["visits"].max()) if len(acts) else 1.0
    for a, r in acts.iterrows():
        val = r["avg_wait_h"] if perf else r["visits"]
        sub = f"wait {r['avg_wait_h']:.1f} h · work {r['avg_work_h']:.1f} h" if perf else f"{int(r['visits'])} visits"
        lines.append(f'{_q(a)} [shape=box, style="rounded,filled", fillcolor="{_heat(val, vmax)}", '
                     f'label={_q(f"{a}\\n{sub}")}];')
    cmax = float(edges["count"].max()) if len(edges) else 1.0
    wmax = float(edges["mean_wait_h"].max()) if len(edges) else 1.0
    order = {a: i for i, a in enumerate(REFERENCE_ROUTE)}
    for _, e in edges.iterrows():
        width = 0.6 + 3.5 * e["count"] / cmax
        label = f"{e['mean_wait_h']:.1f} h" if perf else f"{int(e['count'])}"
        back = order.get(e["to"], 99) <= order.get(e["from"], -1)
        color = "#e65100" if back else ("#c62828" if perf and e["mean_wait_h"] > 0.5 * wmax else "#7a7a7a")
        style = ", style=dashed, constraint=false" if back else ""
        lines.append(f'{_q(e["from"])} -> {_q(e["to"])} [label="{label}", penwidth={width:.1f}, '
                     f'color="{color}", fontcolor="{color}"{style}];')
    if start:
        lines.append('START [shape=circle, label="", style=filled, fillcolor="#2e7d32", width=0.25];')
        for a, n in start.items():
            lines.append(f'START -> {_q(a)} [label="{n}"];')
    if end:
        lines.append('END [shape=doublecircle, label="", style=filled, fillcolor="#c62828", width=0.2];')
        for a, n in end.items():
            lines.append(f'{_q(a)} -> END [label="{n}"];')
    lines.append("}")
    return "\n".join(lines)


def handover_to_dot(h: pd.DataFrame, rs: pd.DataFrame | None = None) -> str:
    """Social network: resources as nodes (coloured by utilisation), arrows = handovers of work."""
    lines = ["digraph SNA {", "rankdir=LR; nodesep=0.3; ranksep=0.5;", *_DOT_HEAD]
    cmax = float(h["count"].max()) if len(h) else 1.0
    for r in sorted(set(h["from"]) | set(h["to"])):
        util = rs.at[r, "utilisation"] if rs is not None and r in rs.index else None
        shape = "ellipse" if r in EXTERNAL else "box"
        fill = "#e0e0e0" if util is None or pd.isna(util) else _heat(util, 1.0)
        sub = "" if util is None or pd.isna(util) else f"\\n{util:.0%} busy"
        lines.append(f'{_q(r)} [shape={shape}, style="rounded,filled", fillcolor="{fill}", label={_q(r + sub)}];')
    for _, e in h.iterrows():
        lines.append(f'{_q(e["from"])} -> {_q(e["to"])} [label="{int(e["count"])}", '
                     f'penwidth={0.5 + 3 * e["count"] / cmax:.1f}];')
    lines.append("}")
    return "\n".join(lines)
