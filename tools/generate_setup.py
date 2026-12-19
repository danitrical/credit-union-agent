"""Drafts a setup file for a new credit union from its brief or rules.

    python3 tools/generate_setup.py ridgeway_rules.txt --name ridgeway
    -> config/ridgeway.json, validated, plus a list of values to confirm

Paste the credit union's brief or rules into a text file first. Claude fills Copperline's
setup structure with the new credit union's values. It never guesses or borrows Copperline's
values: anything the brief doesn't state is left empty (null) and listed. The agent refuses
to start on a setup with empty values, so each one has to be filled in before go live. Then:

    CU_CONFIG=config/ridgeway.json python3 tests/test_setup.py
    CU_CONFIG=config/ridgeway.json python3 agent/chat.py
"""
import argparse, json, os, re, sys

import anthropic

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, KIT)
from agent.session import call_model  # noqa: E402
from agent.setup_check import problems  # noqa: E402

TEMPLATE = os.path.join(KIT, "config", "copperline.json")

SYSTEM = """You turn a credit union's brief or rules into its setup file for a card disputes agent.

You get Copperline Credit Union's setup file as the template. Produce the new credit union's setup file:
- Exactly the same structure and keys as the template. Don't add or remove keys, sections or behaviors. Values must use the same allowed options the template uses.
- Fill a value only when the new brief states it. Name each section's approver only from people or roles in the new brief.
- Never guess, infer or copy Copperline's values. If the brief doesn't state a value (including approvers, switches, wording and lists), set it to null and add an entry to "_needs_confirmation": {"path": "section.key", "why": "not in the brief"}.
- If the brief states something the setup can't express, or something that belongs in ClaimDesk's own settings (auto provisional credit, written confirmation, holidays), add an entry to "_needs_confirmation" with "path": "not in setup" and say where it belongs.
- Rewrite each "_note" and the "_about" for the new credit union, saying only what the brief says.
Return only the JSON."""


def ask(client, messages):
    r = call_model(client, system=SYSTEM, messages=messages)
    text = " ".join(b.text for b in r.content if b.type == "text")
    m = re.search(r"\{.*\}", text, re.S)
    return text, (json.loads(m.group(0)) if m else None)


def fill_for_check(cfg, tmpl):
    """Stand in the template's value wherever the draft is empty, for the structure check only.
    The file that gets written keeps its empty values."""
    if isinstance(cfg, dict):
        t = tmpl if isinstance(tmpl, dict) else {}
        return {k: (t.get(k) if v is None else fill_for_check(v, t.get(k))) for k, v in cfg.items()}
    if isinstance(cfg, list):
        by_id = {x.get("id"): x for x in tmpl if isinstance(x, dict)} if isinstance(tmpl, list) else {}
        out = []
        for i, x in enumerate(cfg):
            if isinstance(x, dict):
                match = by_id.get(x.get("id")) or (tmpl[i] if isinstance(tmpl, list) and i < len(tmpl) and isinstance(tmpl[i], dict) else {})
                out.append(fill_for_check(x, match))
            else:
                out.append(x)
        return out
    return cfg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("brief", help="text file with the credit union's brief or rules")
    ap.add_argument("--name", required=True, help="short name for the file, e.g. ridgeway")
    a = ap.parse_args()
    with open(a.brief, encoding="utf-8") as f:
        brief = f.read()
    with open(TEMPLATE, encoding="utf-8") as f:
        template = f.read()
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": f"<template_setup>\n{template}\n</template_setup>\n\n<new_credit_union_brief>\n{brief}\n</new_credit_union_brief>"}]
    with open(TEMPLATE, encoding="utf-8") as f:
        tmpl = json.load(f)
    cfg = None
    for attempt in range(3):
        text, cfg = ask(client, messages)
        # Check structure with the empty values stood in by the template, so a value the brief
        # doesn't give is reported as "to fill in", not as an error to "fix" by guessing.
        issues = ["the reply isn't valid JSON"] if cfg is None else [p for p in problems(fill_for_check(cfg, tmpl)) if "no value yet" not in p]
        if not issues:
            break
        print(f"Draft {attempt + 1} had problems, asking for a fix: {issues}")
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": "Fix these problems and return the whole setup again:\n- " + "\n- ".join(issues)}]
    else:
        sys.exit("Couldn't produce a valid setup. Last problems:\n- " + "\n- ".join(issues))
    out = os.path.join(KIT, "config", f"{a.name}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    print(f"\nWrote {os.path.relpath(out, KIT)} (structure validated).")
    empty = [p for p in problems(cfg) if "no value yet" in p]
    if empty:
        print(f"\n{len(empty)} values the brief doesn't give. Fill these in; the agent won't start until you do:")
        for e in empty:
            print("- " + e)
    other = [t for t in cfg.get("_needs_confirmation", []) if t.get("path") == "not in setup"]
    for t in other:
        print(f"- Not in setup: {t.get('why')}")
    print(f"\nNext:\n  CU_CONFIG=config/{a.name}.json python3 tests/test_setup.py\n  CU_CONFIG=config/{a.name}.json python3 agent/chat.py")


if __name__ == "__main__":
    main()
