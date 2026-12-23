# Portfolio release checklist

State at 2026-12-23. Visibility: **private** until the owner confirms. Remote has no tags, releases, Actions artifacts, secrets, variables, deployments, webhooks, deploy keys, issues or forks; 3 open Dependabot PRs. Nothing is deployed.

## Verified locally
- [x] Core suite 974 passed, branch coverage 97.72% (gate 95%); browser e2e 6 passed; ruff check and format clean.
- [x] Secret scan clean; full-history pattern scan of `main` (66 commits, 502 blobs): only synthetic fixtures and false positives (French "du", lockfile hashes, a test string for a private-key pattern, obviously fake `784-0000-...` ids).
- [x] No e-mail address, employer name, local path or credential in tracked files or commit messages; the author name appears only in `LICENSE` and `pyproject.toml`; commits use the GitHub noreply address.
- [x] Screenshots are captured from the running synthetic demo; no embedded metadata.
- [x] Original Ollama baseline (`95ee157d`) and datasets 1.0.0/2.0.0 are byte-preserved and covered by tests; all committed evaluation reports reproduce their digests.
- [x] Licence: MIT for the project; dependency licences reviewed in `docs/LICENSES.md`.

## Residual risks to accept (or fix) before going public
- [ ] **Pillow 13.0.0 advisory** (transitive via Streamlit, no fixed release): accepted exception in `docs/DEPENDENCIES.md`, ignored explicitly in CI.
- [ ] **The project's own release gates fail** (fresh 3.0.0 held-out: 3 gates, 10/17 acceptance criteria). The README says so; it is not presented as production-ready.
- [x] Remote CI passed on `6eea0fc` (run 51338894103: dependency-audit, browser-e2e, test 3.11/3.12/3.13 all success). CI success is a reproducibility check, not release acceptance.
- [ ] Dependabot PR runs show failing `test` jobs because their branches predate the CI fix (`ee9c13e`); they are unmerged and need a rebase and review before any merge.
- [ ] Two Dependabot PRs (actions/checkout 7, actions/setup-python 7) and a Docker base-image branch exist on the remote; resolve only after compatibility checks.
- [ ] Container config untested (Docker unavailable).
- [ ] Remote branches other than `main` (dependabot) are public once the repo is public; the local backup branch, backup tag and bundle must never be pushed.

## Steps (owner)
1. Push `main` only: `git push origin refs/heads/main:refs/heads/main` (never `--all`, `--mirror`, `--tags`).
2. Watch CI to completion; read any failure rather than re-running blindly.
3. Set description and topics (suggested: `loan-origination`, `multi-agent`, `langgraph`, `fastapi`, `streamlit`, `ai-governance`, `llm-evaluation`, `human-in-the-loop`, `fintech`, `synthetic-data`).
4. Re-read this checklist, then switch visibility to public (Settings, Danger Zone) or `gh repo edit im4peace/loanflow-ai --visibility public --accept-visibility-change-consequences`.
5. Verify anonymously: open the repo URL in a private window; `git ls-remote https://github.com/im4peace/loanflow-ai` without credentials.
6. Pin on the profile: profile page, "Customize your pins", tick the repository, Save.
