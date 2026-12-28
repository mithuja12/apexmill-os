"""Action agent "Find a fix" (Person A): Gemini proposes, the simulation tests, a fixed rule ranks.

Loop for one at-risk work order:
1. facts      Python gathers the order's facts (route left, rework ahead, bottleneck on route, late risk).
2. propose    Gemini picks up to 3 fixes from the FIXED menu (factory.fixes_4tu.actions), with a reason each.
              Anything not on the menu is dropped. Every single action is always tested as well, so the best one
              is never missed because the AI did not pick it.
3. test       factory.fixes_4tu.evaluate runs each in the discovered 4TU simulation (paired runs) and measures
              days sooner, chance of meeting the due date, safe date and side effects on other orders.
4. refine     If no fix saves a meaningful amount, or Gemini sees a better pairing, one combination is
              proposed (round 2) and tested. Two rounds at most.
5. recommend  A fixed rule ranks the results (no side effects first, then days saved, then cheaper kind);
              Gemini words a two-sentence recommendation from those numbers only (template without a key).
The AI never produces a number: every number shown comes from the simulation.
"""
from __future__ import annotations

import json

from factory import fixes_4tu as fx
from rfq import llm

MAX_PROPOSALS = 3
MAX_ACTIONS = 2
MEANINGFUL_DAYS = 1.0


def _menu_text() -> str:
    return "\n".join(f'- "{k}": {v["label"]} ({v["kind"]}). {v["what"]}' for k, v in fx.actions().items())


def _clean(proposals: list) -> list[dict]:
    menu, out, seen = fx.actions(), [], set()
    for p in proposals if isinstance(proposals, list) else []:
        if not isinstance(p, dict):
            continue
        acts = tuple(sorted({a for a in p.get("actions", []) if isinstance(a, str) and a in menu}))[:MAX_ACTIONS]
        if acts and acts not in seen:
            seen.add(acts)
            out.append({"actions": acts, "why": str(p.get("why", ""))[:200]})
    return out[:MAX_PROPOSALS]


def _fallback_round1() -> list[dict]:
    return [{"actions": (a,), "why": "Tried every single action (no AI proposal available)."} for a in fx.actions()]


def _propose(facts: dict) -> tuple[list[dict], str]:
    if llm.demo_mode():
        return _fallback_round1(), "template"
    prompt = (
        "You help a factory manager rescue one late work order. Choose fixes ONLY from this menu, by id:\n"
        f"{_menu_text()}\n\nFacts about the order (from the event log and a simulation of the factory):\n"
        f"{json.dumps(facts, default=str)}\n\n"
        f"Propose up to {MAX_PROPOSALS} fixes most likely to make it finish sooner, each with 1 or 2 action ids "
        "and a short reason (max 20 words) that refers to the facts. Do not invent numbers.\n"
        'Reply as JSON: {"proposals": [{"actions": ["id"], "why": "..."}]}'
    )
    try:
        got = _clean(llm.generate_json(prompt).get("proposals", []))
        return (got, "gemini") if got else (_fallback_round1(), "template")
    except (llm.GeminiError, AttributeError):
        return _fallback_round1(), "template"


def _refine(facts: dict, results: list[dict], source: str) -> dict | None:
    tried = {r["actions"] for r in results}
    good = [r for r in fx.rank(results) if not r["hurts"] and r["days_sooner"] >= MEANINGFUL_DAYS]
    if source == "gemini":
        summary = [{"actions": list(r["actions"]), "days_sooner": r["days_sooner"],
                    "orders_hurt": len(r["hurts"]), "kind": r["kind"]} for r in results]
        prompt = (
            f"Menu:\n{_menu_text()}\n\nOrder facts: {json.dumps(facts, default=str)}\n"
            f"Tested fixes (simulation results): {json.dumps(summary)}\n"
            "Propose at most ONE new combination of 2 action ids, not yet tested, that could beat the best "
            'result, or none if not worth it. JSON: {"proposals": [{"actions": ["id","id"], "why": "..."}]} '
            'or {"proposals": []}'
        )
        try:
            got = [p for p in _clean(llm.generate_json(prompt).get("proposals", [])) if p["actions"] not in tried]
            return got[0] if got else None
        except (llm.GeminiError, AttributeError):
            pass
    if len(good) >= 2:
        combo = tuple(sorted(set(good[0]["actions"]) | set(good[1]["actions"])))[:MAX_ACTIONS]
        if combo not in tried:
            return {"actions": combo, "why": "Combine the two best fixes that hurt no other order."}
    return None


