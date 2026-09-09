import subprocess
from pathlib import Path

import pytest
import yaml

from benchmarks.cassette.store import Mode
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.preflight import NotReadyError, Workspace, problems_of, require_ready
from tests.paths import DATASETS, ROOT

EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "v001-analysis-prompt.yaml"


def _round(**overrides: object) -> Experiment:
    return Experiment.model_validate(
        dict(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))) | overrides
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


def _clean_repo(tmp_path: Path) -> Path:
    """커밋이 하나 있는 깨끗한 트리입니다. 트리 검사만 떼어 보려고 만듭니다."""
    _git("init", "-q", str(tmp_path))
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=tmp_path)
    return tmp_path


def _workspace(tmp_path: Path, *, cassettes: Path | None = None) -> Workspace:
    return Workspace(
        repo=_clean_repo(tmp_path / "repo"),
        datasets=DATASETS,
        cassettes=cassettes or (tmp_path / "cassettes"),
        results=tmp_path / "results",
    )


def _with_cassette(tmp_path: Path, name: str) -> Path:
    folder = tmp_path / "cassettes" / name
    folder.mkdir(parents=True)
    (folder / "k.json").write_text("{}", encoding="utf-8")
    return tmp_path / "cassettes"


def test_카세트가_있으면_걸리는_것이_없다(tmp_path: Path) -> None:
    experiment = _round()
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path, experiment.name))
    assert problems_of(experiment, workspace) == ()


def test_재생인데_카세트가_없으면_막는다(tmp_path: Path) -> None:
    with pytest.raises(NotReadyError, match="카세트"):
        require_ready(_round(), _workspace(tmp_path))


def test_없는_데이터셋은_막는다(tmp_path: Path) -> None:
    experiment = _round(dataset="없는-데이터셋")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path, experiment.name))
    with pytest.raises(NotReadyError, match="데이터셋 카드"):
        require_ready(experiment, workspace)


def test_미커밋_변경이_있으면_막는다(tmp_path: Path) -> None:
    experiment = _round()
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path, experiment.name))
    (workspace.repo / "새파일").write_text("x", encoding="utf-8")
    with pytest.raises(NotReadyError, match="미커밋"):
        require_ready(experiment, workspace)


def test_유료인데_상한이_없으면_막는다(tmp_path: Path) -> None:
    experiment = _round(mode=Mode.RECORD, paid={"enabled": True})
    with pytest.raises(NotReadyError, match="상한"):
        require_ready(experiment, _workspace(tmp_path))


def test_유료인데_재생이면_막는다(tmp_path: Path) -> None:
    experiment = _round(paid={"enabled": True, "max_usd": "1.00"})
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path, experiment.name))
    with pytest.raises(NotReadyError, match="나가지 않"):
        require_ready(experiment, workspace)


def test_검색이_걸린_실험은_아직_막는다(tmp_path: Path) -> None:
    experiment = _round(needs_index=True)
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path, experiment.name))
    with pytest.raises(NotReadyError, match="APP-575"):
        require_ready(experiment, workspace)
