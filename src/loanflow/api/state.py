import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from loanflow.auth.service import AuthService
from loanflow.orchestration.graph import WorkflowEngine
from loanflow.orchestration.services import Services
from loanflow.persistence.reporting import ReportingQueries


@dataclass
class ApiConfig:
    db_path: str = ":memory:"
    session_ttl_s: int = 1800
    max_login_failures: int = 5
    login_window_s: int = 300
    max_upload_bytes: int = 1_048_576
    checkpoint_dir: str | None = None
    checkpoint_key: bytes | None = None
    integration_timeout_s: float = 0.5
    integration_retries: int = 1
    demo_mode: bool = True  # exposes scenario launcher + simulation controls
    cors_origins: list[str] = field(default_factory=list)  # empty: no cross-origin access


@dataclass
class AppState:
    config: ApiConfig
    svc: Services
    auth: AuthService
    engine: WorkflowEngine
    reporting: ReportingQueries
    lock: threading.Lock = field(default_factory=threading.Lock)
    root: Path = Path(".")
    current_app: str = ""
    crash_plan: dict[str, str] = field(default_factory=dict)  # application_id -> step (demo only)
    governance: Any = None  # evaluation.governance.GovernanceService
    gov_config: Any = None  # evaluation.governance_config.GovernanceConfig
