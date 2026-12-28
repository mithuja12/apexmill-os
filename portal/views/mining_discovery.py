"""Process Mining · Discovery: build a process model from the log with 5 algorithms and tune their parameters."""
import altair as alt
import pandas as pd
import streamlit as st

from portal import auth, ui
from process_mining import lab
from process_mining import mining as m

auth.require_role("factory_manager")
source, f, ev, cases = lab.filter_panel()

ui.header("Process Discovery", "Let the algorithm draw the process from the event log, with no model given "
          "in advance. Change the algorithm and its parameters and watch the model and its quality change.",
          "Process mining · 1 of 2")
lab.empty_guard(ev)
pm = ui.MiningPage("discover")

ui.explain("Models, and how a model is scored", """
Discovery algorithms produce different kinds of model:
- **Directly-follows graph (DFG)**: boxes and arrows with counts. Easy to read, but it can't tell a choice
  from parallel work.
- **Petri net**: *places* (circles) hold *tokens*; a *transition* (box) can fire when all its input places
  have a token. Formal and executable, so it can be replayed against the log. Black boxes are **silent (τ)**
  transitions, used to skip or loop.
- **Process tree**: a block structure of operators: **→** sequence, **×** exclusive choice, **∧** parallel,
  **↺** loop. Always sound (no deadlocks). The Inductive Miner produces this.
- **Heuristics net**: a DFG with only the arrows whose *dependency score* passes a threshold.

A discovered model is scored on **four quality dimensions**, which pull against each other:

| Dimension | Question | Too low means |
|---|---|---|
| **Fitness** | Can the model replay the cases in the log? | The model forbids things that really happen |
| **Precision** | Does it allow *only* what was seen? | The model is a 'flower' that allows anything |
| **Generalization** | Will it fit future cases, not just these? | Over-fitted to this log |
| **Simplicity** | Is it small and readable? | A spaghetti model nobody can use |

**F1** combines fitness and precision. Tuning a discovery algorithm means finding a good balance between them.
""")

tab_model, tab_compare, tab_tune = st.tabs(["🧭 Discover a model", "⚖️ Compare algorithms", "🎚️ Parameter sweep"])

# --------------------------------------------------------------------------- discover one model
with tab_model:
    left, right = st.columns([1, 3])
    with left:
        key = st.radio("Algorithm", list(m.ALGORITHMS), format_func=lambda k: m.ALGORITHMS[k].name,
                       key="disc_algo")
        algo = m.ALGORITHMS[key]
        params = {}
        if algo.params:
            st.markdown("**Parameters**")
        for p, (label, lo, hi, default, step, help_) in algo.params.items():
            params[p] = st.slider(label, lo, hi, default, step, help=help_, key=f"disc_{key}_{p}")
        if not algo.params:
            st.caption("This algorithm has no parameters: what you see is all it can do with this log.")
        st.markdown(f"**Output:** {algo.family}")
    with right:
        st.markdown(f"#### {algo.name}")
        c1, c2, c3 = st.columns(3)
        c1.markdown(f"**How it works**  \n{algo.how}")
        c2.markdown(f"**Strengths**  \n{algo.strengths}")
        c3.markdown(f"**Weaknesses**  \n{algo.weaknesses}")

    pt = lab.params_tuple(params)
    mod = lab.model(source, f, key, pt)
    freq = ev["activity"].value_counts().to_dict()

    if key == "dfg":
        dfg, sa, ea = mod.dfg
        edges = m.performance_edges(ev)
        edges = edges[[(a, b) in dfg for a, b in zip(edges["from"], edges["to"])]]
        acts = m.activity_stats(ev)
        view = st.segmented_control("Show", ["Frequency", "Performance"], default="Frequency", key="disc_dfg_view")
        st.caption("Frequency: arrow thickness = how many cases took that path. Performance: label = average "
                   "waiting time before the next step; red = slow. Dashed orange arrows go backwards (rework).")
        pm.finding(f"The directly-follows graph finds {len(dfg)} distinct hand-offs between "
                   f"{ev['activity'].nunique()} steps",
                   "Every arrow is a real 'B came right after A' seen in the log. Pick a Petri-net algorithm to "
                   "score the model on fitness and precision.", short=f"DFG · {len(dfg)} arrows", icon="🧭")
        st.graphviz_chart(m.dfg_to_dot(edges, acts, "performance" if view == "Performance" else "frequency",
                                       sa, ea), width="stretch")
        st.info(f"Showing {len(dfg)} of {len(m.performance_edges(ev))} arrows. A DFG isn't a formal model, so it "
                "isn't scored. Pick a Petri-net algorithm to see fitness and precision.")
    else:
        q = lab.quality(source, f, key, pt)
        short_name = algo.name.split(" (")[0]
        pm.finding(f"{short_name} replays {q['fitness']:.0%} of the log with {q['precision']:.0%} precision",
                   f"F1 {q['f1']:.2f} · {q['fitting_cases']:.0%} of cases fit perfectly · "
                   f"{q['transitions']} transitions ({q['silent']} silent). "
                   + ("High fitness but low precision: the model allows far more than really happens. "
                      if q["fitness"] - q["precision"] > 0.3 else
                      "A good balance: it explains the log without allowing much that never happens. "
                      if q["f1"] >= 0.85 else "Try the parameters on the left to improve the balance. "),
                   short=f"{short_name} · F1 {q['f1']:.2f}", icon="🧭")
        ui.kpis([
            ("Fitness", f"{q['fitness']:.2f}", "Share of the log's behaviour the model can replay (token replay)."),
            ("Precision", f"{q['precision']:.2f}", "How little extra behaviour the model allows."),
            ("Generalization", f"{q['generalization']:.2f}", "How well it should fit unseen cases."),
            ("Simplicity", f"{q['simplicity']:.2f}", "Arc-degree simplicity: fewer arcs per node is simpler."),
            ("F1", f"{q['f1']:.2f}", "Harmonic mean of fitness and precision."),
            ("Transitions", f"{q['transitions']}", f"Boxes in the Petri net, {q['silent']} of them silent (τ); "
                                                  f"plus {q['places']} places and {q['arcs']} arcs."),
        ], columns=6)
        st.caption(f"Fully fitting cases: {q['fitting_cases']:.0%} · silent transitions: {q['silent']} · "
                   f"discovered in {mod.seconds:.2f} s")
        views = ["Petri net"] + (["Process tree"] if mod.tree is not None else []) + \
            (["Heuristics net"] if mod.heuristics is not None else [])
        view = st.segmented_control("Show", views, default=views[0], key=f"disc_view_{key}")
        if view == "Process tree":
            st.caption("Read top-down: → do children left to right; × pick one; ∧ do all, any order; "
                       "↺ do the first child, then optionally the second and the first again (a loop).")
            st.graphviz_chart(m.tree_to_dot(mod.tree), width="stretch")
            st.code(str(mod.tree), language=None)
        elif view == "Heuristics net":
            st.caption("Arrow labels: dependency score / number of times B directly followed A.")
            st.graphviz_chart(m.heuristics_to_dot(mod.heuristics), width="stretch")
        else:
            st.caption("Green place = start (one token), red place = end. Box colour = how often the activity "
                       "occurs. Black boxes are silent τ transitions (skip or loop).")
            st.graphviz_chart(m.petri_to_dot(mod, freq), width="stretch")

