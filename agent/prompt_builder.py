"""Builds the system prompt from prompt pieces plus the credit union's setup.

Each piece in prompts/ starts with a header:
    <!-- piece: NAME | version: N | requires: BEHAVIOR [or BEHAVIOR] -->
A piece is included only if one of its behaviors is switched on in the setup,
so switching a behavior off removes its instructions here AND the guardrails
refuse its tools. build() also returns a manifest (piece versions plus a hash of
the setup and ClaimDesk settings) that is logged with every conversation, so any
conversation can be traced to exactly what the agent was told.
"""
import hashlib, json, os, re
from string import Template

HERE = os.path.dirname(os.path.abspath(__file__))
PROMPTS = os.path.join(HERE, "prompts")
CLAIMDESK = os.path.join(HERE, "..", "data", "claimdesk_settings.json")
ORDER = ["core", "file_claims", "card_protection", "reissue_card", "resolve_non_disputes",
         "check_claim_status", "after_filing", "hardship_offers", "withdraw_claims", "handoff"]
HEADER = re.compile(r"<!--\s*piece:\s*(\w+)\s*\|\s*version:\s*(\d+)\s*\|\s*(.*?)\s*-->\n?")
LANG = {"en": "English", "es": "Spanish"}


def _hash(*objs):
    return hashlib.sha256(json.dumps(objs, sort_keys=True).encode()).hexdigest()[:10]


TYPE_TEXT = {
    "unauthorized": "unauthorized: they didn't make or allow it.",
    "duplicate_or_wrong_amount": "duplicate_or_wrong_amount: charged twice, or the wrong amount.",
    "merchant_dispute": ("merchant_dispute: they made the purchase, but it was cancelled, never arrived, wasn't as described, "
                         "or the refund never came. A subscription still charging after they cancelled is a merchant dispute; "
                         "include every charge since the cancellation."),
}
REISSUE_TEXT = {"card_lost_or_stolen": "the card was lost or stolen",
                "card_details_used_without_permission": "the card's details were used without permission"}


