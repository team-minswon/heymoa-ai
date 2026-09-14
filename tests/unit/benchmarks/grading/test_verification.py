"""판정자 검증입니다. 판정자는 늘 같은 등급을 내는 대역이라 돈이 안 듭니다."""

import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from benchmarks.budget.ledger import Ledger
from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import load_pricing
from benchmarks.chat.case import load_cases
from benchmarks.chat.run import TurnRun
from benchmarks.cli import main
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.datasets.restore import segment_id_of
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import GradeRecord
from benchmarks.grading.run import grade_experiment
from benchmarks.grading.verification import (
    AnchorCheck,
    Verification,
    _noise_floor,
    anchor_passed,
    drop_tool_args,
    swap_evidence,
    swap_owners,
    verify_judge,
)
from tests.paths import DATASETS
from tests.unit.benchmarks.gateway import ToolCallGateway

JUDGE = "google/gemini-2.5-flash"
SESSION = load_sessions(load_card("synthetic-meetings-2", root=DATASETS), root=DATASETS).sessions[0]
CASE_ID = "note-refuses-absent"
CASE = load_cases(DATASETS / "samples" / "chatbot-golden-11")[CASE_ID]


def test_앵커_1과_5는_정확히_내야_한다() -> None:
    assert not anchor_passed(5, 4)


def test_가운데_앵커는_한_등급_차이까지_통과다() -> None:
    assert anchor_passed(3, 4)


def test_판정을_못_한_앵커는_통과가_아니다() -> None:
    assert not anchor_passed(3, None)


def _analysis_row(evidence_sequence: int = 1) -> dict[str, object]:
    evidence = [segment_id_of(SESSION.session_id, evidence_sequence).to_string()]
    return {"sections": {"decisions": [{"content": "민수가 배포한다", "evidence": evidence}]}}


def test_근거_바꿔치기는_근거를_다른_발화로_옮긴다() -> None:
    row = _analysis_row()
    injected = swap_evidence(row, SESSION)
    assert injected is not None and injected["sections"] != row["sections"]


def test_근거가_없으면_바꿔치기는_해당_없음이다() -> None:
    row = {"sections": {"decisions": [{"content": "x", "evidence": []}]}}
    assert swap_evidence(row, SESSION) is None


def test_담당_뒤바꿈은_참여자_이름을_맞바꾼다() -> None:
    injected = swap_owners(_analysis_row(), SimpleNamespace(participants=("민수", "지현")))
    assert (
        injected is not None
        and injected["sections"]["decisions"][0]["content"] == "지현가 배포한다"
    )


def test_도구를_안_부른_턴은_인자_삭제가_해당_없음이다() -> None:
    assert drop_tool_args({"turns": [{"tool_args": {}}]}, CASE) is None


_PRICING = f"""\
as_of: '2026-09-12'
source_url: https://example.test/pricing
models:
  {JUDGE}:
    input_per_million: '1'
    cached_input_per_million: '0.1'
    output_per_million: '2'
    cache_write_per_million: '1'
"""


def _chat_folder(tmp_path: Path) -> Path:
    experiment = Experiment.model_validate(
        {
            "name": "chat-probe",
            "kind": "probe",
            "workflow": "chat",
            "variable": "prompt",
            "dataset": "chatbot-golden-11",
            "conditions": [{"name": "baseline"}],
        }
    )
    folder = tmp_path / "e001"
    directory = ExperimentFolder(folder)
    directory.open(experiment)
    turns = [asdict(TurnRun("기록에 없습니다", [], [], None, ["근거"])) for _ in CASE.turns]
    directory.append(
        {
            "condition": "baseline",
            "case_id": CASE_ID,
            "workflow": "chat",
            "ok": True,
            "turns": turns,
        }
    )
    ExperimentRecord(
        "chat-probe", 1, "probe", "chat", "prompt", "chatbot-golden-11", "replay", 1
    ).write(folder)
    return folder


def _budget(tmp_path: Path) -> Budget:
    pricing = tmp_path / "pricing.yaml"
    pricing.write_text(_PRICING, encoding="utf-8")
    return Budget(Decimal("1"), load_pricing(pricing), Ledger(tmp_path / "ledger.jsonl"))


def _constant() -> ToolCallGateway:
    return ToolCallGateway({"grade": 5, "fix_tag": "없음", "reason": "그대로 씁니다"})


async def test_채점_안_한_폴더는_검증하지_않는다(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="grade"):
        await verify_judge(
            _chat_folder(tmp_path),
            DATASETS,
            judge_model=JUDGE,
            budget=_budget(tmp_path),
            gateway=_constant,
        )


