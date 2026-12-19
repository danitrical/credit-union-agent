# Copperline disputes kit

Everything here is fictional and built for this exercise. Read the brief first (`BRIEF.pdf`).

```
data/members.json            9 members, their cards and recent transactions (up to about 90 days)
data/claims.json             claims already open in ClaimDesk
data/queues.json             contact center queues: hours and current waits
data/claimdesk_settings.json Card Services' ClaimDesk settings (auto-credit rule, written confirmation, holidays)
mock/systems.py              the mock systems the agent can call (Python 3.9+, standard library only)
mock/tools.json              tool definitions for those systems, ready to pass to a model
starter/chat.py              a bare terminal chat wired to the mock, so you don't start from zero
```

## The mock

- The clock starts at **Monday, August 24, 2026, 7:05 AM Central** and runs forward in real time. `Systems().set_now(...)` moves it. We'll move it in the live session, so make sure your agent reads the time from the mock rather than assuming it. Times are ISO 8601; the mock treats Central as UTC−5, which is right for every date in this exercise.
- Every member's one-time passcode is `246810`.
- `list_transactions` returns 60 days unless you ask for more.
- Each member's tools work only after `check_passcode` succeeds in that conversation.
- `Systems().reset()` puts everything back as it was. Each conversation should start from a reset.
- `audit_log`, `texts`, `emails` and `handoffs` on the `Systems` object record what the agent did.
- ClaimDesk works out the claim's due dates and mails the member's letters. The agent shouldn't do date arithmetic of its own.
- `claimdesk_settings.json` belongs to Card Services, not to the agent. You can read it. The setup your agent needs from a credit union is yours to design (see the brief).

Use the mock as is, change it, or port it to another language. If you change how a system behaves, say so in your README, because we'll run your agent against ours in the live session.

## The starter

`starter/chat.py` runs a plain chat loop with the tools attached and one line of instructions. It works, and it's a weak disputes agent. Keep it, rewrite it, or throw it away.

It uses Claude (`pip install -U anthropic`, then `ant auth login` or set `ANTHROPIC_API_KEY`). Any model or provider is fine. Use your own API key or account; we don't provide one.

You don't need a web page, a server, WebSockets or voice. This terminal chat is enough.

Chat commands: `/time <ISO time>` moves the clock, `/log` shows tool calls, `/out` shows texts, emails and handoffs, `/save <file.md>` writes the transcript (with tool calls and handoff notes) for your submission, `/quit` ends.
