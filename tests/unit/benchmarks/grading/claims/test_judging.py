"""채점이 주장 단위 판정을 불러 `claims.jsonl` 에 남기는지 봅니다. 판정자는 도구 호출 대역입니다."""

import hashlib
import json
from pathlib import Path
from typing import Any

from benchmarks.cassette.calls import ReplayedCalls
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.grading.claims.model_io.rendering import lane_prompt_texts
from benchmarks.grading.claims.sampling import ClaimSampling
from benchmarks.grading.claims.templates import ClaimPromptSnapshot
from benchmarks.grading.grades import ClaimLog, ClaimRecord
from benchmarks.grading.run import grade_folder
from tests.paths import DATASETS
from tests.unit.benchmarks.gateway import ToolRouteGateway
from tests.unit.benchmarks.grading.claims.fixtures.judged import (
    SETTINGS,
    grade_recorded,
    reference_answers,
    summary_folder,
    tiny_datasets,
)
from tests.unit.benchmarks.grading.recorded import recorded_folder
from tests.unit.benchmarks.meeting.checks.rows import ACTION, DECISION, relation, row

MEETING = "synthetic-meeting-proposal-cases-22"


def _records(folder: Path, task: str, role: str = "candidate") -> list[ClaimRecord]:
    return [each for each in ClaimLog(folder).read() if (each.task, each.role) == (task, role)]


async def _grade_summary(
    tmp_path: Path, *, sentences: bool = True
) -> tuple[Path, ToolRouteGateway]:
    datasets = tiny_datasets(tmp_path)
    folder = summary_folder(tmp_path, sentences=sentences)
    gateway = ToolRouteGateway(reference_answers(candidate=sentences))
    await grade_recorded(tmp_path, folder, datasets, gateway)
    return folder, gateway


async def _grade_relation(
    tmp_path: Path, recorded: dict[str, Any]
) -> tuple[Path, ToolRouteGateway]:
    folder = recorded_folder(tmp_path, "meeting_relation", MEETING, [row([recorded])])
    answer: dict[str, object] = {
        "reason": "[1]·[2] 에서 확인합니다",
        "status": "판정함",
        "label": "타당함",
        "confirmed_kind": None,
        "judgment_fit": "맞음",
        "conditions_fit": None,
        "evidence_numbers": [1, 2],
    }
    gateway = ToolRouteGateway(
        {
            "Judgment": [{"grade": 5, "fix_tag": "없음", "reason": "그대로 씁니다"}],
            "RelationValidity": [answer],
        }
    )
    await grade_recorded(tmp_path, folder, DATASETS, gateway)
    return folder, gateway


async def test_요약_주장마다_라벨_판정을_남긴다(tmp_path: Path) -> None:
    folder, _ = await _grade_summary(tmp_path)
    assert [
        (each.outcome, each.output and each.output["label"]) for each in _records(folder, "label")
    ] == [("판정함", "인용이 뒷받침함")]


async def test_인용한_발화가_있는_요약_주장은_인용이_있다고_남긴다(tmp_path: Path) -> None:
    folder, _ = await _grade_summary(tmp_path)
    assert [each.cited for each in _records(folder, "label")] == [True]


async def test_전사가_뒷받침하는_기준_주장만_포함_판정을_받는다(tmp_path: Path) -> None:
    folder, _ = await _grade_summary(tmp_path)
    assert len(_records(folder, "coverage", "reference")) == 1


async def test_누적_명제가_회수한_기준_근거를_인용_여부와_따로_남긴다(tmp_path: Path) -> None:
    folder, _ = await _grade_summary(tmp_path)
    (coverage,) = _records(folder, "coverage", "reference")
    assert (coverage.cited, coverage.recovered_by_proposal) == (None, True)


async def test_빈_요약은_판정자를_부르지_않고_빠짐으로_남긴다(tmp_path: Path) -> None:
    folder, gateway = await _grade_summary(tmp_path, sentences=False)
    (coverage,) = _records(folder, "coverage", "reference")
    assert (coverage.output and coverage.output["label"], gateway.calls["ClaimCoverage"]) == (
        "빠짐",
        0,
    )


