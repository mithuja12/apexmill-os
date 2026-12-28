"""Factory manager Overview (landing page) on the REAL 4TU job shop: open orders at risk today, where work is
waiting, and Find a fix. The synthetic demo-portal projects were removed."""
import html

import streamlit as st

from portal import auth, store, ui

user = auth.require_role("factory_manager")
con = auth.get_con()

from factory import promise_4tu as p4  # noqa: E402


from factory.promise_4tu_view import open_orders  # noqa: E402


ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]
RESULTS = ROOT / "benchmark_results"

# The main route drawn on the flow strip, left to right, and shorter names for two long stations.
ROUTE = ["Turning & Milling", "Turning & Milling Q.C.", "Laser Marking", "Lapping", "Round Grinding",
         "Final Inspection Q.C.", "Packing"]
SHORT = {"Turning & Milling Q.C.": "T&M check", "Final Inspection Q.C.": "Final Inspection"}


def _csv(name: str):
    import pandas as pd
    f = RESULTS / name
    return pd.read_csv(f) if f.exists() else None


def _stat(label, value, unit="", note="", tone="", word=False) -> str:
    cls = " ".join(x for x in ["word" if word else "", tone] if x)
    u = f"<span>{html.escape(unit)}</span>" if unit else ""
    return (f'<div class="am-stat"><div class="l">{html.escape(label)}</div><div class="v"><b class="{cls}">'
            f'{html.escape(str(value))}</b>{u}</div><div class="n">{html.escape(note)}</div></div>')


def _flow_strip(bottleneck: str) -> str | None:
    """The main route with average wait/work per station, orders per hand-off, and the biggest send-backs.
    All numbers from the benchmark run on the real log (benchmark_results/)."""
    stats, edges = _csv("4tu_stage_stats.csv"), _csv("4tu_dfg_edges.csv")
    if stats is None or edges is None:
        return None
    st_ = stats.set_index("activity")
    cnt = {(r["from"], r["to"]): int(r["count"]) for _, r in edges.iterrows()}

    def node(a: str, cls: str = "") -> str:
        if a not in st_.index:
            return ""
        w, k = st_.at[a, "avg_wait_h"], st_.at[a, "avg_work_h"]
        return (f'<div class="am-node {cls}"><b>{html.escape(SHORT.get(a, a))}</b>'
                f'<div class="m">wait {w:.0f} h<br>work {k:.0f} h</div></div>')

    parts = []
    for i, a in enumerate(ROUTE):
        if i:
            n = cnt.get((ROUTE[i - 1], a), 0)
            thick = 5 if n >= 200 else 3 if n >= 120 else 2
            parts.append(f'<div class="am-edge"><span>{n}</span><div style="border-top-width:{thick}px"></div></div>')
        parts.append(node(a, "neck" if a == bottleneck else ""))
    back = edges[(edges["back_edge"]) & (~edges["self_loop"])].nlargest(3, "count")
    loops = [f'<div class="am-loop"><b>{int(r["count"])}</b><div>sent back from '
             f'{html.escape(SHORT.get(r["from"], r["from"]))} to {html.escape(SHORT.get(r["to"], r["to"]))}</div></div>'
             for _, r in back.iterrows()]
    rw = stats[stats["rework_stage"]].nlargest(1, "visits")
    if not rw.empty:
        r = rw.iloc[0]
        loops.append(node(r["activity"], "rw").replace(
            "</div></div>", f'</div><div class="m" style="font-family:inherit">{int(r["visits"])} visits · '
                            f'waits {r["avg_wait_h"] / 24:.1f} days on average</div></div>', 1))
    legend = ('<div class="am-legend"><span><i style="border:2px solid #D97706"></i>Bottleneck</span>'
              '<span><i style="border:2px solid #DC2626"></i>Rework</span>'
              '<span><i style="border:1px dashed #B45309"></i>Sent back</span></div>')
    return (f'<div class="am-panel"><div class="hd"><h3>How work flows, and where it waits</h3>{legend}</div>'
            f'<div class="am-flowbody"><div class="am-route">{"".join(parts)}</div>'
            f'<div class="am-loops">{"".join(loops)}</div>'
            f'<div class="am-flownote">Main route of {len(p4.cases())} real orders. Numbers on the lines = orders '
            f'that went straight from one station to the next; line thickness follows them. Waits are clock hours '
            f'(nights and weekends included).</div></div></div>')


