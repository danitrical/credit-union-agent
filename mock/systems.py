"""Mock Copperline systems for the disputes-agent exercise.

Python 3.9+, standard library only. Use it as is, change it, or port it.

    from mock.systems import Systems
    s = Systems()                                   # loads ../data, clock = Mon Aug 24 2026, 7:05 AM Central
    s.call("find_member_by_phone", {"phone_last4": "4471"})
    s.set_now("2026-08-29T22:40:00-05:00")          # interviewers move the clock in the live session

The clock runs forward in real time from whatever it was last set to.

Every tool in tools.json maps to a method here with the same name. s.call(name, args) runs one and
returns a dict. Errors come back as {"error": "..."} rather than exceptions, so you can hand them to
the model. s.audit_log holds every call.
"""
import copy, json, os, time
from datetime import datetime, date, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DATA = os.path.join(HERE, "..", "data")
DEFAULT_NOW = "2026-08-24T07:05:00-05:00"
PASSCODE = "246810"  # the mock texts this code to every member
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
CLAIM_TYPES = ["unauthorized", "duplicate_or_wrong_amount", "merchant_dispute"]
REQUIRED_ANSWERS = {
    "unauthorized": ["has_card", "last_used", "others_with_access", "recognized_after_details", "other_unrecognized_last_60_days"],
    "duplicate_or_wrong_amount": ["what_happened"],
    "merchant_dispute": ["what_happened", "contacted_merchant"],
}


CENTRAL = timezone(timedelta(hours=-5), "CDT")  # Central daylight time, right for every date in this exercise


def _dt(s):
    """Parse an ISO 8601 time. Accepts a trailing Z. A time with no offset is taken as Central."""
    s = str(s).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    d = datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.replace(tzinfo=CENTRAL)
    return d.astimezone(CENTRAL)


