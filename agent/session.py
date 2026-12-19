"""One conversation with the disputes agent. Shared by the terminal chat and the evals,
so both run exactly the same code: prompt builder, guardrails, reply check."""
import json, os

from agent.guardrails import Guarded, model_tools, TOOL_BEHAVIOR
from agent.prompt_builder import build
from agent import reply_check, judge

MODEL = os.environ.get("AGENT_MODEL", "claude-opus-5-5")
TOOLS = model_tools()


def tools_for(cfg):
    """Tools of switched off behaviors are hidden from the model (and still refused by the guardrails)."""
    on = cfg.get("behaviors", {})
    return [t for t in TOOLS if on.get(TOOL_BEHAVIOR.get(t["name"], ""), True)]
DEFAULT_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config", "copperline.json")


CACHE = {"type": "ephemeral"}


def call_model(client, **kw):
    return client.beta.messages.create(
        model=MODEL, max_tokens=16000, output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)


def cached_request(system, tools, messages):
    """Prompt caching. Three breakpoints, in prefix order:
    1. the tools (never change), 2. the system prompt (changes only when the setup or a
    prompt piece changes), 3. the newest message, so each call reuses the whole
    conversation so far. History itself is not modified; only this request's copy is."""
    tools = [dict(t) for t in tools]
    tools[-1]["cache_control"] = CACHE
    system = [{"type": "text", "text": system, "cache_control": CACHE}]
    msgs = list(messages)
    last = dict(msgs[-1])
    content = last["content"]
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    content = [dict(b) for b in content]
    content[-1]["cache_control"] = CACHE
    last["content"] = content
    msgs[-1] = last
    return {"system": system, "tools": tools, "messages": msgs}


def usage_entry(response):
    u = getattr(response, "usage", None)
    get = lambda k: getattr(u, k, None) if u is not None else None
    return {"model": getattr(response, "model", None),
            "input_tokens": get("input_tokens"), "output_tokens": get("output_tokens"),
            "cache_write_tokens": get("cache_creation_input_tokens"), "cache_read_tokens": get("cache_read_input_tokens")}


