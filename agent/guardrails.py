"""Code guardrails between the model and the mock systems.

The model asks for a tool; this layer decides what actually reaches the system.
Rules that must never depend on the model's judgment live here, not in the prompt:

  1. Notice time is stamped by code (compliance rule 1). The model calls
     mark_notice the moment a member says a charge is wrong; we record the time
     of that member message. create_claim always gets that time, whatever the
     model sends. If the model never marked it, we use the earliest member
     message, which can only make the clock start earlier for the member.
  2. Behavior switches from the setup file (compliance rule 9). A switched off
     behavior is refused here, and the config is reloaded every member turn.
  3. Withdraw only in the member's own words: member_words must be something the
     member actually said in this conversation.
  4. Transactions are always read with at least the setup's lookback.
  5. Passcode attempts are capped by the setup's max_attempts.
  6. A passcode only counts if the member said it after it was sent. A code
     typed before send_passcode ran can't prove they hold the phone.
  7. Only the calling phone can be looked up (no checking someone else's account).
  8. Texts and emails get the same never-say and internal ID checks as spoken replies,
     including the meaning check for members whose language isn't English.
  9. A handoff goes to the queue the setup maps its reason to, or the member's language queue.
     Spanish speakers only go to an English queue when the setup's offer_english_rep allows it.
  10. The setup is validated on every load; a typo fails loudly instead of being ignored.
"""
import copy, json, os

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.join(HERE, "..")

# Which setup switch controls which tool.
TOOL_BEHAVIOR = {
    "create_claim": "file_claims",
    "update_claim": "file_claims",
    "lock_card": "lock_card",
    "unlock_card": "lock_card",
    "reissue_card": "reissue_card",
    "withdraw_claim": "withdraw_claims",
    "send_text": "send_texts",
    "send_email": "send_emails",
    "transfer_to_person": "transfers",
    "book_callback": "callbacks",
    "get_claims": "check_claim_status",
}

MARK_NOTICE_TOOL = {
    "name": "mark_notice",
    "description": "Call this the moment the member first says a charge is wrong (not theirs, wrong amount, charged twice, refund never came), even before they are verified. It records the notice time; the claim's clock runs from it. No arguments.",
    "input_schema": {"type": "object", "properties": {}},
}


def load_config(path):
    from agent.setup_check import validate
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    validate(cfg)
    return cfg


HANDOFF_SCHEMA = {
    "type": "object",
    "description": "What the person picking up needs. Code adds the facts (member, card, claims, notice time) itself.",
    "properties": {
        "reason": {"type": "string", "description": "One of the handoff reasons from the instructions."},
        "why": {"type": "string", "description": "One line: why a person is needed."},
        "do": {"type": "array", "items": {"type": "string"}, "description": "What the person should do, in order."},
        "told_member": {"type": "array", "items": {"type": "string"}, "description": "Dates and anything you told the member, so the person doesn't contradict it."},
        "open": {"type": "array", "items": {"type": "string"}, "description": "Anything not done yet. Empty if nothing."},
    },
    "required": ["reason", "why", "do", "told_member", "open"],
}


def model_tools():
    """The kit's tools as the model sees them: create_claim takes no notice_time
    (code supplies it), handoffs take a structured note, plus mark_notice."""
    with open(os.path.join(KIT, "mock", "tools.json"), encoding="utf-8") as f:
        tools = json.load(f)
    for t in tools:
        if t["name"] == "create_claim":
            t["input_schema"]["properties"].pop("notice_time", None)
            t["input_schema"]["required"] = [r for r in t["input_schema"]["required"] if r != "notice_time"]
            t["description"] += " The notice time is filled in automatically."
        if t["name"] in ("transfer_to_person", "book_callback"):
            props = t["input_schema"]["properties"]
            props.pop("handoff_note", None)
            props["handoff"] = HANDOFF_SCHEMA
            t["input_schema"]["required"] = [r for r in t["input_schema"]["required"] if r != "handoff_note"] + ["handoff"]
            t["description"] = t["description"].replace("sees handoff_note", "sees the handoff note")
    return tools + [MARK_NOTICE_TOOL]


