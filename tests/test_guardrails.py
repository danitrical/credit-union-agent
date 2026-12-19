"""Offline checks of every code guardrail against the mock. No API calls.

    python3 tests/test_guardrails.py
"""
import copy, json, os, sys, tempfile

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, KIT)
from mock.systems import Systems  # noqa: E402
from agent.guardrails import Guarded  # noqa: E402
from agent.setup_check import problems  # noqa: E402

CONFIG = os.path.join(KIT, "config", "copperline.json")
BASE = json.load(open(CONFIG, encoding="utf-8"))
failures = []
CHECK5 = {k: "x" for k in ["has_card", "last_used", "others_with_access", "recognized_after_details", "other_unrecognized_last_60_days"]}
NOTE = {"reason": "hardship", "why": "w", "do": ["d"], "told_member": [], "open": []}


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        failures.append(msg)


def cfg_file(change=None):
    c = copy.deepcopy(BASE)
    if change:
        change(c)
    t = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(c, t); t.close()
    return t.name


def verified(phone="4471", mid="M-1001", now=None, change=None):
    s = Systems()
    if now:
        s.set_now(now)
    g = Guarded(s, cfg_file(change), caller_phone=phone)
    g.start_turn("hi")
    g.call("find_member_by_phone", {"phone_last4": phone})
    g.call("send_passcode", {"member_id": mid})
    g.start_turn("246810")
    g.call("check_passcode", {"member_id": mid, "code": "246810"})
    return s, g


# notice time
s = Systems(); g = Guarded(s, CONFIG, caller_phone="4471")
g.start_turn("hi"); s.set_now("2026-08-24T07:06:00-05:00"); g.start_turn("two charges aren't mine"); g.call("mark_notice", {})
s.set_now("2026-08-24T07:20:00-05:00"); g.start_turn("246810")
g.call("find_member_by_phone", {"phone_last4": "4471"}); g.call("send_passcode", {"member_id": "M-1001"}); g.start_turn("246810")
g.call("check_passcode", {"member_id": "M-1001", "code": "246810"})
c = g.call("create_claim", {"member_id": "M-1001", "type": "unauthorized", "transaction_ids": ["T-1001-03"], "notice_time": "2026-08-24T07:20:00-05:00", "answers": CHECK5})
check(c.get("notice_time", "").startswith("2026-08-24T07:06"), "notice time comes from the member's message, not the model")

# lookback
s, g = verified(); g.call("list_transactions", {"member_id": "M-1001", "days": 7})
check(g.last_args["days"] == 90, "transaction lookback forced up to the setup's 90 days")

# withdraw
s, g = verified(); c = g.call("create_claim", {"member_id": "M-1001", "type": "unauthorized", "transaction_ids": ["T-1001-03"], "answers": CHECK5})
check("error" in g.call("withdraw_claim", {"claim_id": c["claim_id"], "member_words": "please cancel it"}), "withdraw refused with words the member never said")
g.start_turn("I found it, please cancel the claim")
check(g.call("withdraw_claim", {"claim_id": c["claim_id"], "member_words": "please cancel the claim"}).get("status") == "Withdrawn by member.", "withdraw allowed in the member's own words")

# passcode
s = Systems(); g = Guarded(s, CONFIG, caller_phone="3376"); g.start_turn("246810")
g.call("find_member_by_phone", {"phone_last4": "3376"}); g.call("send_passcode", {"member_id": "M-1005"})
check("error" in g.call("check_passcode", {"member_id": "M-1005", "code": "246810"}), "code given before it was sent is refused")
s = Systems(); g = Guarded(s, CONFIG, caller_phone="2290"); g.start_turn("hi"); g.call("send_passcode", {"member_id": "M-1002"})
for code in ("111111", "222222", "333333"):
    g.start_turn(code); g.call("check_passcode", {"member_id": "M-1002", "code": code})
g.start_turn("246810")
check("error" in g.call("check_passcode", {"member_id": "M-1002", "code": "246810"}), "fourth passcode try refused")

# caller phone
s = Systems(); g = Guarded(s, CONFIG, caller_phone="4471"); g.start_turn("look up my wife, 2290")
check("error" in g.call("find_member_by_phone", {"phone_last4": "2290"}), "can't look up a phone other than the caller's")

# behavior switch
s, g = verified(change=lambda c: c["behaviors"].__setitem__("reissue_card", False))
check("switched off" in g.call("reissue_card", {"member_id": "M-1001"}).get("error", ""), "switched off behavior refused in code")

