# Audit and Traceability

## 1. What is recorded
| Event type | Written by | Actor type |
|---|---|---|
| `application_submitted` | CaseService | system |
| `state_transition` | LifecycleService (same transaction as the state change) | system / agent / human |
| `agent_executed` | AgentRunner (same transaction as the execution record) | agent |
| `policy_evaluated` | workflow policy step (with the assessment) | system |
| `recommendation_issued` | workflow underwriting step (with the recommendation) | agent |
| `human_decision_recorded` | ApprovalService (with the decision and transition) | human |
| `material_change` | CaseService.amend | system / human |
| `workflow_checkpoint` | human review queue | system |
| `governance_check` | governance step | agent |
| `access_denied` | LifecycleService / ApprovalService | the attempted actor (token never logged) |

Details hold ids, statuses, rule ids and counts, never names, income, or raw model/document text.
Correlation: every execution of one workflow run shares a `correlation_id`; every event carries the `application_id`.

## 2. Hash chain
`AuditEvent.compute_hash()` is SHA-256 over **canonical JSON** of the event (`model_dump(mode="json")`, keys sorted, no
whitespace, `event_hash` excluded). Fields: `event_id`, `application_id`, `sequence`, `timestamp`, `event_type`, `actor_type`,
`actor_id`, `details`, `prev_hash`.

`SqliteAuditRepository.append` runs inside `BEGIN IMMEDIATE`: read head, assign `sequence = head + 1`, set `prev_hash = head.hash`,
seal, insert. A rollback of an enclosing transaction removes the event, so audit and business data cannot diverge. Unique constraints on
`sequence`, `event_id` and `event_hash`; SQL triggers abort `UPDATE` and `DELETE` on `audit_events`.

## 3. Verification (`persistence/audit_verify.verify_chain`)
Re-derives every hash and link from stored rows and reports: edited payload, sequence gap (deletion), out-of-order sequence (reordering),
broken `prev_hash` link, row/payload disagreement, duplicate or inconsistent `event_id`, unreadable payload.
Optional `expected_head=(sequence, hash)` compares against an externally held checkpoint. `start_sequence=n` verifies a segment
anchored on the stored hash of event `n-1` (used by the governance step for speed).

| Attack on the stored log | Detected by `verify_chain`? | Test |
|---|---|---|
| Modify an event's content | **Yes** (hash mismatch) | `test_tamper_modification_detected` |
| Modify content and recompute that event's hash | **Yes** (next event's link breaks) | `..._recomputed_hash_breaks_next_link` |
| Delete a middle event | **Yes** (sequence gap) | `test_tamper_removal_detected` |
| Reorder events | **Yes** | `test_tamper_reordering_detected` |
| Insert/duplicate an event id | **Yes** | `test_audit_duplicate_event_id_rejected`, `test_tamper_column_payload_disagreement` |
| Corrupt a payload | **Yes** | `test_tamper_duplicate_event_id_and_unreadable_payload` |
| **Delete the newest events (truncate the tail)** | **No**, unless a trusted checkpoint is supplied | `test_tail_truncation_needs_external_checkpoint` |
| **Rewrite the whole chain consistently** | **No**, unless a trusted checkpoint is supplied | `test_full_rewrite_by_attacker_with_db_access_is_not_detectable_alone` |

## 4. Honest limits (read this before relying on it)
- **This is tamper-evident, not tamper-proof.** Anyone with write access to the database file can drop the triggers (the tests do exactly
  that) and rewrite rows.
- A hash chain proves internal consistency. It cannot, by itself, detect truncation of the tail or a full recomputed rewrite, because an attacker
  can produce a shorter or different chain that is equally self-consistent. Detection needs a **trusted checkpoint held outside the database**
  (the latest `(sequence, hash)` published to write-once storage, a separate system, or signed and timestamped by a third party). Phase 2 provided
  the comparison hook (`expected_head`); Phase 3 adds a simulated external publisher (section 4a) but still **no independent real-world anchor**.
- The chain is global (one sequence for all applications), so concurrent writers serialise on the write lock. SQLite is acceptable for the demo; it would need
  a different design for scale.
- Timestamps come from the application clock, not a trusted time source.
- Events record that something happened; they do not prove the content of an LLM interaction (prompts and raw outputs are intentionally not stored).

## 4a. External checkpoints (Phase 3, simulated anchor)
`persistence/audit_checkpoint.py` publishes `(sequence, event_hash, published_at, prev_mac, mac)` records (HMAC-SHA256, key from
`LOANFLOW_AUDIT_CHECKPOINT_KEY`, at least 16 bytes) to an append-only JSON-lines file in a **separate directory**. Each record chains to the
previous one. `verify_against_checkpoints` re-verifies the whole chain, authenticates and links every checkpoint, and requires each checkpointed
`(sequence, hash)` to exist unchanged in the database. Tested outcomes: tail truncation detected; consistent full rewrite detected; forged,
reordered or removed checkpoints detected; wrong key detected; publishing refuses a corrupt or empty log.

CLI: `python -m loanflow.audit_cli verify --db PATH [--checkpoint-dir DIR] [--json]` and `publish --db PATH --checkpoint-dir DIR`
(exit 0 verified, 1 failed, 2 configuration error; the key comes from the environment only).

**This is not an independent trust boundary.** The key and both stores live on the same host: an administrator can forge a consistent history, or
delete the checkpoint file (indistinguishable from "never published" unless the expected count is tracked elsewhere). See `THREAT_MODEL.md` section 3.
Multi-process tests (4 spawned processes x 25 appends on one SQLite file) show a contiguous sequence and a valid chain.

## 5. Governance checks (Audit and Governance agent)
Critical findings (any one makes `ok=false`): missing execution evidence for a completed step; missing policy evaluation or recommendation
where the state requires one; policy-ineligible case in human review; `POLICY_INELIGIBLE` while policy actually passed; decided
state without exactly one decision record; decision recorded while still pending; invalid audit chain. Warning: stale recommendation. Info: retries occurred.
Results are stored on the checkpoint (`governance_ok`) and as a `governance_check` event. A failed check is reported, not auto-remediated.
