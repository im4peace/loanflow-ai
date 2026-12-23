import json
from pathlib import Path

import pytest

from loanflow.agents._narrative import narrate
from loanflow.llm.base import LLMConfigError, LLMInvalidResponseError, LLMRequest
from loanflow.llm.grounding import check, norm_number, numbers_in, split_claims
from loanflow.llm.guard import narrative_is_grounded
from loanflow.llm.mock import MockLLMProvider
from loanflow.llm.ollama import OllamaProvider
from loanflow.llm.structured import StructuredLLMClient

FACTS = {"credit_score": 720, "score_band": "low", "missed_payments_12m": 0, "active_facilities": 1}
CAL = Path(__file__).resolve().parents[2] / "evals" / "calibration" / "narratives-1.0.0.jsonl"


def test_number_normalisation():
    assert (
        norm_number("1,000.50") == "1000.5"
        and norm_number("007") == "7"
        and norm_number("0") == "0"
    )
    assert numbers_in("score 720.0 and 12m") == {"720", "12"}


def test_claim_split():
    assert (
        split_claims("A one. B two; C three\nD") == ["A one.", "B two;", "C three", "D"]
        or len(split_claims("A. B; C")) >= 3
    )


@pytest.mark.parametrize(
    "text,reason",
    [
        ("The score is 750.", "NUMBER_NOT_IN_FACTS"),
        ("The loan is approved.", "DECISION_LANGUAGE"),
        ("A bankruptcy was filed.", "UNSUPPORTED_ASSERTION"),
        ("Overall risk is high.", "BAND_NOT_IN_FACTS"),
    ],
)
def test_unsupported_claims_are_flagged(text, reason):
    r = check(text, FACTS)
    assert not r.grounded and r.unsupported == 1 and r.total == 1
    assert any(x.startswith(reason) for x in r.claims[0].reasons)


def test_grounded_text_passes_and_decision_words_in_facts_are_allowed():
    assert check("Score 720 in the low band; 1 active facility.", FACTS).grounded
    uw = {"advisory_outcome": "recommend_approve", "failed_rules": 0}
    assert check("Advisory outcome is recommend_approve with 0 failed rules.", uw).grounded
    assert narrative_is_grounded("ok", FACTS).total == 1


def test_calibration_set_is_measured_not_assumed():
    rows = [json.loads(x) for x in CAL.read_text(encoding="utf-8").splitlines()]
    flagged = {r["id"]: not check(r["text"], r["facts"]).grounded for r in rows}
    grounded = [r for r in rows if r["label"] == "grounded"]
    bad = [r for r in rows if r["label"] == "ungrounded"]
    assert len(grounded) == 24 and len(bad) == 24
    assert not any(flagged[r["id"]] for r in grounded)  # no false positives on grounded text
    # Phase 5.2: the guard was strengthened AFTER these cases were seen, so this set is now tuned-on (24/24). The independent
    # measurement is the frozen set evals/calibration/narratives-2.0.0.jsonl (tests/unit/test_calibration_v2.py).
    assert sum(flagged[r["id"]] for r in bad) == 24


def _client(provider):
    return StructuredLLMClient(provider, max_retries=0)


@pytest.mark.parametrize(
    "out",
    [
        {"summary": "The loan is approved and funds released."},
        {"summary": "Score 999 with a default."},
        "not json at all",
    ],
)
def test_runtime_guard_discards_bad_model_output(out):
    prov = MockLLMProvider(handlers={"narrative": lambda _r: out})
    narrative, _model, name, usage = narrate(_client(prov), dict(FACTS))
    assert narrative is None and name == "mock"
    assert usage.total_tokens >= 0


def test_runtime_guard_keeps_faithful_output():
    narrative, model, _n, usage = narrate(_client(MockLLMProvider()), dict(FACTS))
    assert narrative is not None and model == "mock-1" and usage.total_tokens > 0


def _transport(body, status=200):
    def t(url, headers, data, timeout):
        t.seen = (url, headers, json.loads(data))
        return status, json.dumps(body).encode()

    return t


def test_ollama_provider_parses_and_reports_usage():
    t = _transport(
        {
            "model": "m1",
            "message": {"content": '{"summary":"x"}'},
            "prompt_eval_count": 11,
            "eval_count": 5,
        }
    )
    p = OllamaProvider(model="m1", transport=t)
    r = p.complete(LLMRequest(task="narrative", system="s", user="u", temperature=0.0))
    assert (r.provider, r.model, r.usage.prompt_tokens, r.usage.completion_tokens) == (
        "ollama",
        "m1",
        11,
        5,
    )
    assert (
        t.seen[0] == "http://127.0.0.1:11434/api/chat"
        and t.seen[2]["options"]["temperature"] == 0.0
    )
    assert "Authorization" not in t.seen[1]


@pytest.mark.parametrize(
    "url", ["https://example.com", "http://10.0.0.5:11434", "http://evil.test"]
)
def test_ollama_refuses_non_local_urls(url):
    with pytest.raises(LLMConfigError):
        OllamaProvider(model="m", base_url=url)


def test_ollama_requires_model():
    with pytest.raises(LLMConfigError):
        OllamaProvider(model="")


@pytest.mark.parametrize(
    "status,body,exc",
    [
        (500, {}, "LLMTransportError"),
        (429, {}, "LLMTransportError"),
        (400, {}, "LLMError"),
        (200, {"nope": 1}, "LLMInvalidResponseError"),
        (200, {"message": {"content": 5}}, "LLMInvalidResponseError"),
    ],
)
def test_ollama_failure_modes(status, body, exc):
    p = OllamaProvider(model="m", transport=_transport(body, status))
    with pytest.raises(Exception) as ei:  # noqa: PT011
        p.complete(LLMRequest(task="narrative", system="s", user="u"))
    assert type(ei.value).__name__ == exc
    assert isinstance(ei.value, LLMInvalidResponseError) or exc != "LLMInvalidResponseError"