async def test_기준_요약이_없는_데이터셋은_계산_불가로_남긴다(tmp_path: Path) -> None:
    result: dict[str, Any] = {"headline": None, "decisions": [], "sections": []}
    folder = recorded_folder(tmp_path, "meeting_summary", MEETING, [row([], summary_result=result)])
    await grade_recorded(tmp_path, folder, DATASETS, ToolRouteGateway(reference_answers()))
    assert [each.outcome for each in _records(folder, "coverage", "reference")] == ["계산 불가"]


async def test_녹음에서_다시_채점하면_같은_주장_판정이_나온다(tmp_path: Path) -> None:
    folder, _ = await _grade_summary(tmp_path)
    recorded = ClaimLog(folder).read()
    await grade_folder(
        folder, tmp_path / "datasets", settings=SETTINGS, budget=None, calls=ReplayedCalls()
    )
    assert ClaimLog(folder).read() == recorded


async def _grade_summary_only(tmp_path: Path) -> tuple[Path, ToolRouteGateway]:
    datasets = tiny_datasets(tmp_path)
    folder = summary_folder(tmp_path)
    gateway = ToolRouteGateway(reference_answers())
    await grade_recorded(tmp_path, folder, datasets, gateway, ClaimSampling(cases=0))
    return folder, gateway


async def test_등급만_채점하면_주장_판정자를_부르지_않는다(tmp_path: Path) -> None:
    _, gateway = await _grade_summary_only(tmp_path)
    assert gateway.calls["ClaimDecomposition"] == 0


async def test_등급만_채점해도_등급은_판정한다(tmp_path: Path) -> None:
    _, gateway = await _grade_summary_only(tmp_path)
    assert gateway.calls["Judgment"] == 1


async def test_건너뛴_주장_판정은_결측이_아니라_건너뜀으로_요약에_남는다(tmp_path: Path) -> None:
    folder, _ = await _grade_summary_only(tmp_path)
    claims = json.loads((folder / "grading.json").read_text(encoding="utf-8"))["claims"]
    assert (claims["missing"], claims["skipped_cases"]) == (0, 1)


async def test_규칙_층에_걸린_관계는_판정자를_부르지_않는다(tmp_path: Path) -> None:
    _, gateway = await _grade_relation(tmp_path, relation(source=ACTION, target=DECISION))
    assert gateway.calls["RelationValidity"] == 0


async def test_규칙_층에_걸린_관계는_규칙_위반으로_남긴다(tmp_path: Path) -> None:
    folder, _ = await _grade_relation(tmp_path, relation(source=ACTION, target=DECISION))
    assert [each.outcome for each in _records(folder, "relation")] == ["규칙 위반"]


async def test_규칙_층을_통과한_관계는_판정한다(tmp_path: Path) -> None:
    folder, _ = await _grade_relation(tmp_path, relation())
    assert [each.outcome for each in _records(folder, "relation")] == ["판정함"]


async def test_정의_버전이_다른_관계는_부르지_않는다(tmp_path: Path) -> None:
    _, gateway = await _grade_relation(tmp_path, relation(definition_version=9))
    assert gateway.calls["RelationValidity"] == 0


async def test_정의_버전이_다른_관계는_입력_불충분으로_남긴다(tmp_path: Path) -> None:
    folder, _ = await _grade_relation(tmp_path, relation(definition_version=9))
    assert [each.outcome for each in _records(folder, "relation")] == ["입력 불충분"]


async def test_manifest_에_주장_판정_프롬프트_해시를_그_lane_문장으로_남긴다(
    tmp_path: Path,
) -> None:
    folder, _ = await _grade_summary(tmp_path)
    texts = lane_prompt_texts(ClaimPromptSnapshot.load(), Workflow.MEETING_SUMMARY)
    expected = hashlib.sha256(texts["label"].encode()).hexdigest()
    assert ExperimentRecord.read(folder).claim_prompt_hashes["label"] == expected


async def test_manifest_에_관계_종류_설명의_해시를_남긴다(tmp_path: Path) -> None:
    folder, _ = await _grade_summary(tmp_path)
    assert "relation-kinds-project" in ExperimentRecord.read(folder).claim_prompt_hashes


async def test_manifest_에_주장_판정자_모델을_남긴다(tmp_path: Path) -> None:
    folder, _ = await _grade_summary(tmp_path)
    assert ExperimentRecord.read(folder).claim_judge_model == SETTINGS.claim_judge.model