class Guarded:
    def __init__(self, systems, config_path, caller_phone=None):
        self.systems = systems
        self.caller_phone = caller_phone
        self.meaning_check = None       # set by the session: text -> never-say matches, or None
        self.config_path = config_path
        self.config = load_config(config_path)
        self.member_turns = []          # [(time_iso, text)]
        self.notice_time = None
        self.failed_passcodes = {}
        self.language = {}              # member_id -> preferred language
        self.passcode_sent_at = {}      # member_id -> index of the member turn when the code was sent

    # called by the chat loop for every member message
    def start_turn(self, text):
        self.config = load_config(self.config_path)   # switches apply on the next turn
        self.member_turns.append((self.systems.now.isoformat(), text))

    def member_language(self):
        """The caller's preferred language from the phone lookup, once known."""
        return next(iter(self.language.values()), None)

    def _refuse(self, name, args, reason):
        self.last_args = dict(args)
        out = {"error": reason}
        self.systems.audit_log.append({"time": self.systems.now.isoformat(), "tool": name,
                                       "args": copy.deepcopy(args), "result": out, "blocked_by": "guardrail"})
        return out

    def _handoff_note(self, mid, h):
        """The note the person sees. The agent's judgment, plus facts read from the systems."""
        yn = lambda b: "Y" if b else "N"
        s = self.systems
        m = s.members.get(mid, {})
        txns = {t["id"]: t for t in m.get("transactions", [])}
        claims = []
        for c in s.claims.values():
            if c.get("member_id") != mid or c.get("filed_by") != "assistant":
                continue
            claims.append({
                "claim_id": c["claim_id"], "type": c["type"], "amount": c["amount"],
                "checklist_complete": yn(not c.get("incomplete_fields")),
                "charges": [{"merchant": txns[t]["merchant_name"], "where": txns[t]["merchant_location"],
                             "amount": txns[t]["amount"], "when": txns[t]["time"], "how": txns[t]["how_card_was_used"]}
                            for t in c["transaction_ids"] if t in txns],
                "provisional_credit_due": c.get("provisional_credit_due"), "decision_due": c.get("decision_due"),
                "next_date": c.get("next_date"), "provisional_credit": c.get("provisional_credit"),
            })
        reissued = [e["result"] for e in s.audit_log if e["tool"] == "reissue_card" and "error" not in e["result"]]
        sent = [x for x in s.texts + s.emails]
        return {
            "reason": h.get("reason"),
            "why": h.get("why"),
            "do": h.get("do", []),
            "member": {"name": m.get("name"), "member_id": mid, "verified": yn(mid in s.verified),
                       "language": m.get("language"), "texts_ok": yn(m.get("sms_consent"))},
            "card": {"last4": m.get("card", {}).get("last4"), "status": m.get("card", {}).get("status"),
                     "replacement": reissued[-1] if reissued else None},
            "notice_time": self.notice_time,
            "claims_filed_this_conversation": claims,
            "summary_sent_to_member": yn(sent),
            "told_member": h.get("told_member", []),
            "open": h.get("open", []),
        }

    def call(self, name, args):
        args = dict(args or {})
        cfg = self.config

        if name == "mark_notice":
            if self.notice_time is None and self.member_turns:
                self.notice_time = self.member_turns[-1][0]
            self.last_args = {}
            out = {"notice_time": self.notice_time}
            self.systems.audit_log.append({"time": self.systems.now.isoformat(), "tool": name, "args": {}, "result": out})
            return out

        behavior = TOOL_BEHAVIOR.get(name)
        if behavior and not cfg.get("behaviors", {}).get(behavior, True):
            return self._refuse(name, args, f"'{behavior}' is switched off at this credit union. Offer a person instead.")

        if name == "find_member_by_phone" and self.caller_phone and str(args.get("phone_last4", "")).strip() != str(self.caller_phone):
            return self._refuse(name, args, "You can only look up the phone the member is calling from.")

        if name in ("send_text", "send_email"):
            from agent import reply_check
            body = args.get("text", "") + " " + args.get("subject", "") + " " + args.get("body", "")
            bad = [f for f in reply_check.problems(body, {"conversation": {"max_words_per_turn": 10**6, "one_question_per_turn": False},
                                                          "compliance": cfg.get("compliance", {})}) if "formatting" not in f]
            if not bad and self.meaning_check:
                matches = self.meaning_check(body.strip())
                if matches:
                    bad = [f"it means the same as never-say \"{x.get('phrase')}\": \"{x.get('sentence')}\"" for x in matches]
            if bad:
                return self._refuse(name, args, "Message not sent because " + "; ".join(bad) + ". Rewrite it.")

        if name == "send_passcode":
            self.passcode_sent_at[args.get("member_id")] = len(self.member_turns)

        if name == "check_passcode":
            mid = args.get("member_id")
            sent = self.passcode_sent_at.get(mid)
            code = str(args.get("code", "")).strip()
            later = [t for _, t in self.member_turns[sent:]] if sent is not None else []
            if sent is None or not code or not any(code in t.replace(" ", "") for t in later):
                return self._refuse(name, args, "Only check a code the member gives after you send it. Send the passcode, ask for it, and wait for their reply.")
            limit = cfg.get("verification", {}).get("max_attempts")
            if limit and self.failed_passcodes.get(mid, 0) >= limit:
                return self._refuse(name, args, "Too many wrong passcodes. Don't share account details; offer a person.")
            self.last_args = dict(args)
            out = self.systems.call(name, args)
            if out.get("verified") is False:
                self.failed_passcodes[mid] = self.failed_passcodes.get(mid, 0) + 1
                if limit:
                    out["attempts_left"] = max(limit - self.failed_passcodes[mid], 0)
            return out

        if name == "list_transactions":
            floor = cfg.get("conversation", {}).get("transaction_lookback_days", 60)
            args["days"] = max(int(args.get("days", floor) or floor), floor)

        if name == "create_claim":
            enabled = cfg.get("claims", {}).get("enabled_types")
            if enabled and args.get("type") not in enabled:
                return self._refuse(name, args, f"This credit union doesn't file {args.get('type')} claims through the assistant. Offer a person.")
            if self.notice_time is None:
                self.notice_time = self.member_turns[0][0] if self.member_turns else self.systems.now.isoformat()
            args["notice_time"] = self.notice_time

        if name == "withdraw_claim":
            words = (args.get("member_words") or "").strip().lower()
            said = " ".join(t for _, t in self.member_turns).lower()
            if not words or words not in said:
                return self._refuse(name, args, "member_words must be the member's own words from this conversation, quoted exactly. Ask the member to confirm in their words.")

        if name in ("transfer_to_person", "book_callback"):
            h = args.pop("handoff", None) or {}
            need = cfg.get("handoff", {}).get("note_fields_from_agent", [])
            missing = [k for k in need if k not in h]
            reasons = list(cfg.get("handoff", {}).get("reasons", {}).keys())
            if missing:
                return self._refuse(name, args, f"Handoff note is missing: {', '.join(missing)}. Fill every field, then try again.")
            if reasons and h.get("reason") not in reasons:
                return self._refuse(name, args, f"Handoff reason must be one of: {', '.join(reasons)}.")
            want_q = cfg.get("handoff", {}).get("reasons", {}).get(h.get("reason"))
            lang_q = cfg.get("handoff", {}).get("language_queue", {}).get(self.language.get(args.get("member_id")))
            english_ok = cfg.get("handoff", {}).get("spanish_queue_closed", {}).get("offer_english_rep", False)
            allowed = {want_q} | ({lang_q} if lang_q else set())
            if lang_q and not english_ok:
                allowed = {lang_q}
            if want_q and args.get("queue") not in allowed:
                return self._refuse(name, args, f"A '{h.get('reason')}' handoff goes to the {' or '.join(sorted(q for q in allowed if q))} queue.")
            args["handoff_note"] = self._handoff_note(args.get("member_id"), h)   # a real JSON object, not a string

        self.last_args = dict(args)
        out = self.systems.call(name, args)

        if name in ("find_member_by_phone", "get_member_profile") and "preferred_language" in out:
            self.language[out["member_id"]] = out["preferred_language"]
        return out