if p4.available():
    import json

    import pandas as pd

    ui.header("Overview", f"Today in the factory, {p4.today():%d %b %Y}: what needs your attention.", "Today")
    real = open_orders()
    c = p4.cases()
    hist = c[~c.index.isin(p4.open_ids())]          # every order closed by today
    md = p4.model()
    bn = md["bottlenecks"][0]
    at_risk = real[real["Late risk"] >= 50].copy()
    today = p4.today()
    past_due = int((pd.to_datetime(real["Due date"]) < pd.Timestamp(today)).sum())
    stats = _csv("4tu_stage_stats.csv")
    bn_note = ""
    if stats is not None and bn in set(stats["activity"]):
        r = stats.set_index("activity").loc[bn]
        bn_note = f"waits {r['avg_wait_h']:.0f} h for {r['avg_work_h']:.0f} h of work · "
    bn_note += f"{int((real['Now at'] == bn).sum())} open orders there now"
    conf, top_skip = None, None
    summ = RESULTS / "summary.json"
    if summ.exists():
        conf = json.loads(summ.read_text()).get("4tu", {}).get("conformance", {}).get("fully_fitting_share")
    dev = _csv("4tu_deviations.csv")
    if dev is not None and not dev.empty:
        top_skip = dev.iloc[0]
    cards = [
        _stat("Orders at risk of being late", len(at_risk), f"of {len(real)} open",
              f"{past_due} already past their due date", "red"),
        _stat("Bottleneck station", bn, note=bn_note, tone="amber", word=True),
        _stat("Delivered on time", f"{hist['on_time'].mean():.0%}", "of finished orders",
              f"Orders finished before {today.day} {today:%b}"),
    ]
    if conf is not None:
        cards.append(_stat("Follow the usual process", f"{conf:.0%}", "exactly",
                           f"Most skipped step: {top_skip['activity']} ({top_skip['share']:.0%})"
                           if top_skip is not None else ""))
    st.markdown(f'<div class="am-stats">{"".join(cards)}</div>', unsafe_allow_html=True)

    strip = _flow_strip(bn)
    if strip:
        st.markdown(strip, unsafe_allow_html=True)

    def _risk_table(df: pd.DataFrame) -> pd.DataFrame:
        d = df.copy()
        d["Late by"] = (pd.to_datetime(d["Expected finish"]) - pd.to_datetime(d["Due date"])).dt.days
        d["Late risk"] = [("Overdue" if due < today else f"{r}%") for due, r in zip(d["Due date"], d["Late risk"])]
        d = d.rename(columns={"Work order": "Order", "Due date": "Due", "Expected finish": "Expected"})
        return d.sort_values("Late by", ascending=False)[["Order", "Part", "Now at", "Due", "Expected", "Late by",
                                                          "Late risk"]]

    cfg = {"Due": st.column_config.DateColumn("Due", format="D MMM"),
           "Expected": st.column_config.DateColumn("Expected", format="D MMM"),
           "Late by": st.column_config.NumberColumn("Late by (days)", format="%+d")}
    left, right = st.columns([65, 35], gap="medium")
    with left:
        with st.container(border=True):
            st.markdown('<div class="am-ph">Orders at risk</div>', unsafe_allow_html=True)
            st.dataframe(_risk_table(at_risk), hide_index=True, width="stretch", column_config=cfg,
                         height=min(36 + 35 * len(at_risk), 36 + 35 * 12))
            st.caption("Due date = the usual delivery time for that part (the data has no due dates). Late risk = "
                       "share of simulated runs that finish after the due date.")
            with st.expander(f"All {len(real)} open orders"):
                st.dataframe(_risk_table(real), hide_index=True, width="stretch", column_config=cfg)
    with right:
        from portal import fix_panel  # noqa: E402
        fix_panel.render(real)
    st.stop()
else:
    ui.header("Factory Overview", "", "Factory manager")
    st.warning("The 4TU event log is missing. Put Production_Data.csv in data/external/ (see its README).")

st.divider()
c1, c2 = st.columns(2)
with c1:
    st.subheader("Analyse and optimise")
    ui.nav_cards([
        ("pages/2_Process_Map.py", "Process Map", "How work really flows, where it waits, why orders are late.",
         ":material/account_tree:"),
        ("portal/views/mining_log.py", "Process Mining Lab", "Five steps from raw events to root causes.",
         ":material/explore:"),
        ("pages/3_Promise_Check.py", "Promise Check", "On-time probability for a new order, and who it delays.",
         ":material/event_available:"),
        ("portal/views/fm_insights.py", "Process and Optimisation", "What-if improvements and recommendations.",
         ":material/tune:"),
        ("portal/views/fm_projects.py", "Work Orders and Accounts", "All 4TU work orders, PM workload, logins.",
         ":material/folder_shared:"),
    ], columns=2)
with c2:
    st.subheader("Alerts")
    alerts = [a for a in store.notifications_for(con, user)   # demo portal projects (P-…) are not shown
              if not str(a.get("project_id") or "").startswith("P-")]
    unread = [a for a in alerts if not a["is_read"]]
    if not alerts:
        st.caption("No alerts.")
    for a in alerts[:6]:
        (st.error if not a["is_read"] else st.caption)(f"**{a['title']}**  \n{a['message']}")
    if unread and st.button("Mark alerts as read"):
        store.mark_read(con, [a["notification_id"] for a in unread])
        st.rerun()
