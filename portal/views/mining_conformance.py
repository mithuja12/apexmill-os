"""Process Mining · Conformance: does the shop floor follow the documented procedure?"""
import altair as alt
import pandas as pd
import streamlit as st

from portal import auth, ui
from process_mining import lab
from process_mining import mining as m

auth.require_role("factory_manager")
source, f, ev, cases = lab.filter_panel()

ui.header("Conformance Checking", "Compare what really happened with what should happen: the documented "
          "procedure (SOP) or a discovered model. Find which orders deviated, how, and whether it matters.",
          "Process mining · 2 of 2")
lab.empty_guard(ev)
pm = ui.MiningPage("conform")

ui.explain("Three ways to check conformance", """
- **Token-based replay**: play each case on the Petri net. When a step can't fire, a **missing** token is
  invented; tokens left over at the end are **remaining**. Fitness = 1 − (missing / consumed + remaining /
  produced) / 2. Fast, but it doesn't say exactly *what* went wrong.
- **Alignments**: an A* search for the cheapest way to line up each trace with some run of the model.
  - A **log move** means the case did something the model doesn't allow (an *unexpected* step).
  - A **model move** means the model required a step the case *skipped*.
  - A **synchronous move** means both agree.

  Slower, but exact. This is the state of the art in Celonis, ProM and PM4Py.
- **Temporal profile**: learn the usual time between every pair of activities (mean ± standard deviation),
  then flag cases whose timing is more than ζ standard deviations away. This catches problems that are
  *late* rather than *wrong*.
""")

c1, c2 = st.columns([2, 3])
if source == "4tu":
    st.info("The 4TU factory has no documented procedure (SOP) in the data, so cases are checked against the "
            "model discovered by the Inductive Miner (noise 0.3, chosen in the benchmark: highest F1 among sound "
            "models, ties to fewer arcs).")
against = c1.radio("Check against", ["inductive"] if source == "4tu" else ["reference", "inductive"],
                   horizontal=True, key=f"conf_against_{source}",
                   format_func={"reference": "Documented procedure (SOP)",
                                "inductive": "Discovered model (Inductive Miner)"}.get)
params = {}
if against == "inductive":
    params["noise_threshold"] = c2.slider("Noise threshold of the discovered model", 0.0, 0.5,
                                          0.3 if source == "4tu" else 0.2, 0.05, key=f"conf_noise_{source}")
pt = lab.params_tuple(params)
mod = lab.reference() if against == "reference" else lab.model(source, f, "inductive", pt)

with st.expander("🗺️ The model being checked against", expanded=False):
    if against == "reference":
        st.markdown("The factory's documented procedure, written as a process tree. Engineering Review is "
                    "optional (repeat orders), Hardware Insertion and TIG Welding depend on the part, and a "
                    "failed inspection loops back through welding, grinding and passivation.")
        st.code(m.REFERENCE_TREE, language=None)
    t1, t2 = st.tabs(["Process tree", "Petri net"])
    with t1:
        st.graphviz_chart(m.tree_to_dot(mod.tree), width="stretch")
    with t2:
        st.graphviz_chart(m.petri_to_dot(mod), width="stretch")

tab_al, tab_tbr, tab_time = st.tabs(["🎯 Alignments", "🪙 Token-based replay", "⏱️ Timing (temporal profile)"])

