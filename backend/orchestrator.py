"""LangChain/LangGraph-ready orchestrator (spec system prompt).

The deterministic core is GuideEngine (6 confirmations). This module wraps it
into the spec's strict-sequence state machine and emits structured JSON:
each step's state + final decision. If langgraph is installed, the same
sequence runs as a real StateGraph; otherwise it runs identically without it
(no fake dependency — same outputs either way).

Risk rules: SL behind pullback, RR >= 2.0, risk 0.5–1%/trade, daily breaker -2R.
"""


def lot_size(balance, risk_pct, entry, sl, contract_size=1.0, lot_step=0.01, min_lot=0.01):
    """Dynamic lot by risk %: risk_amount / (|entry-sl| * contract_size), floored
    to lot_step. contract_size = units per 1.0 lot (XAUUSD≈100, EURUSD≈100000, NAS100≈1)."""
    risk_amount = float(balance) * float(risk_pct) / 100.0
    dist = abs(float(entry) - float(sl))
    if dist <= 0 or contract_size <= 0:
        return {"lots": 0.0, "units": 0.0, "risk_amount": round(risk_amount, 2), "valid": False}
    loss_per_lot = dist * float(contract_size)
    raw = risk_amount / loss_per_lot
    lots = int(raw / lot_step) * lot_step if lot_step else raw
    lots = max(0.0, round(lots, 8))
    if lots < min_lot:
        lots = 0.0
    return {"lots": round(lots, 4), "units": round(lots * contract_size, 4),
            "risk_amount": round(risk_amount, 2), "loss_per_lot": round(loss_per_lot, 4),
            "valid": lots > 0}


def decision_json(engine_result, pair="", timeframe=""):
    """Structured JSON decision (spec): per-step states + final decision."""
    sides = {}
    for name in ("long", "short"):
        s = engine_result.get(name) or {}
        sig = s.get("signal") or {}
        sides[name] = {
            "steps": {f"step{c['stage']}": {"name": c["name"], "met": bool(c["met"]), "detail": c.get("detail", "")}
                      for c in s.get("conditions", [])},
            "met_count": s.get("met_count", 0),
            "core_steps_2_5_6_met": bool(len(s.get("conditions", [])) == 6
                                         and s["conditions"][1]["met"] and s["conditions"][4]["met"] and s["conditions"][5]["met"]),
            "passed": bool(s.get("passed")),
            "context_waived": bool(s.get("context_waived") or s.get("s1_waived")),
            "signal": ({k: sig.get(k) for k in ("direction", "entry", "sl", "tp1", "tp2", "risk_reward")} if sig else None),
        }
    chosen = "long" if sides["long"]["passed"] else ("short" if sides["short"]["passed"] else None)
    return {
        "pair": pair, "timeframe": timeframe,
        "killzone": engine_result.get("killzone"), "dop": engine_result.get("dop"),
        "bias_used": engine_result.get("bias_used"), "zone": engine_result.get("zone"),
        "tf_roles": engine_result.get("tf_roles"),
        "sides": sides,
        "decision": ("TRADE_" + chosen.upper()) if chosen else "WAIT",
        "risk_rules": {"min_rr": 2.0, "risk_per_trade_pct": [0.5, 1.0], "daily_cut_r": -2.0},
        "note": "No Sweep = No Trade • No MSS = No Trade • steps 2+5+6 mandatory",
    }


def run_orchestrator(engine, df, **kw):
    """Run the 6-step sequence (LangGraph graph when available, else direct)
    and return the structured JSON decision."""
    result = engine.evaluate(df, **kw)
    try:
        from langgraph.graph import StateGraph, END  # optional dependency
        def node_eval(state):
            state["result"] = result
            return state
        def node_decide(state):
            state["decision"] = decision_json(state["result"], kw.get("pair", ""), kw.get("timeframe", ""))
            return state
        g = StateGraph(dict)
        g.add_node("evaluate_6_confirmations", node_eval)
        g.add_node("risk_and_decision", node_decide)
        g.set_entry_point("evaluate_6_confirmations")
        g.add_edge("evaluate_6_confirmations", "risk_and_decision")
        g.add_edge("risk_and_decision", END)
        out = g.compile().invoke({})
        return out.get("decision") or decision_json(result, kw.get("pair", ""), kw.get("timeframe", ""))
    except Exception:
        return decision_json(result, kw.get("pair", ""), kw.get("timeframe", ""))
