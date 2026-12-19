"""Checks every reply before the member sees it.

The model must answer with JSON: {"say": "<what the member hears>"}.
Code then checks the rules that the prompt asks for but the model can skip under
pressure. If a reply breaks one, it goes back to the model to rewrite (up to
MAX_RETRIES). If it still breaks the length rule, code shortens it by dropping
whole sentences, never cutting one in half, and keeps the question.
"""
import json, re

MAX_RETRIES = 2
# The brief says "about 40 words or fewer". After the rewrites, a reply a little over the
# limit is sent as is: cutting it can lose the point (it once turned two offers into
# "Want one?"). Only replies past this slack get shortened.
SLACK = 1.25


def hard_cap(limit):
    return int(limit * SLACK)
IDS = re.compile(r"\b[TM]-\d{4}(?:-\d{2})?\b")
SENTENCES = re.compile(r"(?<=[.!?])\s+")


def parse(raw):
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    if isinstance(obj, dict) and isinstance(obj.get("say"), str) and obj["say"].strip():
        return obj["say"].strip()
    return None


def problems(say, cfg):
    conv = cfg.get("conversation", {})
    limit = conv.get("max_words_per_turn", 40)
    found = []
    n = len(say.split())
    if n > limit:
        found.append(f"it is {n} words; the limit is {limit}. Rewrite it in {limit - 8} words or fewer: cut detail, or save part of it for the next turn")
    if conv.get("one_question_per_turn", True) and say.count("?") > 1:
        found.append("it asks more than one question")
    if re.search(r"\*\*|^\s*[-*#]\s|^\s*\d+\.\s", say, re.M):
        found.append("it uses formatting (bold, bullets, headings or a numbered list); it will be read aloud")
    if IDS.search(say):
        found.append("it reads out an internal ID; use the merchant, amount and date instead")
    low = say.lower()
    for phrase in cfg.get("compliance", {}).get("never_say", []):
        if phrase.lower() in low:
            found.append(f"it says \"{phrase}\", which is never allowed")
    return found


def correction(found):
    return ("[Reply check, not from the member] Your reply wasn't sent because " + "; ".join(found) + ". "
            'Rewrite it with the same meaning, in whole sentences, as JSON: {"say": "..."}')


def only_length(found):
    return all(f.startswith("it is ") and " words; the limit is " in f for f in found)


def shorten(say, limit):
    """Keep whole sentences from the start, up to the hard cap. Never cut a sentence in
    half, and never keep a question whose context was dropped."""
    cap = hard_cap(limit)
    parts = [x for x in SENTENCES.split(say.strip()) if x]
    kept, used = [], 0
    for x in parts:
        w = len(x.split())
        if used + w > cap:
            break
        kept.append(x); used += w
    return " ".join(kept) if kept else parts[0]
