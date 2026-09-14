import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from benchmarks.cassette.store import Mode
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.preflight import (
    NotReadyError,
    PaidRun,
    Workspace,
    problems_of,
    require_ready,
)
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import DATASETS, ROOT

EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "analysis-prompt.yaml"


def _experiment(**overrides: object) -> Experiment:
    """기본을 탐색으로 둡니다. 비교는 조건 덮어쓰기가 아직 안 붙어 따로 막힙니다."""
    overrides.setdefault("kind", "probe")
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


def _with_cassette(tmp_path: Path) -> Path:
    folder = tmp_path / "cassettes"
    folder.mkdir(parents=True)
    (folder / "k.json").write_text("{}", encoding="utf-8")
    return folder


def test_카세트가_있으면_걸리는_것이_없다(tmp_path: Path) -> None:
    experiment = _experiment()
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace) == ()


def test_재생인데_카세트가_없으면_막는다(tmp_path: Path) -> None:
    with pytest.raises(NotReadyError, match="카세트"):
        require_ready(_experiment(), _workspace(tmp_path))


def test_없는_데이터셋은_막는다(tmp_path: Path) -> None:
    experiment = _experiment(dataset="없는-데이터셋")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="데이터셋 카드"):
        require_ready(experiment, workspace)


def test_미커밋_변경이_있으면_막는다(tmp_path: Path) -> None:
    experiment = _experiment()
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    (workspace.repo / "새파일").write_text("x", encoding="utf-8")
    with pytest.raises(NotReadyError, match="미커밋"):
        require_ready(experiment, workspace)


def test_검색이_걸린_실험은_아직_막는다(tmp_path: Path) -> None:
    experiment = _experiment(needs_index=True)
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="벡터도 실물 인덱스도"):
        require_ready(experiment, workspace)


def _comparison_with(overrides: dict[str, object]) -> Experiment:
    return _experiment(
        kind="comparison",
        conditions=[{"name": "baseline"}, {"name": "candidate", "overrides": overrides}],
    )


def test_유효한_덮어쓰기가_있는_비교는_돈다(tmp_path: Path) -> None:
    experiment = _experiment(kind="comparison")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace) == ()


def test_정책에_없는_덮어쓰기_경로는_막는다(tmp_path: Path) -> None:
    experiment = _comparison_with({"analysis.sections.overview.effortt": "low"})
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="effortt"):
        require_ready(experiment, workspace)


def test_정책_검증을_못_넘는_덮어쓰기는_막는다(tmp_path: Path) -> None:
    experiment = _comparison_with({"analysis.sections.overview.effort": "huge"})
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="검증"):
        require_ready(experiment, workspace)


def test_탐색은_덮어쓰기가_있어도_돈다(tmp_path: Path) -> None:
    experiment = _experiment(kind="probe")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace) == ()


def _paid(tmp_path: Path, model: str = "openai/gpt-5.6-luna") -> PaidRun:
    pricing = tmp_path / "pricing.yaml"
    pricing.write_text(
        "as_of: '2026-09-12'\n"
        "source_url: https://example.test/pricing\n"
        "models:\n"
        f"  {model}:\n"
        "    input_per_million: '1'\n"
        "    cached_input_per_million: '0.1'\n"
        "    output_per_million: '2'\n"
        "    cache_write_per_million: '1'\n",
        encoding="utf-8",
    )
    return PaidRun(pricing=pricing, ledger=tmp_path / "ledger.jsonl")


def test_승인_없이_녹음은_막는다(tmp_path: Path) -> None:
    experiment = _experiment(mode=Mode.RECORD, max_usd="1")
    with pytest.raises(NotReadyError, match="--paid"):
        require_ready(experiment, _workspace(tmp_path))


def test_승인_없이_실황도_막는다(tmp_path: Path) -> None:
    experiment = _experiment(mode=Mode.LIVE, max_usd="1")
    with pytest.raises(NotReadyError, match="--paid"):
        require_ready(experiment, _workspace(tmp_path))


def test_상한_없는_유료_실행은_막는다(tmp_path: Path) -> None:
    workspace = replace(_workspace(tmp_path), paid=_paid(tmp_path))
    with pytest.raises(NotReadyError, match="max_usd"):
        require_ready(_experiment(mode=Mode.RECORD), workspace)


def test_단가_스냅숏이_없으면_막는다(tmp_path: Path) -> None:
    paid = PaidRun(pricing=tmp_path / "없는.yaml", ledger=tmp_path / "ledger.jsonl")
    workspace = replace(_workspace(tmp_path), paid=paid)
    with pytest.raises(NotReadyError, match="단가 스냅숏이 없습니다"):
        require_ready(_experiment(mode=Mode.RECORD, max_usd="1"), workspace)


def test_단가표에_없는_모델은_막는다(tmp_path: Path) -> None:
    workspace = replace(_workspace(tmp_path), paid=_paid(tmp_path, model="다른/모델"))
    with pytest.raises(NotReadyError, match="단가표에 없는 모델"):
        require_ready(_experiment(mode=Mode.RECORD, max_usd="1"), workspace)


def test_승인과_상한과_단가가_있으면_녹음이_뜬다(tmp_path: Path) -> None:
    workspace = replace(_workspace(tmp_path), paid=_paid(tmp_path))
    assert problems_of(_experiment(mode=Mode.RECORD, max_usd="1"), workspace) == ()


def test_재생은_승인이_없어도_뜬다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(_experiment(), workspace) == ()


def test_탐색_실험의_틀린_덮어쓰기도_막는다(tmp_path: Path) -> None:
    experiment = _experiment(
        conditions=[
            {"name": "baseline"},
            {"name": "candidate", "overrides": {"analysis.sections.overview.effortt": "low"}},
        ]
    )
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="effortt"):
        require_ready(experiment, workspace)


def test_조건마다_걸린_덮어쓰기를_전부_보고한다(tmp_path: Path) -> None:
    typo = {"analysis.sections.overview.effortt": "low"}
    experiment = _experiment(
        conditions=[{"name": "a", "overrides": typo}, {"name": "b", "overrides": typo}]
    )
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert len(problems_of(experiment, workspace)) == 2


def test_주입한_정책에만_있는_프롬프트의_덮어쓰기는_막지_않는다(tmp_path: Path) -> None:
    deployed = load_policies()
    custom = replace(
        deployed, prompt_fallbacks={**deployed.prompt_fallbacks, "analysis/custom": "지시"}
    )
    experiment = _experiment(
        conditions=[
            {"name": "baseline"},
            {"name": "candidate", "overrides": {"prompt_fallbacks.analysis/custom": "다른 지시"}},
        ]
    )
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace, custom) == ()


def test_전사가_없는_데이터셋은_막는다(tmp_path: Path) -> None:
    datasets = tmp_path / "datasets"
    (datasets / "cards").mkdir(parents=True)
    shutil.copy(DATASETS / "cards" / "synthetic-meetings-2.yaml", datasets / "cards")
    workspace = replace(_workspace(tmp_path, cassettes=_with_cassette(tmp_path)), datasets=datasets)
    assert any("전사가 없습니다" in problem for problem in problems_of(_experiment(), workspace))


def test_채팅_자리는_띄운다(tmp_path: Path) -> None:
    experiment = _experiment(
        workflow="chat", dataset="chatbot-golden-11", conditions=[{"name": "baseline"}]
    )
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace) == ()
