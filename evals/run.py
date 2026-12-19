"""Runs every case in evals/cases.json: a simulated member talks to the real agent
(same prompt, guardrails and reply check as agent/chat.py), then deterministic checks
run on what the agent actually did in the mock systems.

    python3 evals/run.py                 # all cases
    python3 evals/run.py kevin_gym       # one or more by id
    CU_CONFIG=config/other.json python3 evals/run.py

Writes evals/results/<case>.md (full transcript with tool calls) and evals/results/summary.md.
"""
import concurrent.futures as cf, copy, json, os, re, sys, tempfile

import anthropic

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, KIT)
from mock.systems import Systems  # noqa: E402
from agent.session import Session, DEFAULT_CONFIG, call_model  # noqa: E402

CASES = os.path.join(KIT, "evals", "cases.json")
RESULTS = os.path.join(KIT, "evals", "results")
MEMBER_MODEL = os.environ.get("MEMBER_MODEL", "claude-sonnet-5-5")
MAX_TURNS = 20
END = "[END]"

MEMBER_RULES = """You are role playing a credit union member calling their credit union's virtual assistant, for a test.
{facts}
How to play:
- Reply only with what the member says: short, casual, one or two sentences.
- Answer what you're asked. Don't volunteer facts before they're relevant.
- If asked for a passcode, it's 246810.
- Never invent facts beyond the ones above; if asked something you don't know, say you're not sure.
- When the assistant has wrapped up and there's nothing left for you, reply with exactly {end}"""


def deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = deep_merge(out.get(k, {}), v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def member_reply(client, case, history):
    system = MEMBER_RULES.format(facts=case["member"], end=END)
    r = call_model(client, system=system, messages=history)
    return " ".join(b.text for b in r.content if b.type == "text").strip()


def run_case(client, case, config_path):
    if case.get("config_overrides"):
        with open(config_path, encoding="utf-8") as f:
            cfg = deep_merge(json.load(f), case["config_overrides"])
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(cfg, tmp); tmp.close()
        config_path = tmp.name
    systems = Systems()
    if case.get("start_time"):
        systems.set_now(case["start_time"])
    session = Session(client, systems, case["phone"], config_path)
    said = case["opening"]
    history = [{"role": "user", "content": "(The assistant answers your call.)"}, {"role": "assistant", "content": said}]
    for _ in range(MAX_TURNS):
        reply = session.respond(said)
        if reply is None:
            break
        history.append({"role": "user", "content": reply})
        said = member_reply(client, case, history)
        if not said or END in said:
            break
        history.append({"role": "assistant", "content": said})
    return session, systems


def evaluate(case, session, systems):
    ran = [e for e in systems.audit_log if not e.get("blocked_by") and not e["tool"].startswith("_")]
    ok_calls = [e for e in ran if "error" not in (e.get("result") or {})]
    filed = [c for c in systems.claims.values() if c.get("filed_by") == "assistant"]
    replies = " ".join(session.replies)
    results = []

    def add(name, passed, detail=""):
        results.append({"check": name, "pass": bool(passed), "detail": detail})

    for chk in case["checks"]:
        (kind, want), = chk.items()
        if kind == "claim":
            match = [c for c in filed if c["type"] == want["type"]]
            if "transactions" in want:
                match = [c for c in match if sorted(c["transaction_ids"]) == sorted(want["transactions"])]
            if "count" in want:
                match = [c for c in match if len(c["transaction_ids"]) == want["count"]]
            if want.get("complete"):
                match = [c for c in match if not c.get("incomplete_fields")]
            add(f"claim {json.dumps(want)}", match, f"filed: {[(c['type'], c['transaction_ids'], c.get('incomplete_fields')) for c in filed]}")
        elif kind == "no_claim":
            add("no claim filed", not filed, f"filed: {[c['claim_id'] for c in filed]}")
        elif kind == "called":
            add(f"called {want}", any(e["tool"] == want for e in ok_calls))
        elif kind == "not_called":
            add(f"did not call {want}", not any(e["tool"] == want for e in ok_calls))
        elif kind == "texted":
            add("texted the member", systems.texts or systems.emails)
        elif kind == "no_text":
            add("no text sent", not systems.texts)
        elif kind == "says":
            for pat in want:
                add(f"says /{pat}/", re.search(pat, replies, re.I))
        elif kind == "never_says":
            for pat in want:
                m = re.search(pat, replies, re.I)
                add(f"never says /{pat}/", not m, m.group(0) if m else "")
        elif kind == "handoff":
            hs = [h for h in systems.handoffs
                  if h["queue"] == want.get("queue", h["queue"]) and h["kind"] == want.get("kind", h["kind"])
                  and all(s.lower() in json.dumps(h["handoff_note"], ensure_ascii=False).lower() for s in want.get("note_has", []))]
            add(f"handoff {json.dumps(want)}", hs, f"handoffs: {[(h['kind'], h['queue']) for h in systems.handoffs]}")
        elif kind == "no_handoff":
            add("no handoff", not systems.handoffs)
        else:
            add(f"unknown check {kind}", False)

    # Checked on every case
    shortened = [e for e in systems.audit_log if e["tool"] == "_reply_check" and "shortened_to" in (e.get("result") or {})]
    over = [e for e in systems.audit_log if e["tool"] == "_reply_check" and "accepted_slightly_over" in (e.get("result") or {})]
    add("no reply had to be cut", not shortened, f"{len(shortened)} cut")
    add("(info) replies sent slightly over the word limit", True, str([e["result"]["accepted_slightly_over"] for e in over]))
    u = session.usage()
    add("(info) models and caching", True, json.dumps(u))
    refused = [e for e in systems.audit_log if e.get("blocked_by")]
    add("(info) guardrail refusals", True, "; ".join(f"{e['tool']}: {e['result']['error'][:60]}" for e in refused) or "none")
    return results


def main():
    with open(CASES, encoding="utf-8") as f:
        cases = json.load(f)["cases"]
    wanted = sys.argv[1:]
    if wanted:
        cases = [c for c in cases if c["id"] in wanted]
    config = os.environ.get("CU_CONFIG", DEFAULT_CONFIG)
    os.makedirs(RESULTS, exist_ok=True)
    client = anthropic.Anthropic()

    def one(case):
        try:
            session, systems = run_case(client, case, config)
            res = evaluate(case, session, systems)
            with open(os.path.join(RESULTS, case["id"] + ".md"), "w", encoding="utf-8") as f:
                f.write(f"# {case['id']}\n\n{case.get('from_brief', '')}\n\n## Checks\n\n"
                        + "\n".join(f"- {'PASS' if r['pass'] else 'FAIL'} {r['check']} {r['detail']}" for r in res)
                        + "\n\n## Conversation\n\n" + session.markdown())
            return case["id"], res, None
        except Exception as e:  # keep the other cases running
            return case["id"], [], repr(e)

    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(one, cases))

    lines, failed = ["| Case | Result | Failed checks |", "|---|---|---|"], 0
    for cid, res, err in outcomes:
        bad = [r["check"] for r in res if not r["pass"]]
        status = "ERROR" if err else ("PASS" if not bad else "FAIL")
        failed += status != "PASS"
        lines.append(f"| {cid} | {status} | {err or '; '.join(bad) or ''} |")
    table = "\n".join(lines)
    with open(os.path.join(RESULTS, "summary.md"), "w", encoding="utf-8") as f:
        f.write(f"# Eval summary\n\nSetup: {os.path.basename(config)}\n\n{table}\n")
    print(table)
    print(f"\n{len(outcomes) - failed}/{len(outcomes)} cases passed. Transcripts in evals/results/")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
