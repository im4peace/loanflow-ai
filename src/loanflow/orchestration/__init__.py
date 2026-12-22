"""LangGraph workflow wiring agents, deterministic policy and the human review queue."""

import os

# langgraph depends on langsmith, which can ship traces to a third party when tracing is enabled.
# Default it OFF so no case data leaves the process unless an operator explicitly opts in by
# setting these variables to "true" before import.
for _var in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING_V2"):
    os.environ.setdefault(_var, "false")
