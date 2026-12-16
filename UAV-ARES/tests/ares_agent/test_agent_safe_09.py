"""Safe default (dry-run unless --live) and the shared ML model file (agent side)."""
import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
pytest.importorskip("pymavlink")

from ares_agent import __main__ as agent_main  # noqa: E402
from ares_agent import load_config  # noqa: E402
from test_agent import _cfg  # noqa: E402


def test_default_is_dry_run():
    assert load_config(None).dry_run is True
    assert load_config(str(ROOT / "configs" / "agent.yaml")).dry_run is True


def test_live_flag_turns_dry_run_off():
    cfg = agent_main.config_from_args(agent_main.parse_args(["--live"]))
    assert cfg.dry_run is False
    assert agent_main.config_from_args(agent_main.parse_args([])).dry_run is True
    assert agent_main.config_from_args(agent_main.parse_args(["--dry-run"])).dry_run is True


def test_live_and_dry_run_together_is_an_error(capsys):
    with pytest.raises(SystemExit) as exc:
        agent_main.parse_args(["--live", "--dry-run"])
    assert exc.value.code == 2
    assert "not allowed with" in capsys.readouterr().err


def test_agent_status_reports_the_model_source_and_sha(tmp_path):
    pytest.importorskip("sklearn")
    pytest.importorskip("joblib")
    import numpy as np
    from ares_agent.detectors import Detectors
    from ares_ml.model import save_model, train_model
    f = tmp_path / "shared.joblib"
    save_model(train_model(np.random.default_rng(1).normal(size=(300, 8))), str(f))
    d = Detectors.load(_cfg(tmp_path, model_file=str(f), normal_csvs=[]))
    info = d.status()["ml_model"]
    assert info == {"source": "file", "n_train": 300, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()[:12]}


def test_agent_exits_2_when_the_configured_model_file_is_missing(tmp_path, capsys):
    cfg = tmp_path / "agent.yaml"
    cfg.write_text(f"log_dir: {tmp_path.as_posix()}/logs\nml:\n  enabled: true\n  model_file: {tmp_path.as_posix()}/nope.joblib\n",
                   encoding="utf-8")
    assert agent_main.main(["--config", str(cfg)]) == 2
    err = capsys.readouterr().err
    assert "ml.model_file" in err and "ml.enabled: false" in err