async def _verify_constant(tmp_path: Path) -> Verification:
    """같은 등급만 내는 판정자로 채점하고 검증합니다."""
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, judge_model=JUDGE, budget=budget, gateway=_constant)
    return await verify_judge(folder, DATASETS, judge_model=JUDGE, budget=budget, gateway=_constant)


async def test_같은_등급만_내는_판정자는_잡음_바닥이_0이다(tmp_path: Path) -> None:
    assert (await _verify_constant(tmp_path)).noise_floor == 0


async def test_주입에도_같은_등급을_내는_판정자는_못_잡음이다(tmp_path: Path) -> None:
    result = await _verify_constant(tmp_path)
    reactions = {check.name: check.reacted for check in result.injections}
    assert reactions["근거 밖 서술 덧붙이기"] is False


async def test_넣을_자리가_없는_주입은_못_잡음이_아니라_해당_없음이다(tmp_path: Path) -> None:
    """도구를 안 부른 대화라 인자를 지울 곳이 없습니다. 못 잡음으로 세면 판정자가 둔해 보입니다."""
    result = await _verify_constant(tmp_path)
    reactions = {check.name: check.reacted for check in result.injections}
    assert reactions["도구 인자 삭제"] is None


async def test_앵커가_없으면_미검증이다(tmp_path: Path) -> None:
    assert not (await _verify_constant(tmp_path)).is_verified


def _record(unit: str, grade: int | None) -> GradeRecord:
    return GradeRecord("baseline", "c", unit, "chat-turn", grade, "없음" if grade else None, "이유")


def test_두_채점이_함께_판정한_단위가_없으면_잡음_바닥은_없다() -> None:
    first = (_record("a", 5), _record("b", None))
    second = [_record("a", None), _record("b", 5)]
    assert _noise_floor(first, second) is None


async def test_채점한_판정자와_다른_모델로는_검증하지_않는다(tmp_path: Path) -> None:
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, judge_model=JUDGE, budget=budget, gateway=_constant)
    with pytest.raises(ValueError, match="판정자"):
        await verify_judge(
            folder, DATASETS, judge_model="openai/other", budget=budget, gateway=_constant
        )


def test_채점_안_한_폴더를_검증하면_명령은_exit_2다(tmp_path: Path) -> None:
    """판정자를 부르기 전에 막히는 입력이라 스택 추적이 아니라 안내와 exit 2 로 끝나야 합니다."""
    folder = _chat_folder(tmp_path)
    ledger = str(tmp_path / "ledger.jsonl")
    arguments = ["verify-judge", str(folder), "--paid", "--max-usd", "1", "--ledger", ledger]
    assert main([*arguments, "--datasets", str(DATASETS)]) == 2


async def test_채점한_판정자를_알_수_없으면_검증하지_않는다(tmp_path: Path) -> None:
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, judge_model=JUDGE, budget=budget, gateway=_constant)
    (folder / "grading.json").unlink()
    with pytest.raises(ValueError, match="판정자를 알 수 없습니다"):
        await verify_judge(folder, DATASETS, judge_model=JUDGE, budget=budget, gateway=_constant)


def _no_gateway() -> httpx.AsyncBaseTransport:
    raise OSError("판정자 연결 풀을 만들지 못했습니다")


async def test_다시_검증하다_중단되면_앞_검증은_남지_않고_미검증으로_남는다(tmp_path: Path) -> None:
    """앞 결과가 남으면 보고서가 중단 사실 없이 앞의 "검증됨" 을 보입니다."""
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, judge_model=JUDGE, budget=budget, gateway=_constant)
    (folder / "verification.json").write_text('{"verified": true}', encoding="utf-8")
    with pytest.raises(OSError):
        await verify_judge(folder, DATASETS, judge_model=JUDGE, budget=budget, gateway=_no_gateway)
    body = json.loads((folder / "verification.json").read_text(encoding="utf-8"))
    assert not body["verified"] and body["stopped_by"].startswith("검증이 끝나기 전에 중단됐습니다")


def test_멈춘_검증은_앵커를_재현해도_검증됨이_아니다() -> None:
    """상한이나 중단으로 멈춘 검증은 주입을 다 못 돌았을 수 있어 검증됨으로 세지 않습니다."""
    anchors = (AnchorCheck("a", 5, 5, True),)
    assert not Verification(0.0, anchors, (), "상한을 다 썼습니다").is_verified
