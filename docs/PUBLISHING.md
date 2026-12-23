# Publishing to a private GitHub repository

Nothing has been pushed. There is no remote yet. **Ask the maintainer before the first push.**

## Pre-flight checklist (done for Phase 4 – re-run before every push)
* `git status` clean; `ruff check . && ruff format --check .`; `pytest -q --ignore=tests/e2e --cov=loanflow` and `pytest tests/e2e -q`; `python scripts/scan_secrets.py`.
* History scan: every blob of every commit was scanned with the `loanflow.secretscan` patterns (0 hits at the time of Phase 4 start).
  Re-run `python scripts/scan_secrets.py` plus a history walk if more commits were added.
* Synthetic-only data: the sole PII-shaped string in history is a deliberately fake ID used as a negative test fixture.
* **Author metadata:** all commits carry the maintainer's configured name and e-mail address. Pushing publishes that address in the
  history. If that is not wanted, decide **before** the first push (e.g. a GitHub no-reply address for *future* commits). Existing history
  is deliberately not rewritten.
* `data/local/` (database, demo credentials, checkpoint key) is git-ignored; confirm with `git status --ignored`.
* **Licence:** none has been chosen. An MIT `LICENSE` is only added after the maintainer confirms. Dependencies are permissive plus two
  MPL-2.0 packages (see `docs/DEPENDENCIES.md`).

## Steps (run by the maintainer)
```bash
gh auth login                                   # once
gh repo create loanflow-ai --private --source . --remote origin   # creates the PRIVATE repo, no push
git push -u origin main                         # only after explicit approval
```
Then enable: branch protection on `main`, Dependabot, secret scanning + push protection (Settings → Code security).
The CI workflow (`.github/workflows/ci.yml`) has **never run remotely**; do not claim CI results until the first run completes.