def _values(cfg, claimdesk):
    on = lambda b: cfg.get("behaviors", {}).get(b, True)
    cl, hd, cp = cfg["claims"], cfg["handoff"], cfg.get("card_protection", {})
    conv = cfg["conversation"]
    other_days = conv.get("ask_about_other_charges_days", 60)
    types = [t for t in cl.get("enabled_types", list(TYPE_TEXT)) if t in TYPE_TEXT]
    checklist = []
    for ctype in types:
        qs = cl["checklist"].get(ctype, {})
        items = "; ".join(f"{k}: \"{Template(v).safe_substitute(other_days=other_days)}\"" for k, v in qs.items() if not k.startswith("_"))
        checklist.append(f"   - {ctype}: {items}")
    can_handoff = on("transfers") or on("callbacks")
    # A service tied to a switched off behavior vanishes from every piece, not just its own.
    # With no way to hand off at all, nothing a person does can be offered.
    people = {s["id"]: s for s in cfg.get("people_only", {}).get("services", [])
              if can_handoff and on(s.get("requires_behavior", "")) }
    hardship = [f"- {people[i]['say']}" for i in cfg.get("hardship", {}).get("offers", []) if i in people]
    merchant = ""
    if "merchant_dispute" in types:
        merchant = {
            "ask": "   For merchant disputes, ask whether they've contacted the merchant and record the answer. File either way.",
            "require": "   For merchant disputes, ask them to contact the merchant first if they haven't; file once they have. This never applies to unauthorized claims.",
        }.get(cl.get("merchant_contact_first", "ask"), "")
    wc = claimdesk.get("requires_written_confirmation", {})
    written = ""
    if wc.get("enabled"):
        written = (f"Written confirmation is required for claims over ${wc.get('over_amount', 0):,.2f}. When filing one, tell the member "
                   "they'll get a form by mail to return within 10 business days, or provisional credit may not be given.")
    # how to hand off, from what's switched on
    if on("transfers") and on("callbacks"):
        how = ("Check the queue. If it's open, tell them the wait and let them choose: hold for a person, or a callback at a time that suits them. "
               "If it's closed, book a callback for when it opens and tell them when.")
        choice = "In the next turn give the current wait and let them choose: hold, or a callback."
    elif on("transfers"):
        how = "Check the queue. If it's open, tell them the wait and transfer them. If it's closed, tell them when it opens and to contact us then."
        choice = "In the next turn give the current wait and transfer them if they want."
    elif on("callbacks"):
        how = "Book a callback when the queue is open, at a time that suits them, and tell them when."
        choice = "In the next turn offer a callback at a time that suits them."
    else:
        how, choice = "", ""
    channels = [c for c in cfg.get("after_filing", {}).get("summary_channel_order", ["text", "email"])
                if on({"text": "send_texts", "email": "send_emails"}[c])]
    chan_text = {("text", "email"): "Text it if they agreed to texts (320 characters at most), otherwise email it.",
                 ("email", "text"): "Email it; if there's no email on file, text it if they agreed to texts (320 characters at most).",
                 ("text",): "Text it if they agreed to texts (320 characters at most); if they haven't, skip it.",
                 ("email",): "Email it."}.get(tuple(channels), "")
    confirm = ""
    if on("callbacks") and channels:
        confirm = " After booking one, " + ("text the member the day and time (or email it if they haven't agreed to texts)." if channels[0] == "text" and len(channels) > 1
                                           else "text the member the day and time if they agreed to texts." if channels == ["text"]
                                           else "email the member the day and time.")
    finish = [x for x, b in (("claim filed", "file_claims"), ("card protected", "lock_card"), ("replacement settled", "reissue_card")) if on(b)]
    sq = hd.get("spanish_queue_closed", {})
    spanish = ""
    if hd.get("language_queue", {}).get("es") and can_handoff:
        if sq.get("offer_english_rep") and on("transfers"):
            spanish = ("   Spanish speakers go to the spanish queue. If it's closed, check the cards queue first. If it is open, offer a choice: "
                       "an English speaking person now" + (", or a Spanish callback when the spanish queue opens." if on("callbacks") else ".")
                       + (" If it is closed too, only offer the Spanish callback." if on("callbacks") else ""))
        elif on("callbacks"):
            spanish = "   Spanish speakers go to the spanish queue. If it's closed, book a Spanish callback for when it opens. Don't transfer them to an English queue."
        else:
            spanish = "   Spanish speakers go to the spanish queue only. Don't transfer them to an English queue."
    lock_rule = ("ask if they'd like the card locked, and lock it if they say yes." if cp.get("lock_needs_member_ok")
                 else "lock the card right away and tell them in one sentence.")
    reissue_when = "; or ".join(REISSUE_TEXT.get(r, r.replace("_", " ")) for r in cp.get("reissue_when", list(REISSUE_TEXT)))
    reissue_rule = ("Ask once before reissuing, and reissue if they say yes." if cp.get("reissue_needs_member_ok", True)
                    else "Reissue it, then tell them.")
    never = cfg["compliance"].get("never_say", [])
    return {
        "assistant_name": cfg["credit_union"]["assistant_name"],
        "languages_spoken": " and ".join(LANG.get(l, l) for l in cfg["credit_union"]["languages"]),
        "max_words": conv["max_words_per_turn"],
        # Models overshoot a word target, so the prompt aims a quarter lower than the limit
        # code enforces. Derived from the setup's limit, not a separate setting.
        "target_words": round(conv["max_words_per_turn"] * 0.75),
        "max_attempts": cfg["verification"].get("max_attempts", 3),
        "never_say": "; ".join(f'"{p}"' for p in never),
        "claim_types": "\n".join(f"   - {TYPE_TEXT[t]}" for t in types),
        "checklist": "\n".join(checklist),
        "other_days": other_days,
        "merchant_contact_rule": merchant,
        "written_confirmation_rule": written,
        "pending_hold_days": cl.get("pending_hold_expected_drop_days", "1 to 3"),
        "hardship_offers": "\n".join(hardship),
        "people_only": "\n".join(f"- {s['say']} (when: {s['when']}; queue: {s['queue']})" for s in people.values()),
        "spanish_rule": spanish,
        "handoff_reasons": ", ".join(hd.get("reasons", {}).keys()),
        "handoff_how": how,
        "connect_choice": choice,
        "callback_confirm": confirm,
        "finish_first": ", ".join(finish) or "whatever you can",
        "summary_channels": chan_text,
        "lock_rule": lock_rule,
        "reissue_when": reissue_when,
        "reissue_rule": reissue_rule,
        "_hardship_possible": bool(hardship),
    }


def build(config_path):
    with open(config_path, encoding="utf-8") as f:
        cfg = json.load(f)
    with open(CLAIMDESK, encoding="utf-8") as f:
        claimdesk = json.load(f)
    on = cfg.get("behaviors", {})
    values = _values(cfg, claimdesk)
    parts, manifest = [], {"setup": os.path.basename(config_path), "setup_hash": _hash(cfg, claimdesk), "pieces": {}}
    for name in ORDER:
        with open(os.path.join(PROMPTS, name + ".md"), encoding="utf-8") as f:
            text = f.read()
        m = HEADER.match(text)
        if not m:
            raise ValueError(f"{name}.md has no header")
        _, version, rule = m.groups()
        if name == "hardship_offers" and not values["_hardship_possible"]:
            continue
        if rule.startswith("requires:"):
            needs = [b.strip() for b in rule[len("requires:"):].split(" or ")]
            if not any(on.get(b, True) for b in needs):
                continue
        manifest["pieces"][name] = int(version)
        parts.append(Template(text[m.end():]).safe_substitute(values).strip())
    return "\n\n".join(parts), manifest
