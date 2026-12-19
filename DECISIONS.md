# Decisions and why

Talking points for the live session. Each one: what we decided, why, and what it costs.

## The setup file

**1. One setup file per credit union, in JSON** (`config/copperline.json`)
Why: matches the kit's data, works on any Python, no extra package.
Cost: JSON has no comments, so each section carries `approved_by` and a `_note` field instead.
(First draft was TOML for comments; switched to JSON for consistency and portability.)

**2. What counts as setup**
Test: it changes from one credit union to the next, and someone there signs off on it.
Passes: claim types, checklist wording, card protection, hardship offers, handoff routing, behavior switches.
Fails, so it lives elsewhere: rules true everywhere (never decide a claim, never post money, never promise an outcome, ask about household use neutrally) live in code and the prompt.

**3. No guesses in the setup**
Every value comes from the brief. Anything the brief doesn't give is marked ASSUMPTION and listed in the README.
Removed after review: a $200 low balance trigger for hardship and a 10 minute wait threshold for callbacks. Neither was in the brief.
Only assumption kept: 3 passcode attempts. No federal rule sets a number; it is each credit union's security policy.

**4. Approvers are only people the brief names**
Grace Holloway (operations), Owen Adeyemi (compliance), Tasha Greene and Card Services (claims). No invented departments.

**5. Not duplicated: ClaimDesk settings and queue hours**
Auto provisional credit, written confirmation and holidays are Card Services' settings in ClaimDesk. Queue hours and waits come from the contact center. The agent reads both live.
Why: one source of truth. A copy in our file could disagree with the real system.
This also covers Tasha's "other credit unions credit anything under $25 or $50": the next credit union just turns on ClaimDesk's rule.

**6. Behavior switches for rule 9**
Every agent behavior has an on/off switch in `behaviors`, owned by Owen: filing, locking, reissuing, withdrawing, texts, emails, transfers, callbacks, claim status checks, handling non-disputes, hardship offers. A config reload applies it, well inside one hour.

**7. A routing list of what only a person can do** (`people_only`)
Early provisional credit, bridge loan up to $500, removing a phone wallet device, blocking a merchant. Each has when it applies, what to say, and the queue.
Why a list of what people can do, not only a blacklist of what the agent can't: the switches already say what the agent can't do, but they don't tell it what to offer. Jordan only hears about the bridge loan because the agent knows a person can start one.

## Member experience

**8. Hardship is what the member says, not a balance number**
Trigger: the member says they can't wait for the normal dates (Jordan: rent due). The agent names what a person can actually do: ask Card Services for early credit, or a bridge loan up to $500.

**9. Always give the wait and let the member choose transfer or callback**
Why: a member gave up after 15 minutes on hold. Closed queue: callback only.

**10. Callbacks always go to the number on file. We never ask for a "best number"**
Why: the number on file already received the passcode, so it's verified. Asking for a new number lets a fraudster steer the callback to their own phone (Gus's account takeover case).

**11. Spanish speaker when the Spanish queue is closed** (`handoff.spanish_queue_closed.offer_english_rep`)
The agent first finishes everything it can (files the claim, locks the card). Only the person part waits.
On (Copperline): offer an English rep now, or a Spanish callback when the Spanish queue opens. Member chooses.
Off: book the Spanish callback directly.
Why a flag: rule 8 says anything in English works in Spanish. Offering a choice doesn't break it; forcing English would. Some compliance officers won't want English reps handling Spanish speakers at all, so it's their call.
Approved by Owen and Grace, since it touches rule 8.
Cost when off: someone urgent, like a Spanish speaking Jordan on Saturday afternoon, waits until Monday 8 AM for a person.

**12. Merchant disputes: ask whether they contacted the merchant, never require it**
Copperline's checklist only asks. Network rules would allow "require", so it's a setting. It never applies to unauthorized claims (rule 2).

**13. Turn length: "about 40 words", enforced in code with a little slack**
Every reply is checked in code. Over 40 words, it goes back to the model to rewrite, aiming for 32. After two rewrites, a reply up to 50 words is sent as is; only past 50 is it cut, at whole sentences from the start.
Why: the brief says "about 40 words or fewer". In testing, cutting every overshoot lost the point: a hardship offer was trimmed to "September 8 is the latest, and I can't move money myself. Want one?" and the member asked "want one what?". A turn a few words long is better than a turn that makes no sense.

**14. The handoff note is JSON, and code writes the facts**
The agent fills only what needs judgment: reason (from the setup's list), why, do, told_member, open. Code adds the member (verified Y/N, language, texts OK Y/N), card status and replacement, every claim filed in the conversation with its charges and dates, the notice time, and whether a summary was sent, all read from the systems.
Why: the person picking up acts on it in seconds, so the facts must be right every time. A model can misremember an amount or a date; the systems can't. Fixed fields also make notes easy to scan, search and report on.

**15. Every setup value does something, and a test proves it** (`tests/test_setup.py`)
An audit found 24 setup values nothing read: changing them did nothing. Values that really vary by credit union are now wired in (claim types, lock and reissue rules, summary channels, how far back to ask about charges). Values that were really fixed rules were removed from the setup and listed in its `_about` as not configurable: notice timing, no conditions on unauthorized claims, neutral household questions, checklist before filing, member's own words, callbacks to the number on file, logging.
Switching a behavior off now removes it everywhere: its prompt piece, its tools (hidden from the model and refused in code), and mentions in other pieces. The bridge loan leaked through the handoff piece before; a service can now be tied to a behavior.
The test (67 checks, no API calls) runs in seconds: every value is read, every switch removes its behavior everywhere, and changing a value changes the prompt. Run it on a new credit union's setup before go live.

## Things we chose not to do

**16. No relational database**
The kit's mock systems are the source of truth and the interviewers run our agent against theirs. Per credit union differences live in the setup file.

**17. No "new account, big online purchase" flag for analysts**
It would hint to the analyst that the member might be lying, which brushes against rule 3. ClaimDesk already applies the new account timelines (20 business days, 90 days) on its own.

## Fixes found in testing

1. The model guessed the notice time. Code now stamps it from the member's message (`mark_notice`).
2. Turns ran long and stacked questions even when the prompt said not to. Code now checks every reply and sends it back.
3. A length trim turned two offers into "Want one?". Trims keep whole sentences and never leave an orphaned question; rewrites aim for 30 words.
4. "That would be Riverbend Pizza..." was a hidden question, recorded as confirmed before the member said yes. Confirming a match is now its own turn.
5. A passcode typed before one was sent was accepted. Code only counts a passcode said after it was sent.
6. With hardship switched off, the bridge loan leaked through the handoff instructions. Services are tied to their switch; a test checks every switch.
7. A Spanish caller was offered an English rep after that queue had closed. The agent checks the queue first.
8. The agent reissued Gus's card and skipped the security review only a person can do. It now offers what only a person can do before wrapping up.
9. 24 setup values were never read. They're wired in or removed, and a test checks every value is used.
10. The setup generator pushed the model to invent wording the brief didn't give. Empty values are now reported, not "fixed".
11. The agent told a member "Copperline never asks for codes", which no source said. The prompt now forbids stating anything not in its instructions, tools or the member's words.
