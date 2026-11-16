import json
import subprocess
import sys
from pathlib import Path

import pytest
import synpp
import yaml
from synpp.general import PipelineError


@pytest.fixture
def config_path(tmp_path):
    path = tmp_path / "config.yml"
    path.write_text("run: []\ndryrun: true\ndebug: true\nconfig: {}\n")
    return path


@pytest.mark.parametrize("option", ["dryrun", "debug"])
@pytest.mark.parametrize("value, expected", [("true", True), ("false", False), ("TRUE", True)])
def test_execution_override(config_path, monkeypatch, option, value, expected):
    pipelines = []
    monkeypatch.setattr(synpp.Synpp, "run_pipeline", lambda self: pipelines.append(self))
    original = config_path.read_bytes()
    synpp.run_from_cmd([str(config_path), "--" + option, value])
    pipeline = pipelines[0]
    assert getattr(pipeline, option) is expected
    assert getattr(pipeline, "debug" if option == "dryrun" else "dryrun") is True
    assert pipeline.config == {}
    assert config_path.read_bytes() == original


def test_omitted_execution_flags_keep_yaml_or_defaults(config_path, monkeypatch):
    pipelines = []
    monkeypatch.setattr(synpp.Synpp, "run_pipeline", lambda self: pipelines.append(self))
    synpp.run_from_cmd([str(config_path)])
    config_path.write_text("run: []\n")
    synpp.run_from_cmd([str(config_path)])
    assert [(item.dryrun, item.debug) for item in pipelines] == [(True, True), (False, False)]


@pytest.mark.parametrize("flag", ["--dryrun", "--debug"])
@pytest.mark.parametrize("values", [[], ["yes"], ["1"], ["--run", "some.stage"]])
def test_execution_flags_reject_missing_or_invalid_values(config_path, flag, values):
    with pytest.raises(PipelineError, match=flag + " expects true or false"):
        synpp.run_from_cmd([str(config_path), flag] + values)


def test_flags_combine_with_existing_overrides(config_path, monkeypatch, tmp_path):
    pipelines = []
    monkeypatch.setattr(synpp.Synpp, "run_pipeline", lambda self: pipelines.append(self))
    synpp.run_from_cmd([
        "--debug", "true", str(config_path), "--dryrun", "false",
        "--config:int", "threads", "8", "--config:json", "debug", "false",
        "--working-directory", str(tmp_path), "--run", "tests.fixtures.fixture_stage",
        "--debug", "false",
    ])
    pipeline = pipelines[0]
    assert pipeline.debug is False
    assert pipeline.dryrun is False
    assert pipeline.config == {"threads": 8, "debug": False}
    assert pipeline.working_directory == str(tmp_path)
    assert pipeline.definitions == [{"descriptor": "tests.fixtures.fixture_stage", "config": {}}]


def test_module_dryrun_prevents_execution_and_cache_checks(tmp_path):
    # The command must succeed even though neither a stage cache nor a result exists.
    (tmp_path / "cli_stage.py").write_text(
        'def configure(context): pass\n'
        'def execute(context): raise AssertionError("stage must not execute")\n'
    )
    path = tmp_path / "config.yml"
    path.write_text(yaml.safe_dump({
        "run": ["cli_stage"], "dryrun": False, "debug": False,
        "working_directory": str(tmp_path),
    }))
    # Import the same installed/source package in the subprocess without changing PYTHONPATH.
    script = (
        "import runpy, sys; sys.path[:0] = "
        + json.dumps([str(tmp_path), str(Path(synpp.__file__).parent.parent)])
        + "; runpy.run_module('synpp', run_name='__main__')"
    )
    result = subprocess.run([
        sys.executable, "-c", script, str(path), "--dryrun", "true", "--debug", "true",
    ], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "pipeline.json").exists()
    assert not list(tmp_path.glob("*.p"))
