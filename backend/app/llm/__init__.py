"""
LLM integration (Phase 4).

`LLMService` (base.py) is the interface the rest of the app depends on,
so Qwen 3 can later be replaced with another model/provider without
touching `app.services.root_cause_service` or the API route. Two
implementations are provided: `OpenAICompatibleProvider` (a real OpenAI-compatible
HTTP client, for a locally running server such as vLLM) and
`MockLLMService` (a deterministic, rule-based fallback used by default
and in all automated tests, so nothing here requires a running LLM
server to work).
"""
