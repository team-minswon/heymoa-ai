"""실험 하나를 끝까지 돌립니다.

손으로 만든 응답이라 케이스는 파싱에서 터집니다. 여기서 보는 것은 **터져도 흐름이 끝까지
가는가** 와 **같은 입력이 같은 기록을 남기는가** 입니다. 실패를 안 세면 열 건 중 셋이 터진
실험과 세 건만 돌린 실험이 파일에서 똑같아 보입니다.
"""

import asyncio
import json
import subprocess
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
import yaml

from benchmarks.cassette.store import FileCassette, Reply, key_of
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.execute import Outcome, run_experiment
from benchmarks.experiment.preflight import NotReadyError, Workspace
from heymoa.infrastructure.policies.loading import Policies, load_policies
from tests.paths import DATASETS, ROOT

EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "analysis-prompt.yaml"
ON = date(2026, 9, 10)


def _policies() -> Policies:
    """재시도와 대기를 없앤 정책입니다.

    카세트에 없는 키라 케이스가 전부 터지는데, 배포값은 한 번 더 부르고 기다립니다. 여기서
    보려는 것은 흐름이지 실패 정책이 아니라 그 대기를 뺍니다.
    """
    policy = load_policies()
    analysis = policy.analysis.model_validate(
        policy.analysis.model_dump()
        | {"limits": policy.analysis.limits.model_dump() | {"retry": 0}}
    )
    return replace(policy, analysis=analysis)


def _experiment(**overrides: object) -> Experiment:
    """탐색으로 돌립니다. 비교의 판정 기준은 여기서 다루지 않습니다."""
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


def _workspace(tmp_path: Path, *, with_cassette: bool = True) -> Workspace:
    repo = tmp_path / "repo"
    _git("init", "-q", str(repo))
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=repo)
    cassettes = tmp_path / "cassettes"
    if with_cassette:
        FileCassette(cassettes).save(key_of("POST", "/v1/responses", b"x"), Reply(200, {}, b"{}"))
    return Workspace(
        repo=repo, datasets=DATASETS, cassettes=cassettes, results=tmp_path / "results"
    )


@pytest.fixture(scope="module")
def outcome(tmp_path_factory: pytest.TempPathFactory) -> Outcome:
    """한 번 돌린 결과를 나눠 씁니다. 실험 하나를 세우는 데 그래프 조립이 붙어서, 테스트마다
    다시 돌리면 단위 테스트가 분 단위가 됩니다. 읽기만 하므로 서로 안 섞입니다."""
    tmp_path = tmp_path_factory.mktemp("once")
    return asyncio.run(
        run_experiment(_experiment(), _workspace(tmp_path), on=ON, policies=_policies())
    )


def test_케이스가_터져도_끝까지_간다(outcome: Outcome) -> None:
    assert outcome.record.finished_at is not None


def test_조건마다_케이스를_돈다(outcome: Outcome) -> None:
    assert len(outcome.directory.rows()) == outcome.record.expected


def test_실패를_센다(outcome: Outcome) -> None:
    assert outcome.record.failed == outcome.record.expected


def test_실패한_실험은_통과가_아니다(outcome: Outcome) -> None:
    assert not outcome.record.ok


def test_정의를_스냅숏으로_남긴다(outcome: Outcome) -> None:
    saved = yaml.safe_load(
        (outcome.directory.folder / "definition.yaml").read_text(encoding="utf-8")
    )
    assert saved["name"] == "analysis-prompt"


def test_실행_조건을_기록에_남긴다(outcome: Outcome) -> None:
    saved = json.loads((outcome.directory.folder / "manifest.json").read_text(encoding="utf-8"))
    assert saved["policy_hash"]


def test_조건마다_다른_정책_지문을_남긴다(outcome: Outcome) -> None:
    hashes = outcome.record.policy_hashes
    assert hashes["baseline"] != hashes["candidate"]


async def test_덮어쓴_조건은_기준선과_다른_요청을_보낸다(outcome: Outcome, tmp_path: Path) -> None:
    """덮어쓰기를 뺀 같은 실험보다 재생할 응답이 없던 요청 키가 많아야 후보가 바뀐 정책으로 돈 것입니다."""
    unchanged = _experiment(conditions=[{"name": "baseline"}, {"name": "candidate"}])
    same = await run_experiment(unchanged, _workspace(tmp_path), on=ON, policies=_policies())
    assert outcome.record.cassette_misses > same.record.cassette_misses


async def test_프롬프트만_덮어쓴_조건도_기준선과_다른_지문을_남긴다(tmp_path: Path) -> None:
    experiment = _experiment(
        conditions=[
            {"name": "baseline"},
            {"name": "candidate", "overrides": {"prompt_fallbacks.analysis/overview": "다른 지시"}},
        ]
    )
    run = await run_experiment(experiment, _workspace(tmp_path), on=ON, policies=_policies())
    hashes = run.record.prompt_hashes
    assert hashes["baseline"] != hashes["candidate"]


async def test_같은_입력이_같은_기록을_남긴다(tmp_path: Path) -> None:
    once = await run_experiment(
        _experiment(), _workspace(tmp_path / "a"), on=ON, policies=_policies()
    )
    twice = await run_experiment(
        _experiment(), _workspace(tmp_path / "b"), on=ON, policies=_policies()
    )
    assert once.directory.rows() == twice.directory.rows()


async def test_카세트가_없으면_안_뜬다(tmp_path: Path) -> None:
    with pytest.raises(NotReadyError, match="카세트"):
        await run_experiment(
            _experiment(), _workspace(tmp_path, with_cassette=False), on=ON, policies=_policies()
        )
