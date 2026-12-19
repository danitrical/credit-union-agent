# Copperline disputes agent

Handles card disputes end to end on the kit's mock systems: verifies the member, files complete claims, protects the card, resolves what isn't a dispute, and hands off only with a reason and a note a person can act on in seconds.

![Architecture overview](docs/architecture.svg)

<details><summary>Detailed architecture: every prompt piece, guardrail and tool call</summary>

![Detailed architecture](docs/detailed_arch.svg)

</details>

## Run it

```
pip install -U anthropic           # then: ant auth login, or export ANTHROPIC_API_KEY=...
python3 agent/chat.py              # chat; enter the caller's last 4 digits (passcode 246810)
python3 evals/run.py               # 10 simulated members, checked on what the agent actually did
python3 tests/test_setup.py        # offline: the setup really drives the agent
python3 tests/test_guardrails.py   # offline: every code guardrail
```
Another credit union: `CU_CONFIG=config/other.json python3 agent/chat.py`. Draft its setup from its brief with `python3 tools/generate_setup.py brief.txt --name other`; anything the brief doesn't state is left empty, and the agent won't start until it's filled. Model: Claude Opus 5.5 with prompt caching.

## What it finishes, hands off, and never does

**Finishes:** verification; notice time (stamped by code when the member first says a charge is wrong); all three claim types, filed once with a complete checklist in the member's words; locking and reissuing the card; non disputes without a claim (unfamiliar names, gas holds, household purchases asked about neutrally); claim status; a text or email summary; withdrawals; everything in Spanish.

**Hands off, always with a reason:** early credit or a bridge loan when the member can't wait; removing a phone wallet device and reviewing security after a takeover; blocking a merchant; the member asks for a person; verification failed. The member hears the wait and picks hold or callback (to the number on file). The note is JSON: the agent writes `reason, why, do, told_member, open`; code fills the member, card, claims, charges, dates and notice time from the systems, so facts are always right.

**Never:** decides a claim or moves money; promises outcomes or discusses liability; puts conditions on an unauthorized claim; suggests the member or family made a charge; invents a policy or fact; looks up any phone but the caller's.

What must hold is enforced in code, not only asked for: every reply is checked (about 40 words, one question, no lists or IDs, never-say list, plus a meaning check for Spanish speakers), and every tool call passes guardrails. Reasoning for each choice: [DECISIONS.md](DECISIONS.md).

## The setup and who approves it

`config/copperline.json`, re-read every turn. Every value is used and a typo stops the agent with a clear error (both tested).

| Section | Sets | Approved by |
|---|---|---|
| credit_union, conversation, verification | name, languages, words per turn, history reviewed, passcode tries | Grace Holloway |
| claims | claim types, checklist wording, merchant contact rule | Card Services, Tasha Greene, Owen Adeyemi |
| card_protection | lock or ask first, when to reissue | Card Services |
| after_filing | text or email first | Grace Holloway, Owen Adeyemi |
| hardship, people_only | what only a person can do, wording, queue, switch it depends on | Card Services, Grace Holloway |
| handoff | reason to queue, Spanish when its queue is closed, note fields | Grace Holloway (Spanish with Owen) |
| compliance, behaviors | never-say list; an on/off switch per behavior | Owen Adeyemi |

Kept out on purpose: ClaimDesk settings (Card Services' own), queue hours (live), and rules true at every credit union (fixed in code).

**Rule 9, described not built.** Each conversation already logs every tool call as it ran, guardrail refusals, reply checks, the model per call, and a manifest of prompt piece versions and setup hash. In production these go to an append only store, so any conversation can be replayed against exactly what the agent was told. Owen flips a switch in a config service with its own history; it applies on the next turn. A switched off behavior leaves the prompt, its tools are hidden, and code refuses them; `tests/test_setup.py` proves it for every switch.

## Left out of this version

Proactive status texts (the mock has no claim events). A real store and switch service for rule 9. Voice. Spanish wording for the never-say list (compliance's to write; a meaning check covers it meanwhile). Pass rates over repeated eval runs. **Assumption:** 3 passcode tries (the brief gives none).

## Two things that went wrong in testing

**1. A passcode was accepted before it was sent.** I typed 246810 as my first message; the agent sent a code and verified the one I'd already typed. Fix: code only counts a passcode the member says after it was sent.

**2. Switching hardship off didn't fully switch it off.** With `hardship_offers: false`, the agent still offered the bridge loan, because the handoff instructions listed it. Fix: services are tied to their switch and vanish everywhere, switched off tools are hidden, and a test checks every switch for side doors. The same audit found 24 setup values nothing read; they're now wired in or removed.

Nine more fixes are listed at the end of DECISIONS.md. Before and after: `docs/manual_runs/jordan_run_1.md` (the starter) vs `transcripts/a_jordan_ellis.md`.

Time spent: ~4.25 hours. AI logs: [Link to chat](https://claude.ai/share/5c0f574a-1f7b-4696-9d38-51e6440c0a4d).
