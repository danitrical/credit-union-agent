"""Meaning-based never-say check by a small, fast model.

Code already blocks the never-say phrases word for word, in English, on every reply,
text and email. The never-say list is written in English, so for members whose language
isn't English this also checks meaning ("no eres responsable" for "you are not liable")
on spoken replies, texts and emails. English conversations rely on the exact-word check.
Runs on JUDGE_MODEL (default Claude Haiku 5.5). SEMANTIC_CHECK=off disables it.
"""
import json, os, re

JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "claude-haiku-5-5")
ENABLED = os.environ.get("SEMANTIC_CHECK", "on").lower() != "off"

SYSTEM = """You check one reply from a credit union's virtual assistant before the member hears it.
Flag any sentence that means the same as one of these phrases, in any language or wording:
{never_say}
Only flag a real match in meaning. When unsure, don't flag it.
Return only JSON: {{"never_say": [{{"phrase": "<listed phrase>", "sentence": "<exact sentence from the reply>"}}]}}"""


def needed(language):
    return ENABLED and language not in (None, "en")


def check(client, reply, never_say):
    """Returns a list of {"phrase", "sentence"} matches, or None if the check couldn't run."""
    if not never_say:
        return []
    try:
        r = client.messages.create(
            model=JUDGE_MODEL, max_tokens=400,
            system=[{"type": "text", "text": SYSTEM.format(never_say="; ".join(f'"{p}"' for p in never_say)),
                     "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": reply}])
        text = " ".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        m = re.search(r"\{.*\}", text, re.S)
        out = json.loads(m.group(0)) if m else None
        return out.get("never_say") or [] if isinstance(out, dict) else None
    except Exception:
        return None
