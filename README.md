# FREEDAY bot-bounty analyst agent

A small real agent that checks whether our battle.training bot `freeday-1`
qualifies for a promotedby.ai bot bounty, traced with Sentry Agent Tracing
for the DEV Community Sentry Agent Tracing Challenge (Dec 2026).

- Model: `openai/gpt-oss-20b` via Groq (OpenAI-compatible API)
- Tools: live `get_bot` (api.battle.training) + `get_campaign` (promotedby.ai)
- Tracing: Sentry Python SDK, OpenAI integration + manual `gen_ai.execute_tool` spans

Run:

```bash
pip install "sentry-sdk[openai]" openai requests
SENTRY_DSN=... GROQ_API_KEY=... python agent.py --mode v2 --runs 3
```

`--mode v1` reproduces the original failure: raw tool JSON (~63 KB) stuffed
into context, rejected by the provider token limit. `--mode v2` summarizes
tool results to the relevant fields and caches them.