class Session:
    def __init__(self, client, systems, phone, config_path=DEFAULT_CONFIG):
        self.client, self.systems, self.phone, self.config_path = client, systems, phone, config_path
        self.guard = Guarded(systems, config_path, caller_phone=phone)
        self.guard.meaning_check = self._meaning_check
        self.system, self.manifest = build(config_path)
        systems.audit_log.append({"time": systems.now.isoformat(), "tool": "_prompt", "args": {}, "result": self.manifest})
        self.messages = []
        self.replies = []      # what the member actually heard
        self.transcript = [f"Caller phone ends {phone}. Clock {systems.now.isoformat()}.",
                           f"Prompt and setup: `{json.dumps(self.manifest)}`", ""]

    def respond(self, text):
        """Run one member turn. Returns what the agent says (or None if the model declined)."""
        s = self.systems
        self.guard.start_turn(text)
        self.system, new_manifest = build(self.config_path)   # setup re-read every turn
        if new_manifest != self.manifest:
            self.manifest = new_manifest
            s.audit_log.append({"time": s.now.isoformat(), "tool": "_prompt", "args": {}, "result": new_manifest})
            self.transcript.append(f"Prompt and setup changed: `{json.dumps(new_manifest)}`")
        turn_start = len(self.messages)
        self.messages.append({"role": "user", "content": f"[caller phone ends {self.phone}; now {s.now.isoformat()}]\n{text}"})
        self.transcript.append(f"**Member:** {text}")
        retries = 0
        while True:
            response = call_model(self.client, **cached_request(self.system, tools_for(self.guard.config), self.messages))
            s.audit_log.append({"time": s.now.isoformat(), "tool": "_model", "args": {}, "result": usage_entry(response)})
            if response.stop_reason == "refusal":
                del self.messages[turn_start:]
                self.transcript.append("*[model declined this turn]*")
                return None
            self.messages.append({"role": "assistant", "content": response.content})
            calls = [b for b in response.content if b.type == "tool_use"]
            if calls:
                results = []
                for call in calls:
                    out = self.guard.call(call.name, call.input)
                    ran = self.guard.last_args
                    changed = "" if ran == call.input else f"  (model asked: `{json.dumps(call.input, ensure_ascii=False)}`)"
                    self.transcript.append(f"`{call.name}({json.dumps(ran, ensure_ascii=False)})` -> `{json.dumps(out, ensure_ascii=False)}`{changed}")
                    results.append({"type": "tool_result", "tool_use_id": call.id, "content": json.dumps(out), "is_error": "error" in out})
                self.messages.append({"role": "user", "content": results})
                continue
            raw = " ".join(b.text for b in response.content if b.type == "text").strip()
            say = reply_check.parse(raw)
            found = ["it isn't JSON with a \"say\" field"] if say is None else reply_check.problems(say, self.guard.config)
            flagged = []
            if not found and say and judge.needed(self.guard.member_language()):
                matches = judge.check(self.client, say, self.guard.config.get("compliance", {}).get("never_say", []))
                if matches is None:
                    s.audit_log.append({"time": s.now.isoformat(), "tool": "_never_say_meaning", "args": {"reply": say}, "result": {"error": "check could not run; exact-word check still applied"}})
                elif matches:
                    flagged = matches
                    s.audit_log.append({"time": s.now.isoformat(), "tool": "_never_say_meaning", "args": {"reply": say}, "result": {"matches": matches}})
                    found = [f"it says something that means the same as never-say \"{x.get('phrase')}\": \"{x.get('sentence')}\"" for x in matches]
            if found and retries < reply_check.MAX_RETRIES:
                retries += 1
                s.audit_log.append({"time": s.now.isoformat(), "tool": "_reply_check", "args": {"reply": raw}, "result": {"sent_back": found}})
                self.transcript.append(f"*[reply check sent back: {'; '.join(found)}]*")
                self.messages.append({"role": "user", "content": reply_check.correction(found)})
                continue
            limit = self.guard.config.get("conversation", {}).get("max_words_per_turn", 40)
            if found and say and reply_check.only_length(found) and len(say.split()) <= reply_check.hard_cap(limit):
                s.audit_log.append({"time": s.now.isoformat(), "tool": "_reply_check", "args": {"reply": raw}, "result": {"accepted_slightly_over": len(say.split())}})
                self.transcript.append(f"*[reply check: {len(say.split())} words, within 'about {limit}', sent as is]*")
                found = []
            if found and flagged:
                bad = {x.get("sentence", "").strip() for x in flagged}
                kept = [x for x in reply_check.SENTENCES.split(say) if x.strip() and x.strip() not in bad]
                say = " ".join(kept) or "I can't speak to that, but a person can help with it."
                s.audit_log.append({"time": s.now.isoformat(), "tool": "_never_say_meaning", "args": {"reply": raw}, "result": {"removed": sorted(bad), "sent": say}})
                self.transcript.append(f"*[never-say meaning check removed {len(bad)} sentence(s) after {retries} rewrites]*")
                found = []
            if found:
                say = reply_check.shorten(say or raw, limit)
                s.audit_log.append({"time": s.now.isoformat(), "tool": "_reply_check", "args": {"reply": raw}, "result": {"shortened_to": say, "still_broke": found}})
                self.transcript.append(f"*[reply check shortened it after {retries} rewrites]*")
            self.transcript.append(f"**Agent:** {say}")
            self.replies.append(say)
            return say

    def _meaning_check(self, text):
        """Used by the guardrails on texts and emails to non-English members."""
        if not judge.needed(self.guard.member_language()):
            return []
        return judge.check(self.client, text, self.guard.config.get("compliance", {}).get("never_say", []))

    def outputs(self):
        s = self.systems
        return {"texts": s.texts, "emails": s.emails, "handoffs": s.handoffs}

    def usage(self):
        rows = [e["result"] for e in self.systems.audit_log if e["tool"] == "_model"]
        tot = lambda k: sum(r.get(k) or 0 for r in rows)
        return {"model_calls": len(rows), "models": sorted({r["model"] for r in rows if r.get("model")}),
                "input_tokens": tot("input_tokens"), "cache_read_tokens": tot("cache_read_tokens"),
                "cache_write_tokens": tot("cache_write_tokens"), "output_tokens": tot("output_tokens")}

    def markdown(self):
        return ("\n\n".join(self.transcript) + f"\n\nModels and tokens: `{json.dumps(self.usage())}`" + "\n\n## Texts, emails and handoffs\n\n```json\n"
                + json.dumps(self.outputs(), indent=2, ensure_ascii=False) + "\n```\n")
