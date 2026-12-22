"""Shared helper: ask the LLM for a bounded, validated summary of TRUSTED facts, or fall back."""

from loanflow.agents.schemas import Narrative
from loanflow.llm.base import LLMError, LLMRequest, TokenUsage
from loanflow.llm.guard import narrative_is_grounded
from loanflow.llm.structured import StructuredLLMClient

SYSTEM = (
    "You write one short factual summary of the structured facts provided. "
    "Do not make or imply a credit decision. Do not invent numbers or facts. "
    'Reply with JSON: {"summary": "<text>"}.'
)


USER_PREFIX = "Facts (trusted, structured): "


def narrate(
    client: StructuredLLMClient | None, facts: dict[str, str | int | bool]
) -> tuple[Narrative | None, str | None, str, TokenUsage]:
    """Return (narrative|None, model_id, provider, usage). Never raises on LLM trouble."""
    if client is None:
        return None, None, "none", TokenUsage()
    request = LLMRequest(
        task="narrative",
        system=SYSTEM,
        user=USER_PREFIX + "; ".join(f"{k}={v}" for k, v in sorted(facts.items())),
        facts=dict(facts),
    )
    try:
        res = client.generate(request, Narrative)
    except LLMError:
        return None, None, client.provider.name, TokenUsage()
    if not narrative_is_grounded(res.value.summary, facts).grounded:
        # Deterministic control: ungrounded model text is discarded; usage is still reported.
        return None, res.model, res.provider, res.usage
    return res.value, res.model, res.provider, res.usage
