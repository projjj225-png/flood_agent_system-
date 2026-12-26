# Multi-model orchestration and response verification

For local Groq reviews, set `FLOOD_LLM_API_KEY` privately in the project root
`.env` and run `.\start_project.ps1`. Restart after editing the file. An existing
nonempty process variable takes precedence. Only this credential is loaded from
the file. The launcher adds `--llm` automatically when it finds the key.
Direct API and workflow launches still accept `--llm`. Keep the key outside
the frontend and never use a VITE_ prefix. Check Agent Monitoring after a new
observation for the review status. A paused session needs Resume.
If the launcher cannot see a key but this project's manually started Groq API
is still running, it can reuse that API. A key set only in a different shell
will disappear when that shell closes. Store it in the root .env for future
launches. The launcher never copies a credential from another process.

The shared river workflow now supports five advisory LLM roles: weather, river,
traffic, reviewer, and coordinator. This covers CLI runs and real, simulated, and
simulated-live dashboard workflows. Agent Monitoring displays each role's model,
status, supported statements, citations, rejected claims, and response-grounding
score. The evidence trust score remains a separate measure.

## Configure your OpenAI-compatible endpoint

The checked-in configuration selects Groq at `https://api.groq.com/openai/v1`:
weather, river, and traffic use `openai/gpt-oss-20b`; reviewer and coordinator use
`openai/gpt-oss-120b`. It uses strict JSON Schema responses and
`max_completion_tokens`. The API key is read from `FLOOD_LLM_API_KEY`.
Inference remains opt-in: after setting the key locally, start with
`python -m src.river_api --port 8766 --llm`. No endpoint or model environment
variables are needed for this saved configuration. Environment settings override
the saved defaults; per-role settings take precedence over common model settings.
Groq documents support for strict structured outputs for both selected models:
[Groq structured outputs](https://console.groq.com/docs/structured-outputs).
Live acceptance testing is still required with your account credentials.

The GPT-OSS configuration uses `reasoning_effort: "low"` and requests compact
reports to reduce incomplete responses within the existing 1,800-token cap.
Groq supports this effort setting for both selected models. Remove the setting
or set it to `null` when using a provider/model that does not support it.
`OUTPUT_TOKEN_LIMIT` identifies a `length` finish reason; `CONTENT_FILTERED`
identifies filtering; other abnormal stops remain `INCOMPLETE_RESPONSE`.
Partial generated output is never accepted as a verified report.

Inference is disabled by default. To use a different provider or model selection,
set these variables in the shell that launches the backend, replacing the examples
with your endpoint and its actual model IDs:

```powershell
$env:FLOOD_LLM_BASE_URL = 'https://your-provider.example/v1'
$env:FLOOD_LLM_MODEL = 'your-analyst-model-id'
$env:FLOOD_LLM_REVIEW_MODEL = 'your-review-model-id'
$env:FLOOD_LLM_ENABLED = '1'
python -m src.river_api --port 8766 --llm
```

Supply the API key through the `FLOOD_LLM_API_KEY` environment variable using your
local secret-management process. Do not put it in tracked configuration or send it
in chat. To use an existing key variable, change `api_key_env` in
`config/llm_agents.json` to that variable's name. `.env` files are ignored by Git;
this application does not automatically load them.

At least two distinct configured model IDs are required by default. Per-role
overrides are `FLOOD_LLM_WEATHER_MODEL`, `FLOOD_LLM_RIVER_MODEL`,
`FLOOD_LLM_TRAFFIC_MODEL`, `FLOOD_LLM_REVIEWER_MODEL`, and
`FLOOD_LLM_COORDINATOR_MODEL`. Model IDs identify configured deployments; the
application cannot prove that a provider routes them to different underlying
weights. The reviewer and coordinator use the review model unless overridden.

The endpoint base URL must include any provider path prefix, such as `/v1`, but
not `/chat/completions`; the client appends that suffix. HTTPS is required except
for loopback HTTP servers. Redirects are rejected. For a local server without
authentication, explicitly set `require_api_key` to `false`.

The provider must support Chat Completions JSON responses. Configuration defaults
to `response_format: "json_schema"` and `token_parameter: "max_completion_tokens"`. If your
provider supports JSON mode but not strict schemas, use `"json_object"`; if it
requires the older token field, use `"max_tokens"`. The same local
verification applies in both modes. See the official
[Chat Completions API](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
and [structured-output guide](https://developers.openai.com/api/docs/guides/structured-outputs).
Compatibility must be tested against your particular endpoint and models.

Missing configuration produces `NOT_CONFIGURED`; disabled inference produces
`DISABLED`. Neither produces fabricated model reports. After configuration,
request the dashboard and inspect the `llm` section or Agent Monitoring. A live
provider acceptance check must confirm five role reports, the intended model IDs,
supported citations, and no changes to deterministic decisions.

## Execution and verification

1. Complete deterministic evidence validation, trust scoring, risk, permissions,
   and state evaluation. Freeze a bounded fact snapshot linked to the decision ID.
2. Run weather, river, and traffic analysts sequentially so a provider cooldown stops subsequent requests.
3. Verify each response locally, then send the reviewer the original facts and
   sanitized reports. Rejected raw responses are never passed between agents.
4. Run the coordinator only after the reviewer produces a fully verified report.
5. Audit sanitized role results and return the review alongside existing outputs.

The model selects and prioritizes structured claims and permitted human-review
advisories. The verifier requires exact snapshot IDs, roles, fact values, source
citations, mandatory claims, and advisory codes. It rejects extra fields,
unsupported facts, stale snapshot references, fabricated citations, tool calls,
and action-authorization statements. UI statements come from backend templates,
not unrestricted model prose. Explicit abstentions remain visible.

`VERIFIED` means the selected claims match supplied evidence. It does not establish
that the source is truthful, that an omitted fact is irrelevant, or that a route
is physically safe. Response grounding measures accepted structured claims and
citations; it is not model confidence or the evidence trust score. A reviewer
failure skips the coordinator, while analyst failures remain visible as `PARTIAL`.

LLM output cannot change flood risk, disaster state, permissions, approval, or
dispatch. Existing audit failure handling still applies: an audit write failure
invalidates the review and retains the workflow's fail-closed behavior. Simulated
evidence remains labelled simulated throughout.

## Limits and operation

The continuous dashboard reads published results. Background evaluation triggers
reviews on state, risk, evidence quality, freshness, conflict, trust threshold,
river direction or traffic condition changes. The entry for a prior decision
keeps its original identifiers. The default 300-second cache expires even if
the evidence has not changed. Expiry alone does not trigger another review.
Unchanged analyst packets can reuse verified results with their original
snapshot identifiers. The reviewer and coordinator still see decision-wide facts.

Each review uses at most five requests. The shared local scheduler enforces
the existing 60-second minimum review interval and rolling request budgets
of 8 per minute and 500 per day (requests_per_minute and requests_per_day in
config/llm_agents.json). These are local ceilings, not provider entitlements.
The configured models, 1,800 output token limit and 12-second timeout remain.
A 429 stops further requests. Recovery waits for the longer of Retry-After
and an exponential delay starting at 60 seconds, plus positive jitter.
The next eligible background evaluation retries. Provider token limits can
extend this wait. Scheduling timestamps are stored in the ignored
outputs/hybrid/groq-budget.json file for one backend instance. Independent
hosts would need a shared limiter. CLI workflows run synchronously.

Only bounded numeric/enumerated facts, identifiers, and sanitized reports are sent
to the configured provider. Raw source text, filesystem paths, and credentials
are excluded from prompts. Error bodies and rejected model prose are not logged.
Provider failures are reported with fixed error codes; existing deterministic
outputs remain available.

Provider failures now also expose the HTTP status, an allowlisted provider error
code when available, and a numeric `retry-after` delay. Messages and failed
generations are discarded. After a rate-limited review, the process observes the
provider delay before allowing another review (or the configured minimum interval
when no delay is supplied). There are still no automatic retries. Strict-schema
requests avoid duplicating the schema in the prompt, and upstream reports omit
redundant rendered text to reduce token usage. These measures do not guarantee
availability within your account quota. Restart the backend after code changes;
old cached reports cannot gain diagnostics that were not recorded originally.

Offline verification:

```powershell
python -m pytest tests/test_llm_agents.py -q -p no:cacheprovider
cd frontend
npm.cmd test
npm.cmd run build
```

The tests use controlled fake model responses and transport mocks. Passing them
does not establish live endpoint availability, model quality, or production readiness.
