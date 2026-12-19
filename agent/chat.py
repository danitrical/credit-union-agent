"""Disputes agent: terminal chat (built from the kit's starter).

    python3 agent/chat.py                       # run from the kit folder
    CU_CONFIG=config/other.json python3 agent/chat.py

Commands while chatting: /time 2026-08-29T22:40:00-05:00 moves the clock, /log shows tool calls,
/out shows texts, emails and handoffs, /save file.md writes the transcript, /quit ends.
"""
import json, os, sys

import anthropic

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from mock.systems import Systems  # noqa: E402
from agent.session import Session, DEFAULT_CONFIG  # noqa: E402

CONFIG = os.environ.get("CU_CONFIG", DEFAULT_CONFIG)


def main():
    systems = Systems()
    client = anthropic.Anthropic()
    phone = input("Which phone is calling? (last 4 digits, see data/members.json): ").strip()
    session = Session(client, systems, phone, CONFIG)
    print("Connected. Type as the member.\n")
    while True:
        text = input("member> ").strip()
        if text in ("/quit", "/exit"):
            break
        if text.startswith("/time "):
            systems.set_now(text.split(" ", 1)[1]); print("clock:", systems.now.isoformat()); continue
        if text == "/log":
            print(json.dumps(systems.audit_log, indent=2, ensure_ascii=False)); continue
        if text == "/out":
            print(json.dumps(session.outputs(), indent=2, ensure_ascii=False)); continue
        if text.startswith("/save "):
            path = text.split(" ", 1)[1]
            with open(path, "w", encoding="utf-8") as f:
                f.write(session.markdown())
            print("saved", path); continue
        if not text:
            continue
        say = session.respond(text)
        print("agent>", say if say is not None else "[the model declined this turn]")


if __name__ == "__main__":
    main()