# --------------------------------------------------------------------------- compare
with tab_compare:
    st.caption("Every Petri-net algorithm, default parameters, same filtered log. This is the classic "
               "fitness-vs-precision trade-off: no algorithm wins on everything.")
    comp = lab.comparison(source, f)
    long = comp[["fitness", "precision", "generalization", "simplicity", "f1"]].reset_index().melt(
        "algorithm", var_name="dimension", value_name="score")
    st.altair_chart(alt.Chart(long).mark_bar().encode(
        x=alt.X("dimension:N", title=None, sort=["fitness", "precision", "generalization", "simplicity", "f1"]),
        xOffset="algorithm:N", y=alt.Y("score:Q", scale=alt.Scale(domain=[0, 1])),
        color=alt.Color("algorithm:N", legend=alt.Legend(orient="bottom")),
        tooltip=["algorithm", "dimension", alt.Tooltip("score:Q", format=".2f")]).properties(height=320),
        width="stretch")
    st.dataframe(comp, width="stretch", column_config={
        c: st.column_config.ProgressColumn(c.capitalize(), min_value=0, max_value=1, format="%.2f")
        for c in ["fitness", "precision", "generalization", "simplicity", "f1"]} | {
        "fitting_cases": st.column_config.NumberColumn("Fitting cases", format="percent")})
    best = comp["f1"].idxmax()
    st.success(f"Best balance on this log: **{best}** (F1 {comp.at[best, 'f1']:.2f}). "
               f"Highest fitness: {comp['fitness'].idxmax()}; highest precision: {comp['precision'].idxmax()}.")

# --------------------------------------------------------------------------- sweep
with tab_tune:
    which = st.radio("Parameter", ["inductive", "heuristics"], horizontal=True, key="sweep_algo",
                     format_func=lambda k: {"inductive": "Inductive Miner · noise threshold",
                                            "heuristics": "Heuristics Miner · dependency threshold"}[k])
    sw = lab.sweep(source, f, which)
    xcol = "noise_threshold" if which == "inductive" else "dependency_threshold"
    long = sw.melt(xcol, ["fitness", "precision", "generalization", "simplicity", "f1"], "dimension", "score")
    st.altair_chart(alt.Chart(long).mark_line(point=True).encode(
        x=alt.X(f"{xcol}:Q", title=xcol.replace("_", " ")), y=alt.Y("score:Q", scale=alt.Scale(domain=[0, 1.02])),
        color="dimension:N", tooltip=[xcol, "dimension", alt.Tooltip("score:Q", format=".2f")]).properties(height=320),
        width="stretch")
    best = sw.loc[sw["f1"].idxmax()]
    st.info(f"Best F1 at {xcol.replace('_', ' ')} = **{best[xcol]:.2f}** (fitness {best['fitness']:.2f}, "
            f"precision {best['precision']:.2f}, {int(best['transitions'])} transitions). "
            + ("With noise 0 the model must allow every rare deviation, so precision collapses. Filtering a "
               "little noise gives a much tighter model for a small loss in fitness."
               if which == "inductive" else
               "Higher thresholds keep only strong dependencies: simpler and more precise models, until real "
               "but rare paths are dropped and fitness falls."))
    st.dataframe(sw.set_index(xcol).round(3), width="stretch")
