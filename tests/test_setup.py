"""Offline checks that the setup file really drives the agent. No API calls.

    python3 tests/test_setup.py            # optional: CU_CONFIG=config/other.json

1. Every value in the setup is read by the code (no decorative settings).
2. Switching a behavior off removes it everywhere: its prompt text, its tools, and
   anything another piece says about it (the bridge loan leak).
3. Changing a value changes the prompt the agent gets.
"""
import copy, glob, json, os, re, sys, tempfile

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, KIT)
from agent.prompt_builder import build  # noqa: E402
from agent.session import tools_for  # noqa: E402

CONFIG = os.environ.get("CU_CONFIG", os.path.join(KIT, "config", "copperline.json"))
BASE = json.load(open(CONFIG, encoding="utf-8"))
failures = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        failures.append(msg)


def with_change(change):
    cfg = copy.deepcopy(BASE)
    change(cfg)
    t = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(cfg, t); t.close()
    prompt, _ = build(t.name)
    tools = [x["name"] for x in tools_for(cfg)]
    os.unlink(t.name)
    return prompt, tools


# 1. every value is used
code = " ".join(open(f, encoding="utf-8").read() for f in glob.glob(os.path.join(KIT, "agent", "*.py")) + glob.glob(os.path.join(KIT, "agent", "prompts", "*.md")))
NESTED_DATA = {"checklist", "reasons", "language_queue", "services", "behaviors"}
def walk(d, path=""):
    for k, v in d.items():
        if k.startswith("_") or k == "approved_by":
            continue
        p = f"{path}.{k}" if path else k
        if isinstance(v, dict) and k not in NESTED_DATA:
            walk(v, p)
        else:
            check(re.search(r"[\"']%s[\"']" % re.escape(k), code) is not None, f"setup value is read by the code: {p}")
walk(BASE)

# 2. switching a behavior off removes it everywhere
OFF = {
    "file_claims": (["create_claim", "update_claim"], ["create_claim"]),
    "lock_card": (["lock_card", "unlock_card"], ["lock the card"]),
    "reissue_card": (["reissue_card"], ["replacement"]),
    "withdraw_claims": (["withdraw_claim"], ["withdraw"]),
    "send_texts": (["send_text"], ["Text it", "text the member"]),
    "send_emails": (["send_email"], ["email it", "Email it", "email the member"]),
    "transfers": (["transfer_to_person"], ["hold for a person", "English speaking person now"]),
    "callbacks": (["book_callback"], ["a callback"]),
    "check_claim_status": (["get_claims"], ["existing claim"]),
    "resolve_non_disputes": ([], ["pending hold, like"]),
    "hardship_offers": ([], ["bridge loan", "credit you early"]),
}
for b, (tools_gone, phrases_gone) in OFF.items():
    prompt, tools = with_change(lambda c, b=b: c["behaviors"].__setitem__(b, False))
    for t in tools_gone:
        check(t not in tools, f"{b} off: tool {t} hidden from the model")
    for ph in phrases_gone:
        check(ph not in prompt, f"{b} off: prompt no longer says '{ph}'")
prompt, tools = with_change(lambda c: (c["behaviors"].__setitem__("transfers", False), c["behaviors"].__setitem__("callbacks", False)))
check("bridge loan" not in prompt and "Handing off" not in prompt, "transfers and callbacks both off: no handoffs and no offers that need a person")

# 3. changing a value changes the prompt
def has(change, phrase, msg, present=True):
    prompt, _ = with_change(change)
    check((phrase in prompt) == present, msg)
has(lambda c: c["conversation"].__setitem__("max_words_per_turn", 50), "never more than 50", "max_words_per_turn 50 reaches the prompt")
has(lambda c: c["conversation"].__setitem__("ask_about_other_charges_days", 90), "last 90 days", "ask_about_other_charges_days 90 reaches the checklist")
has(lambda c: c["verification"].__setitem__("max_attempts", 5), "After 5 wrong codes", "max_attempts 5 reaches the prompt")
has(lambda c: c["claims"].__setitem__("enabled_types", ["unauthorized", "duplicate_or_wrong_amount"]), "merchant_dispute:", "merchant_dispute disabled: not offered as a claim type", present=False)
has(lambda c: c["claims"].__setitem__("merchant_contact_first", "require"), "ask them to contact the merchant first", "merchant_contact_first 'require' reaches the prompt")
has(lambda c: c["claims"].__setitem__("pending_hold_expected_drop_days", "2 to 5"), "within 2 to 5 days", "pending_hold_expected_drop_days reaches the prompt")
has(lambda c: c["card_protection"].__setitem__("lock_needs_member_ok", True), "ask if they'd like the card locked", "lock_needs_member_ok true: agent asks before locking")
has(lambda c: c["card_protection"].__setitem__("reissue_needs_member_ok", False), "Reissue it, then tell them", "reissue_needs_member_ok false: no confirmation question")
has(lambda c: c["card_protection"].__setitem__("reissue_when", ["card_lost_or_stolen"]), "used without permission", "reissue_when narrowed: only lost or stolen", present=False)
has(lambda c: c["after_filing"].__setitem__("summary_channel_order", ["email", "text"]), "Email it; if there's no email", "summary_channel_order email first reaches the prompt")
has(lambda c: c["handoff"]["spanish_queue_closed"].__setitem__("offer_english_rep", False), "Don't transfer them to an English queue", "offer_english_rep false: Spanish callback only")
has(lambda c: c["compliance"]["never_say"].append("no worries"), '"no worries"', "never_say additions reach the prompt")
has(lambda c: c["credit_union"].__setitem__("assistant_name", "Ridgeway's assistant"), "You are Ridgeway's assistant", "assistant_name reaches the prompt")
has(lambda c: c["credit_union"].__setitem__("languages", ["en"]), "Everything works the same in English.", "languages reach the prompt")
has(lambda c: c["people_only"]["services"][1].__setitem__("say", "start a payday advance up to $300"), "payday advance up to $300", "people_only wording reaches the prompt")

print(f"\n{'ALL PASS' if not failures else str(len(failures)) + ' FAILED'}")
sys.exit(1 if failures else 0)
