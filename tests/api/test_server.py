import pytest

from loanflow.api import server


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "127.0.0.5"])
def test_loopback_hosts_allowed(host):
    assert server.is_loopback(host)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "example.com", "::"])  # noqa: S104
def test_non_loopback_hosts_detected(host):
    assert not server.is_loopback(host)


def test_refuses_remote_bind_without_explicit_override(capsys):
    with pytest.raises(SystemExit) as e:
        server.main(["--host", "0.0.0.0"])  # noqa: S104
    assert e.value.code == 2
    assert "localhost-only" in capsys.readouterr().err


def test_config_from_env_is_local_and_generates_a_checkpoint_key(tmp_path):
    cfg = server.config_from_env({"LOANFLOW_LOCAL_DIR": str(tmp_path), "LOANFLOW_DEMO_MODE": "0"})
    assert cfg.db_path == str(tmp_path / "loanflow.db") and cfg.demo_mode is False
    assert len(cfg.checkpoint_key) >= 16
    again = server.config_from_env({"LOANFLOW_LOCAL_DIR": str(tmp_path)})
    assert again.checkpoint_key == cfg.checkpoint_key  # stable per install
    env = server.config_from_env({"LOANFLOW_LOCAL_DIR": str(tmp_path),
                                  "LOANFLOW_AUDIT_CHECKPOINT_KEY": "k" * 20})  # fmt: skip
    assert env.checkpoint_key == b"k" * 20
