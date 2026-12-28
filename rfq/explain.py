"""LateOrderFacts -> plain-English explanation (Person A).

Python computes every number; Gemini only words them. Without an API key a template sentence is used.
"""
from __future__ import annotations

from contracts import LateOrderFacts
from rfq import llm


def template_explanation(f: LateOrderFacts) -> str:
    waits = sorted(f.wait_hours_by_stage.items(), key=lambda kv: kv[1], reverse=True)[:2]
    wait_txt = " and ".join(f"{h:.0f} h waiting at {s}" for s, h in waits) if waits else "no recorded waits"
    rework = f" It was reworked at {', '.join(f.rework_stages)}." if f.rework_stages else ""
    queue = (f" {f.queue_ahead_at_bottleneck} jobs were queued ahead of it at {f.slowest_stage}."
             if f.queue_ahead_at_bottleneck else "")
    return (f"Order {f.order_id} shipped {f.days_late:.1f} days late. The slowest stage was {f.slowest_stage}, "
            f"with {wait_txt}.{rework}{queue}")


def explain_late_order(f: LateOrderFacts) -> tuple[str, str]:
    """Returns (text, source) where source is 'gemini' or 'template'."""
    if llm.demo_mode():
        return template_explanation(f), "template"
    prompt = (
        "You explain to a factory owner why one manufacturing order was late. Use ONLY the facts below; "
        "do not add numbers that are not there. Two or three short sentences, plain English.\n\n"
        f"Order: {f.order_id}\nDays late: {f.days_late:.1f}\nSlowest stage: {f.slowest_stage}\n"
        f"Waiting hours by stage: {f.wait_hours_by_stage}\nRework at: {f.rework_stages}\n"
        f"Jobs queued ahead at the bottleneck: {f.queue_ahead_at_bottleneck}\n"
        f"Known factory problems involved: {f.planted_problems_hit}"
    )
    try:
        return llm.generate_text(prompt), "gemini"
    except llm.GeminiError:
        return template_explanation(f), "template"


def _day(value) -> str:
    """'2012-03-16' -> '16 Mar' (anything else unchanged)."""
    from datetime import date
    try:
        d = date.fromisoformat(str(value))
        return f"{d.day} {d:%b}"
    except ValueError:
        return str(value)


def template_promise_explanation(facts: dict) -> str:
    """Plain-English fallback built only from Person B's explanation_facts."""
    if not facts:
        return ""
    p = facts.get("probability_on_time_by_requested_date")
    safe = next((v for k, v in facts.items() if k.startswith("earliest_date_with_")), None)
    parts = [f"There's a {p:.0%} chance of delivering {facts.get('order', 'this order')} by "
             f"{_day(facts.get('requested_date'))}." if isinstance(p, (int, float)) else ""]
    if safe:
        parts.append(f"By {_day(safe)} we're at least 85% sure.")
    if facts.get("bottleneck_on_this_order_route"):
        parts.append(f"It has to pass {facts['bottleneck_on_this_order_route']}, the factory's bottleneck, where "
                     "orders wait longest.")
    if facts.get("stage_where_order_waits_longest"):
        parts.append(f"It waits longest at {facts['stage_where_order_waits_longest']}.")
    factors = facts.get("factory_problems_affecting_this_order") or []
    if factors:
        parts.append("Main reasons: " + " ".join(factors))
    pushed = facts.get("existing_orders_pushed_late") or []
    if pushed:
        parts.append(f"Accepting it pushes {len(pushed)} current order(s) later.")
    return " ".join(x for x in parts if x)


def explain_promise(facts: dict) -> tuple[str, str]:
    """Promise Check facts -> explanation. Returns (text, 'gemini' | 'template')."""
    if not facts:
        return "", "template"
    if llm.demo_mode():
        return template_promise_explanation(facts), "template"
    prompt = ("You explain to a factory owner whether a new order can be delivered on time. Use ONLY the facts "
              "below; do not add or change any number or date. 3-4 short sentences, plain English, end with the "
              f"recommended action.\n\nFacts: {facts}")
    try:
        return llm.generate_text(prompt), "gemini"
    except llm.GeminiError:
        return template_promise_explanation(facts), "template"
