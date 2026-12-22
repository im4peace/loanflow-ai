import io

import pytest

from loanflow.evaluation.governance_config import Price, load_governance
from loanflow.evaluation.providers import (
    ApprovalRefusedError,
    ProviderSpec,
    build_eval_provider,
    confirm_on_terminal,
    estimate_cost,
    preflight,
)
from loanflow.llm.external import ExternalLLMProvider
from loanflow.llm.mock import MockLLMProvider
from loanflow.llm.ollama import OllamaProvider

CFG = load_governance()
EXT = ProviderSpec(kind="openai_compatible", model="m1", base_url="https://llm.example.test/v1")
LOC = ProviderSpec(kind="ollama", model="llama-x")
ENV_EXT = {"LOANFLOW_EVAL_ALLOW_EXTERNAL": "true", "LLM_API_KEY": "sk-test-not-real-0000"}
YES = lambda pf, spec: True  # noqa: E731
NO = lambda pf, spec: False  # noqa: E731
PRICED = CFG.model_copy(
    update={"pricing": {"openai_compatible:m1": Price(input_per_1m_usd=1.0, output_per_1m_usd=2.0)}}
)


def test_mock_is_default_and_needs_no_approval():
    p, pf = build_eval_provider(ProviderSpec(), CFG, calls=100, environ={})
    assert isinstance(p, MockLLMProvider) and pf is None
    assert ProviderSpec().is_mock and "not a language model" in ProviderSpec().label


@pytest.mark.parametrize(
    "env,kw,why",
    [
        ({}, {}, "LOANFLOW_EVAL_ALLOW_EXTERNAL"),
        ({"LOANFLOW_EVAL_ALLOW_EXTERNAL": "true"}, {}, "LLM_API_KEY"),
        ({"LOANFLOW_EVAL_ALLOW_EXTERNAL": "TRUE", "LLM_API_KEY": "x"}, {}, "max-cost"),
        (ENV_EXT, {"max_cost_usd": 1.0}, "cost cap cannot be enforced"),
    ],
)
def test_external_requires_every_precondition(env, kw, why):
    with pytest.raises(ApprovalRefusedError, match=why):
        build_eval_provider(EXT, CFG, calls=10, environ=env, confirm=YES, **kw)


def test_external_refuses_without_human_confirmation_and_cost_cap_breach():
    with pytest.raises(ApprovalRefusedError, match="confirmation"):
        build_eval_provider(EXT, PRICED, calls=10, environ=ENV_EXT, confirm=NO, max_cost_usd=5.0)
    with pytest.raises(ApprovalRefusedError, match="exceeds the cap"):
        build_eval_provider(
            EXT, PRICED, calls=10_000_000, environ=ENV_EXT, confirm=YES, max_cost_usd=0.01
        )
    with pytest.raises(ApprovalRefusedError, match="base URL"):
        build_eval_provider(
            EXT.model_copy(update={"base_url": ""}),
            PRICED,
            calls=1,
            environ=ENV_EXT,
            confirm=YES,
            max_cost_usd=1,
        )
    with pytest.raises(Exception, match="model name"):
        build_eval_provider(ProviderSpec(kind="ollama"), CFG, calls=1, environ={}, confirm=YES)


def test_external_success_path_and_secret_hygiene():
    p, pf = build_eval_provider(
        EXT, PRICED, calls=100, environ=ENV_EXT, confirm=YES, max_cost_usd=5.0
    )
    assert isinstance(p, ExternalLLMProvider) and "sk-test" not in repr(p)
    assert pf.calls == 100 and pf.cost_basis.startswith("estimated") and pf.est_cost_usd > 0
    assert "no names, identifiers, income or document text" in pf.data_sent


def test_local_model_needs_its_own_enablement_and_confirmation():
    with pytest.raises(ApprovalRefusedError, match="LOCAL_MODEL"):
        build_eval_provider(LOC, CFG, calls=5, environ={}, confirm=YES)
    with pytest.raises(ApprovalRefusedError, match="confirmation"):
        build_eval_provider(
            LOC, CFG, calls=5, environ={"LOANFLOW_EVAL_ALLOW_LOCAL_MODEL": "true"}, confirm=NO
        )
    p, pf = build_eval_provider(
        LOC, CFG, calls=5, environ={"LOANFLOW_EVAL_ALLOW_LOCAL_MODEL": "true"}, confirm=YES
    )
    assert (
        isinstance(p, OllamaProvider) and pf.est_cost_usd == 0.0 and "local model" in pf.cost_basis
    )


def test_cost_is_always_labelled_and_never_invented():
    assert estimate_cost(CFG, ProviderSpec(), 1000, 1000) == (
        0.0,
        "not_applicable (no billable provider)",
    )
    cost, basis = estimate_cost(CFG, EXT, 1000, 1000)
    assert cost is None and basis.startswith("not_priced")
    cost, basis = estimate_cost(PRICED, EXT, 1_000_000, 1_000_000)
    assert cost == 3.0 and basis.startswith("estimated")
    assert preflight(CFG, EXT, 10).est_cost_usd is None


class _Tty(io.StringIO):
    def isatty(self):
        return True


def test_terminal_confirmation_needs_a_tty_and_the_exact_phrase():
    pf = preflight(PRICED, EXT, 7)
    assert (
        confirm_on_terminal(
            pf, EXT, stdin=io.StringIO("SEND 7 PROMPTS TO openai_compatible\n"), out=io.StringIO()
        )
        is False
    )  # not a tty
    assert confirm_on_terminal(pf, EXT, stdin=_Tty("yes\n"), out=io.StringIO()) is False
    out = io.StringIO()
    assert (
        confirm_on_terminal(pf, EXT, stdin=_Tty("SEND 7 PROMPTS TO openai_compatible\n"), out=out)
        is True
    )
    assert "no names, identifiers, income" in out.getvalue()
