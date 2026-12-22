# User guide

LoanFlow AI is a **simulated** loan-origination workspace. Every applicant, document, bureau answer and bank connection is synthetic.

## Start it
```bash
pip install --require-hashes -r requirements-app.lock && pip install --no-deps -e .
python scripts/launch_demo.py        # creates demo users, starts API :8000 and UI :8501 (localhost only)
```
Open http://127.0.0.1:8501 and sign in with an account from `data/local/demo_credentials.txt`.

## Screens
| Screen | Who uses it | What you do |
|---|---|---|
| **Executive dashboard** | everyone | KPIs, status breakdown, funnel, measured processing time, agent results, simulated integration health, recent activity. Every number comes from stored records; an empty system shows an empty state, not placeholder data. |
| **Loan application** | Loan Operations | Create or pick a synthetic applicant, choose a product, amount, tenor, obligations; the repayment calculator updates live (illustrative rate). Submit, then generate or upload synthetic PDFs, run the workflow and track status. |
| **Application pipeline** | everyone | Search, filter (status, product, date range), paginate; open a case to see its stage tracker, reasons for referral/block/failure, event timeline, documents and decisions; resume a failed case where allowed. |
| **Agent control tower** | everyone | Execution sequence with the parallel verification group, current stage, checkpoint/recovery state, per-agent duration, retries, tokens, evidence refs, correlation IDs and integration calls. A banner states that the LLM is the deterministic mock. |
| **Underwriting workbench** | Underwriter / Risk Reviewer (decide), others read | Evidence panels, policy findings, the recommendation (advisory) and the clearly separated *unverified* narrative; record Approve / Reject / Return with a mandatory reason. Stale recommendations are refused. |
| **Integration monitoring** | everyone; Administrator / Loan Ops can change behaviour | Per-adapter breaker state, success rate, call history; switch an adapter to a failure scenario and back to show recovery. |
| **Audit & governance** | Auditor / Administrator | Searchable audit timeline, decisions, executions, auth events, chain + checkpoint verification, sanitised CSV export. |
| **Demo mode** | Loan Operations | One-click launcher for the ten scenarios. |

## Things worth knowing
* The reviewer name on a decision is whoever you are signed in as; it cannot be typed.
* Risk reviewers can reject or return but not approve; administrators and auditors cannot decide at all.
* There is no booking or disbursement anywhere in the product.
* Sessions last 30 minutes; after that you are returned to the sign-in page.
