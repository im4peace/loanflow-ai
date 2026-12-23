# Dependency Governance

Reviewed 2026-12-22 against the lock files in this repository. Results are from commands that were run, not estimates.

## 1. Direct runtime dependencies (3)
| Package | Why it is needed | Range |
|---|---|---|
| `pydantic` | typed, validated domain/agent/integration contracts | `>=2.6,<3` |
| `langgraph` | the multi-agent workflow graph (the project's stated orchestration technology) | `>=1.0,<2` |
| `tzdata` | IANA database so `Asia/Dubai` works on Windows | `>=2024.1` |

Phase 3 added **no** runtime dependency: PDF handling is in-repo (`documents/pdf.py`), HMAC/hash use the standard library, and the
CLI uses `argparse`. A test (`test_runtime_dependency_set_stays_small_and_declared`) fails if the set changes without a deliberate edit.
Dev: `pytest`, `pytest-cov`, `ruff`. CI-only tooling (not a project dependency): `pip-audit` (`requirements-ci.txt`).

## 2. Reproducibility
`requirements.lock` (runtime, 40 pins) and `requirements-dev.lock` (48 pins) are **universal** (all platforms/Python >= 3.11) and carry
sha256 hashes. Regenerate:
```
uv pip compile pyproject.toml --universal --python-version 3.11 --generate-hashes -o requirements.lock
uv pip compile pyproject.toml --extra dev --universal --python-version 3.11 --generate-hashes -o requirements-dev.lock
```
Install: `pip install --require-hashes -r requirements-dev.lock && pip install --no-deps -e .`
The suite was run from the hash-verified lock on CPython 3.11.18, 3.12.16, 3.13.2 and 3.14.7 (see `PHASE_03_REPORT.md`).

## 3. Transitive supply chain (`requirements.lock`, 37 transitive packages)
Almost all of it arrives through `langgraph` -> `langchain-core` / `langgraph-sdk` -> `langsmith`, `httpx`, `requests`, `websockets`,
`pyyaml`, `tenacity`, `zstandard`, `xxhash`, `ormsgpack`, ... `langsmith` can ship traces to a third party if enabled. Mitigations: tracing
variables are forced to `false` on import of `loanflow.orchestration` and in CI, and tests verify it; adapters/documents cannot import
network libraries. The packages are still *installed*. If this exposure matters, replace `langgraph` with an in-repo graph runner
(backlog candidate). Some resolved names are unfamiliar (`meteorjson`, `httpx2`, `httpx2-jsfetch`, `langchain-protocol`); they are
pulled in by `langsmith`/`langgraph-sdk`/`langchain-core` and were not individually source-reviewed.

## 4. Vulnerability scan
`pip-audit -r requirements-dev.lock --no-deps --disable-pip` (pip-audit 2.10.1): **No known vulnerabilities found** on 2026-12-22; a later run on 2026-12-23 reports one advisory (Pillow 13.0.0, no fixed release), documented below under "Accepted advisory".
This reflects advisories known to the audit service on that date only. The same command runs in CI on every push and weekly; Dependabot
is configured. Neither has run remotely yet.

## 5. Licences (47 of 48 locked packages classified from installed metadata)
Permissive throughout: MIT (22), BSD-2/3-Clause (13), Apache-2.0 / dual Apache-MIT / dual Apache-BSD (9), PSF-2.0 (1), and two with
**MPL-2.0** (`certifi`; `meteorjson`, `MPL-2.0 AND (Apache-2.0 OR MIT)`). MPL-2.0 is file-level copyleft: using the unmodified packages as
dependencies imposes no obligation on this repository's own code. No GPL/AGPL/LGPL package is present. Some packages declare their licence
with several classifier spellings, so the counts are approximate groupings. **This is an engineering review, not legal advice.**
**The repository itself has no LICENSE file; choosing one is an open owner decision**, and `pyproject.toml` carries no `license` field for that reason.

## 6. Packaging tools
Build backend raised to `setuptools>=77`; CI upgrades `pip`, `setuptools` and `wheel` before installing. The local venv's pip was 26.2.1
(26.3.1 available) at review time.

## 7. Telemetry
No telemetry is intentionally enabled. LangSmith/LangChain tracing is off by default (forced on import, set again in CI). The only optional
network client is the LLM adapter, which needs `LOANFLOW_LLM_PROVIDER=external` **and** `LOANFLOW_LLM_ALLOW_EXTERNAL=true` **and** a key.

## Phase 4 additions (optional extras)
`pip install -e ".[api,ui]"` – the deterministic core and workflow still install with the **three** runtime dependencies.

| Package | Extra | Why | Licence (declared) |
|---|---|---|---|
| fastapi, starlette, uvicorn | api | REST service, OpenAPI, ASGI server | MIT / BSD-3 |
| argon2-cffi | api | Argon2id password hashing (no custom crypto) | MIT |
| python-multipart | api | multipart document upload | Apache-2.0 |
| streamlit (+ pandas, numpy, pyarrow, altair, pillow, …) | ui | dashboard | Apache-2.0 / BSD / MIT-family |
| requests | ui | the UI's HTTP client | Apache-2.0 |
| httpx | dev | in-process `TestClient` | BSD-3 |

Locks: `requirements.lock` (core), `requirements-app.lock` (core + api + ui, no test tools), `requirements-dev.lock` (everything).
Regenerate with `uv pip compile pyproject.toml [--extra …] --universal --python-version 3.11 --generate-hashes -o <lock>`.

### Accepted advisory: GHSA-rr9w-vmjp-9cg9 (Pillow, rechecked 2026-12-22)
* **Finding:** `pip-audit` reports Pillow 13.0.0. `ImageMath` integer divide/modulo does not guard `INT32_MIN / -1`, so a program that runs
  an `ImageMath` divide or modulo on a mode-`I` image obtained from a crafted TIFF can be crashed (denial of service). OSV lists
  `last_affected: 13.0.0`; **no fixed release exists** (13.0.0 is the newest on PyPI; the advisory was published the same day as the recheck).
* **Compatibility:** Streamlit requires `pillow>=9.2.0,<14`, so any patched 13.x/14-pre release in that range would install without changes.
* **Exposure:** Pillow is a transitive dependency of Streamlit (UI extra only; it is absent from `requirements.lock`). LoanFlow imports no
  `PIL` module, calls no `ImageMath`, accepts only PDF uploads (type-checked, 1 MiB) and never decodes user-supplied images; Streamlit
  itself uses Pillow only for its own static assets. The API process does not load Pillow at all. Impact if exploited: crash of the local
  UI process; no data disclosure or code execution is claimed by the advisory.
* **Handling:** CI ignores exactly this id (`--ignore-vuln GHSA-rr9w-vmjp-9cg9`). **The scan is therefore NOT clean**; it reports one
  accepted, documented finding.
* **Remediation plan:** (1) Dependabot is configured (`.github/dependabot.yml`) and will propose the patched Pillow; (2) when a fixed version exists, regenerate the
  locks, remove the `--ignore-vuln` flag and this section; (3) review every Streamlit/Pillow bump for new advisories; (4) if a fix is still
  absent after 30 days, re-evaluate pinning `pillow<13` or removing the UI extra from any shared deployment.
Full per-package licence review: `docs/LICENSES.md`.