# --------------------------------------------------------------------------- alignments
with tab_al:
    saved_view = (source == "4tu" and not lab.alignments_saved(source, f, against, pt)
                  and not st.session_state.get("conf_run_align"))
    diag = None   # set only when alignments are run live (the token-replay tab compares with them)
    if saved_view:
        # Live alignments on all 225 real orders take many minutes, so the page opens with the result
        # the benchmark saved (benchmark_results/, same model: Inductive Miner, noise 0.3).
        import json
        from pathlib import Path
        bench = Path(__file__).resolve().parents[2] / "benchmark_results"
        conf = json.loads((bench / "summary.json").read_text())["4tu"]["conformance"]
        dev = pd.read_csv(bench / "4tu_deviations.csv")
        top = dev.iloc[0]
        pm.finding(f"{conf['fully_fitting_share']:.0%} of orders follow the discovered model exactly",
                   f"Most common deviation: {int(top['cases'])} orders ({top['share']:.0%}) skipped "
                   f"<b>{top['activity']}</b>.",
                   short=f"{conf['fully_fitting_share']:.0%} conform · top: {top['activity']}", icon="🎯")
        ui.kpis([
            ("Fitness (alignments)", f"{conf['avg_trace_fitness']:.2f}",
             "How well each order's steps fit the model, averaged over orders (1 = perfect)."),
            ("Fitness (token replay)", f"{conf['token_replay_log_fitness']:.2f}",
             "The faster, rougher measure; it is more forgiving than alignments."),
            ("Orders that deviate", f"{conf['deviating_cases']}", "Orders with at least one skipped or extra step."),
            ("Orders aligned", f"{conf['aligned_cases']} of {conf['cases']}",
             "The rest had very long routes and hit the time limit per order."),
        ])
        st.markdown("**Most common deviations**")
        st.dataframe(dev.head(10).rename(columns={"type": "Deviation", "activity": "Step", "cases": "Orders",
                                                  "share": "Share"}),
                     hide_index=True, width="stretch",
                     column_config={"Share": st.column_config.NumberColumn(format="percent")})
        default = against == "inductive" and dict(pt).get("noise_threshold") == 0.3 and f == m.LogFilter()
        st.caption("Saved result from the benchmark run (Inductive Miner, noise 0.3, all orders)."
                   + ("" if default else " **It doesn't reflect the settings or filters you changed: press the "
                                         "button to align with them.**")
                   + " Running alignments live on every order takes several minutes; the result is then kept "
                     "and opens instantly next time.")
        if st.button("Run alignments live", key="conf_run_align_btn"):
            st.session_state["conf_run_align"] = True
            st.rerun()
    else:
        diag = lab.alignments(source, f, against, pt)
        dev = m.deviation_counts(diag)
        target = "the documented procedure" if against == "reference" else "the discovered model"
        fit_share = diag["is_fit"].mean()
        if dev.empty:
            pm.finding(f"Every order follows {target} exactly", short="100% conform", icon="🎯")
        else:
            top_dev = dev.iloc[0]
            kind = "skipped" if top_dev["type"].startswith("Skipped") else "did an unexpected"
            pm.finding(f"{fit_share:.0%} of orders follow {target} exactly",
                       f"Most common deviation: {top_dev['cases']} orders ({top_dev['share']:.0%}) {kind} "
                       f"<b>{top_dev['activity']}</b>. {len(dev)} kinds of deviation in total.",
                       short=f"{fit_share:.0%} conform · top: {top_dev['activity']}", icon="🎯")
        ui.kpis([
            ("Conforming cases", f"{diag['is_fit'].mean():.0%}", "Cases with no log or model moves."),
            ("Avg trace fitness", f"{diag['fitness'].mean():.3f}", "1 − alignment cost / worst-case cost, averaged."),
            ("Cases with deviations", f"{(~diag['is_fit']).sum()}", None),
            ("Deviation types", f"{len(dev)}", "Distinct (skipped / unexpected, activity) pairs."),
        ])
        if dev.empty:
            st.success("Every case conforms to the model.")
        else:
            left, right = st.columns([3, 2])
            with left:
                st.markdown("**What deviates, and how often**")
                dev_show = dev.assign(label=dev["type"].str.split(" ").str[0] + ": " + dev["activity"])
                st.altair_chart(alt.Chart(dev_show).mark_bar().encode(
                    y=alt.Y("label:N", sort="-x", title=None, axis=alt.Axis(labelLimit=320)),
                    x=alt.X("cases:Q", title="Cases"),
                    color=alt.Color("type:N", scale=alt.Scale(range=["#c62828", "#e65100"]),
                                    legend=alt.Legend(orient="bottom", title=None)),
                    tooltip=["type", "activity", "cases", alt.Tooltip("share:Q", format=".1%")]).properties(
                    height=max(160, 28 * len(dev_show))), width="stretch")
            with right:
                st.markdown("**Does deviating matter?**")
                c = cases.merge(diag[["case_id", "is_fit"]], on="case_id")
                imp = c.groupby("is_fit").agg(cases=("case_id", "size"), on_time=("on_time", "mean"),
                                              lead_days=("lead_days", "mean"), rework=("rework_count", "mean"))
                imp.index = imp.index.map({True: "Conforming", False: "Deviating"}).rename("")
                st.dataframe(imp, width="stretch", column_config={
                    "on_time": st.column_config.NumberColumn("On time", format="percent"),
                    "lead_days": st.column_config.NumberColumn("Lead (d)", format="%.1f"),
                    "rework": st.column_config.NumberColumn("Reworks/case", format="%.2f")})
                st.markdown("**Conformance by group**")
                grp = st.selectbox("Group by", ["is_rush", "part_family", "material", "thickness_band", "customer"],
                                   format_func=lambda x: x.replace("_", " ").replace("is ", "").capitalize(),
                                   key="conf_group")
                g = c.groupby(grp)["is_fit"].agg(["size", "mean"]).rename(columns={"size": "cases",
                                                                                   "mean": "conforming"})
                st.dataframe(g.sort_values("conforming"), width="stretch", column_config={
                    "conforming": st.column_config.ProgressColumn("Conforming", min_value=0, max_value=1,
                                                                  format="percent")})

            st.markdown("**Where on the model the deviations happen**")
            problems = dev.groupby("activity")["cases"].sum().to_dict()
            st.graphviz_chart(m.petri_to_dot(mod, ev["activity"].value_counts().to_dict(), problems),
                              width="stretch")

            st.markdown("**Inspect one case**")
            bad = diag[~diag["is_fit"]].sort_values("fitness")
            cid = st.selectbox("Deviating case", bad["case_id"], key="conf_case", format_func=lambda c: (
                f"{c} · fitness {bad.set_index('case_id').at[c, 'fitness']:.2f}"))
            moves = diag.set_index("case_id").at[cid, "moves"]
            rows = []
            for lg, md in moves:
                if md is None and lg == ">>":
                    continue                       # silent transition: nothing to show
                kind = "✅ match" if lg == md else ("❌ unexpected (log move)" if md == ">>"
                                                    else "⚠️ skipped (model move)")
                rows.append({"case did": "" if lg == ">>" else lg, "model expected": "" if md == ">>" else md,
                             "move": kind})
            st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True, height=360)
            info = cases.set_index("case_id").loc[cid]
            st.caption(f"{info['part_name']} · {info['material']} · {info['thickness_mm']} mm · "
                       f"{'rush' if info['is_rush'] else 'normal'} · {info['outcome']}")

