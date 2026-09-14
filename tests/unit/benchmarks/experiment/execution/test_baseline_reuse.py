"""기준선을 한 번 돌리고, 조건 하나만 돌리는 비교가 그 결과를 가리켜 보고서까지 가는지 봅니다."""

import asyncio

import pytest

from benchmarks.cli import main
from benchmarks.experiment.runner import Outcome, run_experiment
from tests.paths import DATASETS
from tests.unit.benchmarks.experiment.execution.scenario import ON, SETTINGS, experiment, workspace


@pytest.fixture(scope="module")
def reused(tmp_path_factory: pytest.TempPathFactory) -> Outcome:
    """같은 결과 자리에 기준선을 한 번 돌려 두고, 그것을 가리키는 후보를 돌립니다."""
    tmp_path = tmp_path_factory.mktemp("reused")
    work = workspace(tmp_path)
    baseline = asyncio.run(
        run_experiment(
            experiment(kind="baseline", conditions=[{"name": "baseline"}], max_cases=1),
            work,
            on=ON,
            settings=SETTINGS,
        )
    )
    reference = {
        "lane": "live",
        "run": baseline.directory.folder.name,
        "code_rev": baseline.record.code_rev,
    }
    candidate = experiment(
        kind="comparison",
        conditions=[{"name": "candidate", "overrides": {"live.context.effort": "low"}}],
        baseline=reference,
        max_cases=1,
    )
    return asyncio.run(run_experiment(candidate, work, on=ON, settings=SETTINGS))


def test_기준선을_가리킨_비교는_기준선_조건을_부르지_않는다(reused: Outcome) -> None:
    assert {row["condition"] for row in reused.directory.rows()} == {"candidate"}


def test_기준선을_가리킨_비교도_보고서가_나온다(reused: Outcome) -> None:
    folder = reused.directory.folder
    code = main(
        ["report", str(folder), "--results", str(folder.parent), "--datasets", str(DATASETS)]
    )
    assert code == 0
