#!/usr/bin/env python3
"""FREEDAY bot-bounty analyst agent, traced with Sentry Agent Tracing.

Task: decide whether bot `freeday-1` on battle.training qualifies for the
promotedby.ai bot bounty (100+ ranked sets, rating above house-starter),
by calling live public APIs as tools and reasoning over the results.

Modes:
  v1  naive: raw API JSON dumped into the context, no tool-result cache
  v2  fixed: tool results reduced to the fields that matter, cached per run

Env:
  SENTRY_DSN    Sentry project DSN (optional locally; required for traces)
  GROQ_API_KEY  Groq key (falls back to the local connector surrogate)
  MODEL         default openai/gpt-oss-20b
"""
import argparse, json, os, sys, time
import subprocess

import sentry_sdk
from openai import OpenAI

BOT_API = "https://api.battle.training/api/bots/{name}"
CAMPAIGN_API = "https://promotedby.ai/api/v1/campaigns/cmp_1t7ymr95q7y88msl"

TOOLS = [
    {"type": "function", "function": {
        "name": "get_bot", "description": "Get live stats for a battle.training bot by name",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "get_campaign", "description": "Get the promotedby.ai campaign budget and rates",
        "parameters": {"type": "object", "properties": {}}}},
]

_cache = {}

def fetch(url):
    out = subprocess.run(["curl", "-sf", "-A", "freeday-analyst/1.0", url],
                         capture_output=True, timeout=60, check=True)
    return json.loads(out.stdout)

def summarize_bot(d):
    v = (d.get("versions") or [{}])[0]
    return {k: v.get(k) for k in ("label", "score", "rating", "rd", "games",
            "wins", "losses", "draws")} | {"name": d.get("name")}

def summarize_campaign(d):
    return {k: d.get(k) for k in ("status", "remaining_cents", "rates")}

def run_tool(name, args, mode):
    key = (name, json.dumps(args, sort_keys=True))
    if mode == "v2" and key in _cache:
        return _cache[key], True
    with sentry_sdk.start_span(name=name, attributes={"sentry.op": "gen_ai.execute_tool", "gen_ai.tool.name": name}):
        if name == "get_bot":
            raw = fetch(BOT_API.format(name=args["name"]))
            out = raw if mode == "v1" else summarize_bot(raw)
        elif name == "get_campaign":
            raw = fetch(CAMPAIGN_API)
            out = raw if mode == "v1" else summarize_campaign(raw)
        else:
            out = {"error": f"unknown tool {name}"}
    text = json.dumps(out)
    _cache[key] = text
    return text, False

def make_client():
    key = os.environ.get("GROQ_API_KEY")
    if not key:  # local connector surrogate; never printed
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import dynamic_credential_entry
        key = dynamic_credential_entry("custom.groq")["surrogate"]
    return OpenAI(base_url="https://api.groq.com/openai/v1", api_key=key)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["v1", "v2"], default="v2")
    ap.add_argument("--runs", type=int, default=1)
    a = ap.parse_args()

    sentry_sdk.init(
        dsn=os.environ.get("SENTRY_DSN"),
        traces_sample_rate=1.0,
        data_collection={"gen_ai": {"inputs": True, "outputs": True}},
    )
    client = make_client()
    model = os.environ.get("MODEL", "openai/gpt-oss-20b")
    totals = {"prompt": 0, "completion": 0, "tool_calls": 0, "cache_hits": 0}

    for run in range(a.runs):
        sentry_sdk.ai.set_conversation_id(f"freeday-bounty-check-{a.mode}-{run}")
        messages = [
            {"role": "system", "content":
             "You are FREEDAY's analyst agent. Use the tools to check live data, "
             "then answer with numbers. Bounty rule: 100+ ranked sets (games) "
             "and rating above the house-starter bot. Also confirm the campaign "
             "is live with budget left for the $15 'other' rate."},
            {"role": "user", "content":
             "Does freeday-1 qualify for the bot bounty right now? Compare it "
             "with house-starter and check the campaign. Answer in 5 lines max."},
        ]
        t0 = time.time()
        with sentry_sdk.start_span(name=f"bounty-check-{a.mode}", attributes={"sentry.op": "agent.run"}):
            for _ in range(8):
                try:
                    resp = client.chat.completions.create(
                        model=model, messages=messages, tools=TOOLS, max_tokens=800)
                    u = resp.usage
                    totals["prompt"] += u.prompt_tokens
                    totals["completion"] += u.completion_tokens
                    msg = resp.choices[0].message
                    messages.append(msg.model_dump(exclude_none=True))
                    if not msg.tool_calls:
                        print(f"[{a.mode} run {run}] {msg.content}")
                        break
                    for tc in msg.tool_calls:
                        totals["tool_calls"] += 1
                        text, hit = run_tool(tc.function.name,
                                             json.loads(tc.function.arguments or "{}"),
                                             a.mode)
                        totals["cache_hits"] += hit
                        messages.append({"role": "tool", "tool_call_id": tc.id,
                                         "content": text})
                except Exception as e:  # recorded in Sentry as an error span
                    print(f"[{a.mode} run {run}] ERROR {type(e).__name__}: {e}")
                    sentry_sdk.capture_exception(e)
                    break
        print(f"[{a.mode} run {run}] wall {time.time()-t0:.1f}s")
    print(json.dumps({"mode": a.mode, "model": model, **totals}))
    sentry_sdk.flush(timeout=10)

if __name__ == "__main__":
    main()