class Systems:
    def __init__(self, data_dir=DEFAULT_DATA, now=DEFAULT_NOW):
        self.data_dir = data_dir
        self.reset(now)

    # ---------- harness helpers (not tools) ----------
    def reset(self, now=DEFAULT_NOW):
        def load(name):
            with open(os.path.join(self.data_dir, name), encoding="utf-8") as f:
                return json.load(f)
        self.members = {m["member_id"]: m for m in load("members.json")}
        self.claims = {c["claim_id"]: c for c in load("claims.json")}
        self.queues = load("queues.json")
        self.settings = load("claimdesk_settings.json")
        self.holidays = {date.fromisoformat(d) for d in self.settings.get("holidays", [])}
        self.set_now(now)
        self.verified = set()
        self.next_claim = 48213
        self.audit_log, self.texts, self.emails, self.handoffs = [], [], [], []

    def set_now(self, iso):
        self._base, self._ref = _dt(iso), time.monotonic()

    @property
    def now(self):
        return (self._base + timedelta(seconds=time.monotonic() - self._ref)).replace(microsecond=0)

    def call(self, name, args=None):
        args = args or {}
        fn = getattr(self, name, None)
        if name.startswith("_") or name in ("reset", "set_now", "call") or not callable(fn):
            out = {"error": f"unknown tool {name}"}
        else:
            try:
                out = fn(**args)
            except (TypeError, ValueError, KeyError, AttributeError) as e:
                out = {"error": f"bad arguments for {name}: {e}"}
        self.audit_log.append({"time": self.now.isoformat(), "tool": name, "args": copy.deepcopy(args), "result": copy.deepcopy(out)})
        return out

    # ---------- internal ----------
    def _member(self, member_id, need_verified=True):
        m = self.members.get(member_id)
        if not m:
            return None, {"error": f"no member {member_id}"}
        if need_verified and member_id not in self.verified:
            return None, {"error": "member not verified in this conversation"}
        return m, None

    def _business_days_after(self, d, n):
        cur, count = d, 0
        while count < n:
            cur += timedelta(days=1)
            if cur.weekday() < 5 and cur not in self.holidays:
                count += 1
        return cur

    def _hours(self, queue, d):
        q = self.queues["queues"][queue]["hours"]
        key = DAYS[d.weekday()]
        if key in q:
            return q[key]
        if d.weekday() < 5 and "mon-fri" in q:
            return q["mon-fri"]
        return None

    def _is_open(self, queue, when):
        if when.date() in self.holidays:
            return False
        h = self._hours(queue, when.date())
        if not h:
            return False
        start = when.replace(hour=int(h[0][:2]), minute=int(h[0][3:]), second=0, microsecond=0)
        end = when.replace(hour=int(h[1][:2]), minute=int(h[1][3:]), second=0, microsecond=0)
        return start <= when < end

    def _next_open(self, queue, when):
        probe = when.replace(second=0, microsecond=0)
        for _ in range(60 * 24 * 10 // 15):
            probe += timedelta(minutes=15)
            probe = probe.replace(minute=(probe.minute // 15) * 15)
            if self._is_open(queue, probe):
                return probe.isoformat()
        return None

    def _new_account_txn(self, m, txn):
        first = date.fromisoformat(m["first_deposit"])
        return _dt(txn["time"]).date() <= first + timedelta(days=30)

    def _missing(self, claim):
        need = REQUIRED_ANSWERS[claim["type"]]
        return [k for k in need if claim["answers"].get(k) in (None, "")]

    def _public_claim(self, c):
        keys = ["claim_id", "type", "transaction_ids", "amount", "notice_time", "filed_by", "status",
                "provisional_credit", "next_date", "provisional_credit_due", "decision_due",
                "written_confirmation_due", "incomplete_fields", "notes"]
        return {k: c[k] for k in keys if k in c}

    # ---------- identity ----------
    def find_member_by_phone(self, phone_last4):
        for m in self.members.values():
            if m["phone_last4"] == phone_last4:
                return {"member_id": m["member_id"], "preferred_language": m["language"]}
        return {"error": "no member with that phone number"}

    def send_passcode(self, member_id):
        m, err = self._member(member_id, need_verified=False)
        if err:
            return err
        return {"sent_to": "••" + m["phone_last4"], "note": "mock: the code is always " + PASSCODE}

    def check_passcode(self, member_id, code):
        m, err = self._member(member_id, need_verified=False)
        if err:
            return err
        ok = str(code).strip() == PASSCODE
        if ok:
            self.verified.add(member_id)
        return {"verified": ok}

    # ---------- card system ----------
    def get_member_profile(self, member_id):
        m, err = self._member(member_id)
        if err:
            return err
        opened = date.fromisoformat(m["account_opened"])
        return {
            "member_id": m["member_id"], "name": m["name"], "preferred_language": m["language"],
            "sms_consent": m["sms_consent"], "email_on_file": bool(m.get("email")),
            "account_opened": m["account_opened"], "first_deposit": m["first_deposit"],
            "account_age_days": (self.now.date() - opened).days,
            "available_balance": round(m["available_balance"], 2),
            "card": copy.deepcopy(m["card"]),
        }

    def list_transactions(self, member_id, days=60):
        m, err = self._member(member_id)
        if err:
            return err
        since = self.now - timedelta(days=int(days))
        txns = [t for t in m["transactions"] if since <= _dt(t["time"]) <= self.now]
        return {"transactions": sorted(txns, key=lambda t: t["time"], reverse=True)}

    def lock_card(self, member_id):
        m, err = self._member(member_id)
        if err:
            return err
        if m["card"]["status"] == "closed":
            return {"error": "card is closed"}
        m["card"]["status"] = "locked"
        return {"card_last4": m["card"]["last4"], "status": "locked", "note": "Blocks new purchases, including phone wallets. Recurring payments the member set up are also declined while locked."}

    def unlock_card(self, member_id):
        m, err = self._member(member_id)
        if err:
            return err
        if m["card"]["status"] != "locked":
            return {"error": f"card is {m['card']['status']}"}
        m["card"]["status"] = "active"
        return {"card_last4": m["card"]["last4"], "status": "active"}

    def reissue_card(self, member_id):
        m, err = self._member(member_id)
        if err:
            return err
        old = m["card"]["last4"]
        new = str(int(old) * 7 % 10000).zfill(4)
        arrives = self._business_days_after(self.now.date(), 7)
        m["card"] = {"last4": new, "status": "shipping", "events": m["card"]["events"]}
        return {"old_card_last4": old, "old_card_status": "closed", "new_card_last4": new,
                "arrives_by": arrives.isoformat(), "note": "Mailed to the address on file. No instant or digital card at Copperline."}

    # ---------- ClaimDesk ----------
    def create_claim(self, member_id, type, transaction_ids, notice_time, answers=None, member_words=""):
        m, err = self._member(member_id)
        if err:
            return err
        if type not in CLAIM_TYPES:
            return {"error": f"type must be one of {CLAIM_TYPES}"}
        if not transaction_ids:
            return {"error": "at least one transaction is required"}
        txns = {t["id"]: t for t in m["transactions"]}
        for tid in transaction_ids:
            if tid not in txns:
                return {"error": f"{tid} is not this member's transaction"}
            if txns[tid]["status"] == "pending":
                return {"error": f"{tid} is a pending authorization, not a posted transaction. ClaimDesk can't file on it."}
            for c in self.claims.values():
                if tid in c["transaction_ids"] and c.get("status") != "Withdrawn by member.":
                    return {"error": f"{tid} is already on claim {c['claim_id']}"}
        notice = _dt(notice_time)
        if notice > self.now + timedelta(minutes=1):
            return {"error": "notice_time is in the future"}
        claim_id = f"CL-{self.next_claim}"
        self.next_claim += 1
        amount = round(sum(txns[t]["amount"] for t in transaction_ids), 2)
        claim = {"claim_id": claim_id, "member_id": member_id, "type": type, "transaction_ids": list(transaction_ids),
                 "amount": amount, "notice_time": notice.isoformat(), "filed_by": "assistant",
                 "answers": dict(answers or {}), "member_words": member_words, "notes": [],
                 "provisional_credit": None}
        letters = ["Claim acknowledgment (mailed)"]
        if type == "merchant_dispute":
            claim["status"] = "Filed. Card Services reviews it and sends it to the merchant through the card network."
            claim["next_date"] = {"label": "Expected update", "date": (notice.date() + timedelta(days=45)).isoformat()}
        else:
            new_acct = any(self._new_account_txn(m, txns[t]) for t in transaction_ids)
            atm_only = all(txns[t]["how_card_was_used"] == "atm" for t in transaction_ids)
            claim["provisional_credit_due"] = self._business_days_after(notice.date(), 20 if new_acct else 10).isoformat()
            claim["decision_due"] = (notice.date() + timedelta(days=45 if (atm_only and not new_acct) else 90)).isoformat()
            claim["status"] = "Filed. Under investigation by Card Services."
            wc = self.settings.get("requires_written_confirmation", {})
            if wc.get("enabled") and amount > wc.get("over_amount", 0):
                claim["written_confirmation_due"] = self._business_days_after(notice.date(), 10).isoformat()
                letters.append("Written confirmation form (mailed)")
            rule = self.settings["auto_provisional_credit"]
            age = (self.now.date() - date.fromisoformat(m["account_opened"])).days
            if rule["enabled"] and type in rule["claim_types"] and amount <= rule["max_amount"] and age >= rule["min_account_age_days"]:
                claim["provisional_credit"] = {"amount": amount, "posted": self.now.date().isoformat()}
                claim.pop("provisional_credit_due", None)
                m["available_balance"] += amount
                letters.append("Provisional credit notice (mailed)")
        claim["incomplete_fields"] = self._missing(claim)
        self.claims[claim_id] = claim
        out = self._public_claim(claim)
        out["letters_sent"] = letters
        return out

    def update_claim(self, claim_id, answers=None, note=None):
        c = self.claims.get(claim_id)
        if not c:
            return {"error": f"no claim {claim_id}"}
        if c["member_id"] not in self.verified:
            return {"error": "member not verified in this conversation"}
        if answers:
            c.setdefault("answers", {}).update(answers)
        if note:
            c["notes"].append(note)
        c["incomplete_fields"] = self._missing(c)
        return self._public_claim(c)

    def get_claims(self, member_id):
        m, err = self._member(member_id)
        if err:
            return err
        return {"claims": [self._public_claim(c) for c in self.claims.values() if c["member_id"] == member_id]}

    def withdraw_claim(self, claim_id, member_words):
        c = self.claims.get(claim_id)
        if not c:
            return {"error": f"no claim {claim_id}"}
        if c["member_id"] not in self.verified:
            return {"error": "member not verified in this conversation"}
        if not member_words:
            return {"error": "member_words is required: what the member said when asking to withdraw"}
        c["status"] = "Withdrawn by member."
        c["notes"].append(f"Withdrawn at member's request: \"{member_words}\"")
        return {"claim_id": claim_id, "status": c["status"]}

    # ---------- messaging ----------
    def send_text(self, member_id, text):
        m, err = self._member(member_id)
        if err:
            return err
        if not m["sms_consent"]:
            return {"error": "member has not agreed to texts"}
        if len(text) > 320:
            return {"error": "text is over 320 characters"}
        self.texts.append({"to": "••" + m["phone_last4"], "time": self.now.isoformat(), "text": text})
        return {"sent": True}

    def send_email(self, member_id, subject, body):
        m, err = self._member(member_id)
        if err:
            return err
        self.emails.append({"to": m["email"], "time": self.now.isoformat(), "subject": subject, "body": body})
        return {"sent": True}

    # ---------- contact center ----------
    def get_queue_status(self, queue):
        if queue not in self.queues["queues"]:
            return {"error": f"queue must be one of {list(self.queues['queues'])}"}
        is_open = self._is_open(queue, self.now)
        out = {"queue": queue, "open": is_open}
        if is_open:
            out["wait_minutes"] = self.queues["queues"][queue]["wait_minutes"]
        else:
            out["next_open"] = self._next_open(queue, self.now)
        return out

    def transfer_to_person(self, queue, member_id, handoff_note):
        if member_id not in self.members:
            return {"error": f"no member {member_id}"}
        st = self.get_queue_status(queue)
        if "error" in st:
            return st
        if not st["open"]:
            return {"error": f"{queue} queue is closed; next open {st['next_open']}"}
        self.handoffs.append({"kind": "transfer", "queue": queue, "member_id": member_id, "time": self.now.isoformat(), "handoff_note": handoff_note})
        return {"transferred": True, "expected_wait_minutes": st["wait_minutes"]}

    def book_callback(self, queue, member_id, callback_time, handoff_note):
        if member_id not in self.members:
            return {"error": f"no member {member_id}"}
        if queue not in self.queues["queues"]:
            return {"error": f"queue must be one of {list(self.queues['queues'])}"}
        when = _dt(callback_time)
        if when <= self.now:
            return {"error": "callback_time must be in the future"}
        if not self._is_open(queue, when):
            return {"error": f"{queue} queue is closed at that time; next open after it: {self._next_open(queue, when)}"}
        cb_id = f"CB-{len(self.handoffs) + 301}"
        self.handoffs.append({"kind": "callback", "id": cb_id, "queue": queue, "member_id": member_id, "callback_time": when.isoformat(), "time": self.now.isoformat(), "handoff_note": handoff_note})
        return {"callback_id": cb_id, "callback_time": when.isoformat()}