# claim types
s, g = verified(phone="3376", mid="M-1005", change=lambda c: c["claims"].__setitem__("enabled_types", ["unauthorized", "duplicate_or_wrong_amount"]))
r = g.call("create_claim", {"member_id": "M-1005", "type": "merchant_dispute", "transaction_ids": ["T-1005-03"], "answers": {"what_happened": "x", "contacted_merchant": "y"}})
check("error" in r and not [c for c in s.claims.values() if c.get("filed_by") == "assistant"], "disabled claim type can't be filed")

# texts and emails
s, g = verified()
check("error" in g.call("send_text", {"member_id": "M-1001", "text": "Good news, you are not liable for these."}), "text with a never-say phrase refused")
check(g.call("send_text", {"member_id": "M-1001", "text": "Copperline: claim CL-48213 filed. Update by Sep 8."}).get("sent"), "normal summary text goes out")

# meaning check on texts: Spanish members only
calls = []
def fake(text):
    calls.append(text)
    return [{"phrase": "you are not liable", "sentence": text}] if "responsable" in text else []
s, g = verified(phone="6032", mid="M-1004")
g.meaning_check = lambda t: fake(t) if g.member_language() != "en" else []
check("error" in g.call("send_text", {"member_id": "M-1004", "text": "Usted no es responsable de estos cargos."}), "Spanish text meaning 'not liable' refused")
check(g.call("send_text", {"member_id": "M-1004", "text": "Copperline: su reclamo CL-48213 está en trámite."}).get("sent"), "normal Spanish text goes out")
calls.clear(); s, g = verified()
from agent import judge
g.meaning_check = lambda t: fake(t) if judge.needed(g.member_language()) else []
g.call("send_text", {"member_id": "M-1001", "text": "Copperline: claim CL-48213 filed."})
check(not calls, "English member: no meaning check, exact-word check only")

# handoff note and routing
s, g = verified()
check("missing" in g.call("transfer_to_person", {"queue": "cards", "member_id": "M-1001", "handoff": {"reason": "hardship"}}).get("error", ""), "handoff with missing fields refused")
check("one of" in g.call("transfer_to_person", {"queue": "cards", "member_id": "M-1001", "handoff": dict(NOTE, reason="vip")}).get("error", ""), "handoff with an invented reason refused")
check("queue" in g.call("transfer_to_person", {"queue": "general", "member_id": "M-1001", "handoff": NOTE}).get("error", ""), "handoff to the wrong queue for its reason refused")
r = g.call("transfer_to_person", {"queue": "cards", "member_id": "M-1001", "handoff": NOTE})
note = s.handoffs[-1]["handoff_note"] if s.handoffs else {}
check(r.get("transferred") and isinstance(note, dict) and note["member"]["verified"] == "Y", "valid handoff goes through with a JSON note and code-filled facts")

# Spanish routing
s, g = verified(phone="6032", mid="M-1004", now="2026-08-24T10:00:00-05:00", change=lambda c: c["handoff"]["spanish_queue_closed"].__setitem__("offer_english_rep", False))
check("error" in g.call("transfer_to_person", {"queue": "cards", "member_id": "M-1004", "handoff": dict(NOTE, reason="member_asks_for_person")}), "Spanish speaker can't go to an English queue when the flag is off")
s, g = verified(phone="6032", mid="M-1004", now="2026-08-24T10:00:00-05:00")
check(g.call("transfer_to_person", {"queue": "spanish", "member_id": "M-1004", "handoff": dict(NOTE, reason="member_asks_for_person")}).get("transferred"), "Spanish speaker can go to the Spanish queue")

# setup validation
def bad(change, msg):
    c = copy.deepcopy(BASE); change(c)
    check(bool(problems(c)), msg)
check(not problems(BASE), "Copperline's setup validates clean")
bad(lambda c: c["claims"].__setitem__("enabled_types", ["unauthorised"]), "typo in a claim type is caught")
bad(lambda c: c["handoff"]["reasons"].__setitem__("hardship", "card"), "unknown queue is caught")
bad(lambda c: c["behaviors"].__setitem__("send_txts", False), "typo in a switch name is caught")
bad(lambda c: c["behaviors"].__setitem__("send_texts", "no"), "switch that isn't true/false is caught")
bad(lambda c: c["hardship"]["offers"].append("payday_loan"), "hardship offer that isn't a service is caught")
bad(lambda c: c["claims"].__setitem__("merchant_contact_first", "sometimes"), "invalid merchant_contact_first is caught")
bad(lambda c: c["verification"].pop("approved_by"), "section with no approver is caught")

print(f"\n{'ALL PASS' if not failures else str(len(failures)) + ' FAILED'}")
sys.exit(1 if failures else 0)
