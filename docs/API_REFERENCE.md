# API reference (v1)

Base URL `http://127.0.0.1:8000/api/v1` · interactive OpenAPI at `/api/v1/docs`, schema at `/api/v1/openapi.json`.
Every integration behind the API is **SIMULATED**; all data is synthetic.

## Conventions
* **Auth:** `Authorization: Bearer <token>` from `POST /auth/login`. Only `GET /health` and `POST /auth/login` are open.
* **Correlation IDs:** send `X-Correlation-ID` (8–64 chars of `A-Za-z0-9._-`) or one is generated; it is echoed on every response
  and inside every error body.
* **Errors** – one shape everywhere:
  ```json
  {"error": {"code": "STALE_RECOMMENDATION", "message": "...", "correlation_id": "…", "details": [{"field": "tenor_months", "issue": "..."}]}}
  ```
  Codes: `UNAUTHENTICATED 401` · `FORBIDDEN 403` · `NOT_FOUND 404` · `VALIDATION_ERROR 422` · `RATE_LIMITED 429` (+`Retry-After`) ·
  `STALE_RECOMMENDATION / INVALID_STATE_TRANSITION / DECISION_REJECTED / INVALID_WORKFLOW_STATE / DUPLICATE / CONCURRENT_MODIFICATION 409` ·
  `FILE_TOO_LARGE 413` · `UNSUPPORTED_FILE_TYPE 415` · `IDEMPOTENCY_KEY_REUSED 422` · `INTERNAL_ERROR 500` (never leaks internals).
* **Pagination:** `page` (≥1), `page_size` (1–100) → `{items, total, page, page_size}`.
* **Idempotency:** `POST /applications` accepts `Idempotency-Key` (8–64 chars). Same key + same body replays the stored response with
  `Idempotent-Replay: true`; same key + different body → `422`. Independently, identical loan requests are de-duplicated by the
  domain (`duplicate: true` returns the original application).
* **Money** is a decimal string (`"100000.00"`); never a float.

## Endpoints
| Group | Method & path | Capability | Notes |
|---|---|---|---|
| auth | `POST /auth/login` · `POST /auth/logout` · `GET /auth/me` | – / session | `me` returns role and capability list |
| users | `GET/POST /users` | `user:manage` | admin only |
| reference | `GET /products` · `POST /calculator` · `GET /applicants` | session | calculator uses the deterministic Decimal engine |
| applications | `POST /applications` | `app:create` | form (`applicant` or `applicant_id`) or demo `scenario` |
| | `GET /applications` | `view:*` | filters `status`(multi) `product_id` `q` `date_from` `date_to`; scoped to owner for Loan Operations |
| | `GET /applications/{id}` · `/timeline` | `view:*` | ownership enforced (`404` otherwise) |
| documents | `GET/POST /applications/{id}/documents` | view / `doc:upload` | multipart `file`; type, size (1 MiB), name and content checked |
| | `POST /applications/{id}/documents/synthetic` | `doc:upload` | generates the SYNTHETIC document pair |
| workflow | `GET /applications/{id}/workflow` | view | pipeline stages, checkpoint, executions, integration calls, `can_resume` |
| | `POST /applications/{id}/workflow/run` | `app:run` | idempotent start/resume; `409 INVALID_WORKFLOW_STATE` for decided cases |
| assessment | `GET /applications/{id}/assessment` | view | bureau, income, affordability, policy findings, KYC, documents, schedule, **unverified** narrative |
| recommendations | `GET /applications/{id}/recommendations` | view | latest version, `is_current`, live fingerprint |
| decisions | `GET /applications/{id}/decisions` | view | |
| | `POST /applications/{id}/decisions` | `decide:*` per outcome | body: `recommendation_id`, `recommendation_version`, `application_fingerprint`, `outcome` (`approved`/`declined`/`returned_for_info`), `reason`; reviewer = session identity |
| agents | `GET /agents/executions` | view | filters `application_id` `agent` `status`; shows `llm_mode` (deterministic / mock / provider) |
| integrations | `GET /integrations/status` · `GET /integrations/calls` | view | breaker state, success rate, codes, retries, correlation IDs |
| | `POST /integrations/{identity\|screening\|bureau\|income}/scenario` | `sim:configure` | demo mode only; resets breaker, clears per-applicant overrides; audited |
| audit | `GET /audit/events` | `audit:read` | filters `application_id` `event_type` `actor_type` `q` |
| | `GET /audit/verify` | `audit:verify` | hash chain + checkpoint verification, with limits statement |
| | `POST /audit/checkpoint` | `audit:checkpoint` | signed local checkpoint (**simulated anchor**) |
| | `GET /audit/export` | `audit:export` | CSV without `details` |
| dashboard | `GET /dashboard/metrics` | view | KPIs, status distribution, funnel, measured durations, agent and integration health |
| evaluation | `GET /evaluations` · `/evaluations/latest` · `/evaluations/{id}` | `eval:read` | stored runs only; no endpoint runs an evaluation |
| | `GET /evaluations/{id}/export` | `eval:read` | exact report JSON; `X-Report-SHA256` header |
| | `POST /evaluations/{id}/exceptions` | `eval:raise` | failed gates only; justification ≥20 chars; audited |
| | `GET /evaluations/exceptions` · `POST /evaluations/exceptions/{id}/decision` | `eval:read` · `eval:decide` | decider ≠ raiser; never changes the run's FAIL |
| governance | `GET /governance/registry` | `eval:read` | models, prompts (drift status), change requests, known limitations |
| | `POST /governance/model-changes` · `POST /governance/model-changes/{id}/decision` | `model:request` · `model:decide` | decider ≠ requester; needs a held-out run + accepted exceptions |
| demo | `GET /demo/scenarios` | session | the ten scenarios |
| health | `GET /health` | open | mode flags (`simulated`, `llm_mode`, `demo_mode`) |

## Example
```bash
TOKEN=$(curl -s localhost:8000/api/v1/auth/login -H 'content-type: application/json' \
  -d '{"username":"ops.demo","password":"<from data/local/demo_credentials.txt>"}' | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -s localhost:8000/api/v1/applications -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -H 'Idempotency-Key: demo-0001-abcdef' \
  -d '{"product_id":"PL-STD","requested_amount":"100000.00","tenor_months":24,"scenario":"eligible"}'
```
