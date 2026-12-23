# Multi-model orchestration and response verification

The shared river workflow now supports five advisory LLM roles: weather, river,
traffic, reviewer, and coordinator. This covers CLI runs and real, simulated, and
simulated-live dashboard workflows. Agent Monitoring displays each role's model,
status, supported statements, citations, rejected claims, and response-grounding
score. The evidence trust score remains a separate measure.

## Configure your OpenAI-compatible endpoint

Inference is disabled by default. No model or paid provider is silently selected.
Set these variables in the shell that launches the backend, replacing the examples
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
to `response_format: "json_schema"` and `token_parameter: "max_tokens"`. If your
provider supports JSON mode but not strict schemas, use `"json_object"`; if it
requires the newer token field, use `"max_completion_tokens"`. The same local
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
2. Run weather, river, and traffic analysts concurrently against their domain facts.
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

Each review uses at most five requests, with no automatic retries. Defaults are
1,800 output tokens per role, a 12-second provider read timeout, 128 KiB maximum
response size, a 60-second minimum review interval, and a 300-second exact-snapshot
cache. A changed snapshot never receives a cached report for old evidence.
Concurrent review attempts return `BUSY`. These limits and cache are per backend
process, not shared across replicas. Multiple replicas require a shared budget
and coordination layer before production scaling.

Reviews execute synchronously in the calling workflow. Network connect/read
timeouts and elapsed-time checks limit normal stalls but are not an absolute
wall-clock cancellation guarantee against a slowly streaming provider. Review
latency can add three sequential provider stages to a dashboard refresh. Production
deployments needing strict refresh deadlines should move inference to a background
worker with durable jobs and a hard request deadline.

Only bounded numeric/enumerated facts, identifiers, and sanitized reports are sent
to the configured provider. Raw source text, filesystem paths, and credentials
are excluded from prompts. Error bodies and rejected model prose are not logged.
Provider failures are reported with fixed error codes; existing deterministic
outputs remain available.

Offline verification:

```powershell
python -m pytest tests/test_llm_agents.py -q -p no:cacheprovider
cd frontend
npm.cmd test
npm.cmd run build
```

The tests use controlled fake model responses and transport mocks. Passing them
does not establish live endpoint availability, model quality, or production readiness.
