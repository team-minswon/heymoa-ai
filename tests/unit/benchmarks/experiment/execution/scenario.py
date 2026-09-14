"""실험 실행 테스트가 공유하는 작은 재생 시나리오입니다."""

import subprocess
from datetime import date
from pathlib import Path

import yaml

from benchmarks.cassette.store import FileCassette, Reply, key_of
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.preflight import Workspace
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from tests.paths import DATASETS, ROOT

EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "live-prompt.yaml"
ON = date(2026, 9, 10)
SETTINGS = load_settings(DEFAULT_SETTINGS)


def experiment(**overrides: object) -> Experiment:
    overrides.setdefault("kind", "probe")
    return Experiment.model_validate(
        dict(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))) | overrides
    )


def workspace(tmp_path: Path, *, with_cassette: bool = True) -> Workspace:
    repo = tmp_path / "repo"
    _git("init", "-q", str(repo))
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=repo)
    cassettes = tmp_path / "cassettes"
    if with_cassette:
        FileCassette(cassettes).save(key_of("POST", "/v1/responses", b"x"), Reply(200, {}, b"{}"))
    return Workspace(
        repo=repo,
        datasets=DATASETS,
        cassettes=cassettes,
        results=tmp_path / "results",
        definitions=EXAMPLE.parent,
    )


def _git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(  # noqa: S603, S607
        ["git", *args],
        check=True,
        cwd=cwd,
        env={
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
            "PATH": "/usr/bin:/bin",
        },
    )
