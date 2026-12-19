"""Validates a credit union's setup before the agent uses it. A typo in the setup
(a claim type that doesn't exist, a queue that isn't real) would otherwise be ignored
silently and the agent would behave differently from what was approved."""
import json, os

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CLAIM_TYPES = {"unauthorized", "duplicate_or_wrong_amount", "merchant_dispute"}
BEHAVIORS = {"file_claims", "lock_card", "reissue_card", "withdraw_claims", "send_texts", "send_emails",
             "transfers", "callbacks", "check_claim_status", "resolve_non_disputes", "hardship_offers"}
REISSUE_WHEN = {"card_lost_or_stolen", "card_details_used_without_permission"}
LANGS = {"en", "es"}
SECTIONS = {"credit_union", "conversation", "verification", "claims", "card_protection", "after_filing",
            "hardship", "people_only", "handoff", "compliance", "behaviors"}


def problems(cfg):
    with open(os.path.join(KIT, "data", "queues.json"), encoding="utf-8") as f:
        queues = set(json.load(f)["queues"])
    out = []
    def empty(d, path=""):
        for k, v in (d.items() if isinstance(d, dict) else []):
            if k.startswith("_"):
                continue
            p = f"{path}.{k}" if path else k
            if v is None:
                out.append(f"{p} has no value yet")
            elif isinstance(v, dict):
                empty(v, p)
            elif isinstance(v, list):
                for i, item in enumerate(v):
                    if item is None:
                        out.append(f"{p}[{i}] has no value yet")
                    elif isinstance(item, dict):
                        empty(item, f"{p}[{item.get('id', i)}]")
    empty(cfg)
    for s in SECTIONS - set(cfg):
        out.append(f"missing section '{s}'")
    for s in SECTIONS & set(cfg):
        if not isinstance(cfg[s], dict) or "approved_by" not in cfg[s] or cfg[s]["approved_by"] == "":
            out.append(f"section '{s}' has no approved_by")
    cu, conv, cl = cfg.get("credit_union", {}), cfg.get("conversation", {}), cfg.get("claims", {})
    if cu.get("languages") is not None and not set(cu.get("languages")) <= LANGS:
        out.append(f"languages must be from {sorted(LANGS)}")
    for k in ("max_words_per_turn", "transaction_lookback_days", "ask_about_other_charges_days"):
        if conv.get(k) is not None and (not isinstance(conv.get(k), int) or conv.get(k) <= 0):
            out.append(f"conversation.{k} must be a positive number")
    if isinstance(conv.get("transaction_lookback_days"), int) and isinstance(conv.get("ask_about_other_charges_days"), int) \
            and conv["transaction_lookback_days"] < conv["ask_about_other_charges_days"]:
        out.append("transaction_lookback_days must be at least ask_about_other_charges_days")
    if cfg.get("verification", {}).get("max_attempts") is not None and not isinstance(cfg["verification"]["max_attempts"], int):
        out.append("verification.max_attempts must be a number")
    bad = set(cl.get("enabled_types") or []) - CLAIM_TYPES
    if bad:
        out.append(f"claims.enabled_types has unknown types {sorted(bad)}")
    for t in cl.get("enabled_types") or []:
        if t not in (cl.get("checklist") or {}):
            out.append(f"claims.checklist has no questions for enabled type '{t}'")
    if cl.get("merchant_contact_first") is not None and cl.get("merchant_contact_first") not in ("ask", "require"):
        out.append("claims.merchant_contact_first must be 'ask' or 'require'")
    bad = set(cfg.get("card_protection", {}).get("reissue_when") or []) - REISSUE_WHEN
    if bad:
        out.append(f"card_protection.reissue_when has unknown situations {sorted(bad)}")
    order = cfg.get("after_filing", {}).get("summary_channel_order", [])
    if order is not None and (not order or not set(order) <= {"text", "email"} or len(set(order)) != len(order)):
        out.append("after_filing.summary_channel_order must list 'text' and/or 'email' once each")
    services = {s.get("id"): s for s in (cfg.get("people_only", {}).get("services") or []) if isinstance(s, dict)}
    for sid, s in services.items():
        if s.get("queue") is not None and s.get("queue") not in queues:
            out.append(f"people_only service '{sid}' uses unknown queue '{s.get('queue')}'")
        if s.get("requires_behavior") and s["requires_behavior"] not in BEHAVIORS:
            out.append(f"people_only service '{sid}' requires unknown behavior '{s['requires_behavior']}'")
        for k in ("say", "when"):
            if s.get(k) == "":
                out.append(f"people_only service '{sid}' has an empty '{k}'")
    for o in cfg.get("hardship", {}).get("offers") or []:
        if o not in services:
            out.append(f"hardship offer '{o}' is not a people_only service")
    hd = cfg.get("handoff", {})
    for r, q in (hd.get("reasons") or {}).items():
        if q is not None and q not in queues:
            out.append(f"handoff reason '{r}' goes to unknown queue '{q}'")
    for l, q in (hd.get("language_queue") or {}).items():
        if q is not None and q not in queues:
            out.append(f"language '{l}' goes to unknown queue '{q}'")
    bad = set(cfg.get("behaviors", {})) - BEHAVIORS - {"approved_by"}
    bad = {b for b in bad if not b.startswith("_")}
    if bad:
        out.append(f"behaviors has unknown switches {sorted(bad)}")
    for b, v in cfg.get("behaviors", {}).items():
        if b in BEHAVIORS and v is not None and not isinstance(v, bool):
            out.append(f"behaviors.{b} must be true or false")
    return out


def validate(cfg):
    p = problems(cfg)
    if p:
        raise ValueError("Setup file has problems:\n- " + "\n- ".join(p))