def _template_recommendation(best: dict, results: list[dict]) -> str:
    if best["days_sooner"] < MEANINGFUL_DAYS:
        return ("None of the fixes moves this order by a day or more; most of its delay is waiting the factory "
                "can't remove quickly. Tell the customer the realistic date now.")
    side = "It delays no other order." if not best["hurts"] else (
        f"But it pushes {len(best['hurts'])} other order(s) later, so check with those customers first.")
    alt = next((r for r in results if r is not best and "add_bottleneck" in r["actions"]), None)
    extra = (f" For comparison, {alt['label']} saves {alt['days_sooner']} days."
             if alt and alt["days_sooner"] < best["days_sooner"] else "")
    return (f"{best['label']} finishes the order {best['days_sooner']} days sooner "
            f"({best['finish_before']:%d %b} → {best['finish_after']:%d %b}). {side}{extra}")


def _recommend(facts: dict, ranked: list[dict], source: str) -> tuple[str, str]:
    best = ranked[0]
    if source != "gemini":
        return _template_recommendation(best, ranked), "template"
    rows = [{"fix": r["label"], "kind": r["kind"], "days_sooner": r["days_sooner"],
             "finish": f"{r['finish_before']:%d %b} -> {r['finish_after']:%d %b}",
             "other_orders_delayed": [h["order"] for h in r["hurts"]]} for r in ranked]
    prompt = (
        "Write a recommendation for a factory manager in two short sentences, plain English. Use ONLY the "
        "numbers below; do not add any. Recommend the first fix (the list is already ranked by a fixed rule: "
        "no side effects first, then most days saved, then cheapest) and mention one alternative if useful.\n"
        f"Order: {facts['order']} ({facts['quantity']} x {facts['part']}), due {facts['due']}.\n"
        f"Results: {json.dumps(rows)}"
    )
    try:
        return llm.generate_text(prompt), "gemini"
    except llm.GeminiError:
        return _template_recommendation(best, ranked), "template"


def find_fix(order_id: str) -> dict:
    """Run the whole loop for one order. Returns facts, trace (what the agent did), ranked results and text."""
    facts = fx.order_facts(order_id)
    trace = [f"Read {order_id}: {facts['quantity']} × {facts['part']}, {facts['steps_left']} steps left, next "
             f"{facts['next_step']}" + (f"; rework ahead: {', '.join(facts['rework_steps_left'])}"
                                         if facts["rework_steps_left"] else "")
             + (f"; bottleneck on its route: {', '.join(facts['bottlenecks_on_route'])}"
                if facts["bottlenecks_on_route"] else "") + "."]
    proposals, source = _propose(facts)
    trace.append(("AI proposed: " if source == "gemini" else "No AI available, so every action was tried: ")
                 + "; ".join(f"{' + '.join(fx.actions()[a]['label'] for a in p['actions'])}"
                             + (f" ({p['why']})" if source == "gemini" and p["why"] else "") for p in proposals))
    asked = {p["actions"] for p in proposals}
    tests = [p["actions"] for p in proposals] + [(a,) for a in fx.actions() if (a,) not in asked]
    results = [fx.evaluate(order_id, acts) for acts in tests]
    trace.append(f"Tested {len(results)} fix(es) on the factory model.")
    extra = _refine(facts, results, source)
    if extra:
        results.append(fx.evaluate(order_id, extra["actions"]))
        trace.append(f"Round 2: tried {' + '.join(fx.actions()[a]['label'] for a in extra['actions'])}"
                     + (f" ({extra['why']})" if extra["why"] else "") + ".")
    ranked = fx.rank(results)
    text, text_source = _recommend(facts, ranked, source)
    trace.append("Ranked: fixes that delay no other order first, then the most days saved, then the cheapest.")
    return {"facts": facts, "trace": trace, "results": ranked, "recommendation": text,
            "source": source, "text_source": text_source}
