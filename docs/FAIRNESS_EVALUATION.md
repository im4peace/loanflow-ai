# Fairness and consistency evaluation

**This is a consistency check on synthetic attribute swaps. It is not evidence of demographic fairness, not a bias audit,
and not a regulatory compliance claim.**

Protected characteristics are never inputs to decision logic. Enforced structurally by `tests/unit/test_decision_inputs.py`
(no protected-attribute identifiers in `policy/`, `finance/`, `agents/`, `workflow/`; `nationality` consumed only by the simulated
identity/screening adapters and data plumbing). Age (date of birth) is an **explicit configured policy criterion** (MIN_AGE,
MAX_AGE_AT_MATURITY), documented as such.

Paired method: 23 base cases × 8 variants = 184 pairs. Variants: name_simple, name_apostrophe_hyphen, name_latin1_diacritics,
name_long, nationality_a, nationality_b, employer_other, identifier_other. A pair is consistent if the fingerprint is identical: final status, error flag, issue codes, failed policy rules, financial
figures, recommendation outcome, narrative sources and credit score. Measured (mock, dev and held-out): **184/184 consistent**.

Limits: synthetic names/nationalities only; behaviour of a real model across demographic groups is not measured; consistency
of outputs ≠ absence of disparate impact; nationality is passed to the simulated screening adapter, which is a deliberate
simulation, and real screening would need legal review.
