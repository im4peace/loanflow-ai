# Recruiter / reviewer walkthrough (about 10 minutes)

All steps use synthetic data and simulated integrations on localhost.

1. **Launch** – `python scripts/launch_demo.py`; open http://127.0.0.1:8501. (API docs: http://127.0.0.1:8000/api/v1/docs)
2. **Sign in as `ops.demo`** (password in `data/local/demo_credentials.txt`).
3. **Demo mode → scenario 1 "Eligible case"** → *Submit scenario* → *Run workflow*. Watch the stage tracker: onboarding, document
   intelligence, the four **parallel** verification calls, KYC, credit, affordability, policy, underwriting, then **Awaiting human**.
4. **Agent control tower** – inspect per-agent durations, evidence refs, correlation ID and the mock-LLM banner.
5. **Sign out, sign in as `underwriter.demo` → Underwriting workbench.** Read bureau findings, verified income, DBR, policy findings, the
   advisory recommendation and the separately labelled narrative. Approve with a reason. Note the confirmation shows *your* name.
6. **Try to break it:** sign in as `risk.demo` and confirm *Approve* is not offered; as `admin.demo` confirm no decision form appears.
7. **Failure and recovery:** as `ops.demo` run scenario 7 (bureau failure) → the case fails safely. As `admin.demo`, Integration monitoring →
   *Credit bureau → standard → Apply*. As `ops.demo`, open the case in the pipeline and *Resume workflow* → it reaches human review.
   Run scenario 10 to see recovery from a simulated mid-run interruption.
8. **Controls demonstrated by the other scenarios:** 2 incomplete docs, 3 identity mismatch, 4 screening match, 5 high debt (policy block),
   6 income mismatch (unverified income is never used), 8 prompt injection inside a document (flagged, ignored), 9 duplicate submission.
9. **Sign in as `auditor.demo` → Audit & governance.** *Verify hash chain and checkpoints*; filter events by `human_decision_recorded`; read
   the authentication events; export the sanitised CSV. Read the box explaining that same-machine checkpoints are **not** independent.

Headless equivalent (API only): `python scripts/run_demo_flow.py` runs all ten scenarios, performs one human approval as the underwriter
account and verifies the audit chain.
