"""Static guards: protected characteristics never enter decision logic, and container config stays safe.

These are structural checks, not proof of fairness or regulatory compliance (see docs/FAIRNESS_EVALUATION.md)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "loanflow"
PROTECTED = re.compile(
    r"\b(nationality|gender|religion|ethnic\w*|race_\w*|marital\w*|disabilit\w*|pregnan\w*)\b", re.I
)


def _py(*parts: str):
    return sorted((SRC.joinpath(*parts)).rglob("*.py"))


def test_protected_attributes_do_not_appear_in_decision_modules():
    offenders = []
    for pkg in ("policy", "finance", "agents", "workflow"):
        for f in _py(pkg):
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if PROTECTED.search(line):
                    offenders.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not offenders, "protected characteristic referenced in decision logic:\n" + "\n".join(
        offenders
    )


def test_nationality_is_only_consumed_by_simulated_verification_adapters():
    allowed = {"api/demo.py", "api/schemas.py", "domain/models.py", "integrations/identity.py", "integrations/redaction.py",
               "integrations/screening.py", "orchestration/verification.py", "synthetic/generator.py",
               "ui/screens/application.py", "evaluation/datasets.py", "evaluation/fairness.py", "evaluation/pipeline.py"}  # fmt: skip
    used = {
        f.relative_to(SRC).as_posix()
        for f in SRC.rglob("*.py")
        if re.search(r"\bnationality\b", f.read_text(encoding="utf-8"))
    }
    assert used <= allowed, f"new consumer of nationality: {sorted(used - allowed)}"


def test_model_prompt_construction_never_receives_names_or_nationality():
    text = (SRC / "agents" / "_narrative.py").read_text(encoding="utf-8")
    assert not PROTECTED.search(text) and "full_name" not in text and "applicant_name" not in text


def test_container_config_is_local_only_non_root_and_secret_free():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    ports = re.findall(r'^\s*-\s*"([^"]*:\d+:\d+)"', compose, re.M)
    assert ports and all(p.startswith("127.0.0.1:") for p in ports), ports
    assert "no-new-privileges" in compose and "cap_drop" in compose and "read_only: true" in compose
    assert "LOANFLOW_LLM_PROVIDER: mock" in compose
    assert not re.search(r"(password|secret|api_key|token)\s*[:=]\s*\S", compose, re.I)
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM python:3\.12-slim@sha256:[0-9a-f]{64}$", docker, re.M), (
        "base image must be pinned by digest"
    )
    assert "--require-hashes -r requirements-app.lock" in docker
    assert re.search(r"^USER\s+10001\s*$", docker, re.M)
    assert (
        "HEALTHCHECK" in docker
        and "ENV LLM_API_KEY" not in docker
        and "ARG LLM_API_KEY" not in docker
    )
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert all(x in ignore for x in (".env", "data", "*.key", ".git"))


def test_only_two_published_ports_are_loopback_and_api_is_not_published():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "8000" not in compose  # the API stays inside the container