# --------------------------------------------------------------------------- token-based replay
with tab_tbr:
    tbr = lab.token_replay(source, f, against, pt)
    ui.kpis([
        ("Fitting cases", f"{tbr['fit'].mean():.0%}", "Cases replayed with no missing or remaining tokens."),
        ("Avg trace fitness", f"{tbr['fitness'].mean():.3f}", None),
        ("Missing tokens", int(tbr["missing_tokens"].sum()), "Tokens invented so a blocked step could fire."),
        ("Remaining tokens", int(tbr["remaining_tokens"].sum()), "Tokens left in the net after the case ended."),
    ])
    st.caption("Compare with alignments: token replay flags the same cases but only counts tokens; it can't "
               "say *which* step was skipped. That's why alignments are the standard for diagnosis.")
    if diag is not None:
        both = tbr.merge(diag[["case_id", "is_fit"]], on="case_id")
        agree = (both["fit"] == both["is_fit"]).mean()
        st.info(f"Token replay and alignments agree on fit / not fit for **{agree:.0%}** of cases.")
    st.dataframe(tbr[~tbr["fit"]].sort_values("fitness"), width="stretch", hide_index=True,
                 column_config={"fitness": st.column_config.ProgressColumn("Fitness", min_value=0, max_value=1,
                                                                            format="%.2f")})

# --------------------------------------------------------------------------- temporal profile
with tab_time:
    zeta = st.slider("ζ (zeta): how many standard deviations count as abnormal", 1.0, 5.0, 3.0, 0.5,
                     key="conf_zeta")
    td = lab.timing(source, f, zeta)
    if td.empty:
        st.success("No timing deviations at this ζ.")
    else:
        ui.kpis([("Cases with abnormal timing", f"{td['case_id'].nunique()}",
                  f"Out of {ev['case_id'].nunique()}."),
                 ("Abnormal activity pairs", f"{len(td)}", None),
                 ("Worst z-score", f"{td['z'].max():.1f}", None)])
        top = td.groupby(["from", "to"]).agg(cases=("case_id", "nunique"), usual_h=("usual_hours", "first"),
                                             avg_h=("hours", "mean"), max_z=("z", "max")) \
            .sort_values("cases", ascending=False).reset_index()
        st.markdown("**Activity pairs most often out of their normal time**")
        st.dataframe(top.head(15), width="stretch", hide_index=True, column_config={
            "usual_h": st.column_config.NumberColumn("Usual (h)", format="%.1f"),
            "avg_h": st.column_config.NumberColumn("In flagged cases (h)", format="%.1f"),
            "max_z": st.column_config.NumberColumn("Max z", format="%.1f")})
        st.caption("Times are working hours between the two activities' completions. Pairs involving Passivation "
                   "or Material Procurement are typical: those are the outside vendor and supplier, whose "
                   "turnaround varies most.")
