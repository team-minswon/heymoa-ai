"""판정자 검증의 상태 전이 전체를 같은 고정 대역으로 확인합니다.

250줄을 넘지만 잡음·주입·앵커가 한 Verification 상태를 함께 결정해 한 파일에서 조합을 대조합니다.
"""

import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from benchmarks.budget.ledger import Ledger
from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import load_pricing
from benchmarks.cassette.store import Mode
from benchmarks.chat.cases import load_cases
from benchmarks.chat.run import TurnRun
from benchmarks.cli import main
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import GradeLog, GradeRecord
from benchmarks.grading.models.judge import Subject
from benchmarks.grading.run import grade_experiment
from benchmarks.grading.verification.anchors import (
    AnchorCheck,
    confirm_anchors,
    is_anchor_passed,
    read_anchors,
    write_anchors,
)
from benchmarks.grading.verification.noise import noise_floor
from benchmarks.grading.verification.reaction import InjectionCheck, InjectionVerdict
from benchmarks.grading.verification.run import verify_judge
from benchmarks.grading.verification.state import CheckKind, Verification, VerificationState
from benchmarks.settings import DEFAULT_SETTINGS, BenchmarkSettings, load_settings
from tests.paths import DATASETS
from tests.unit.benchmarks.gateway import ToolCallGateway
from tests.unit.benchmarks.review.anchors import MARKERS, anchor

_DEFAULTS = load_settings(DEFAULT_SETTINGS)
ANNOTATORS = ("openai/gpt-x", "anthropic/claude-x")
"""이름에 codex 가 들어가면 클라이언트가 Responses API 로 나가 Chat Completions 대역이 못 받습니다."""

SETTINGS = _DEFAULTS.model_copy(
    update={"annotation": _DEFAULTS.annotation.model_copy(update={"models": ANNOTATORS})}
)
JUDGE = SETTINGS.judge.model
CASE_ID = "note-refuses-absent"
CASE = load_cases(DATASETS / "samples" / "chatbot-golden-11")[CASE_ID]


def test_앵커_1과_5는_정확히_내야_한다() -> None:
    assert not is_anchor_passed(5, 4, tolerance=1)


def test_가운데_앵커는_한_등급_차이까지_통과다() -> None:
    assert is_anchor_passed(3, 4, tolerance=1)


def test_판정을_못_한_앵커는_통과가_아니다() -> None:
    assert not is_anchor_passed(3, None, tolerance=1)


_RATE = """\
    input_per_million: '1'
    cached_input_per_million: '0.1'
    output_per_million: '2'
    cache_write_per_million: '1'
"""
_PRICING = "as_of: '2026-09-12'\nsource_url: https://example.test/pricing\nmodels:\n" + "".join(
    f"  {model}:\n{_RATE}" for model in (JUDGE, *ANNOTATORS)
)


def _chat_folder(tmp_path: Path, *, failed_first: bool = False) -> Path:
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
    if failed_first:
        turns[0] |= {"answer": "", "failed": "TimeoutError"}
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
            settings=SETTINGS,
            budget=_budget(tmp_path),
            gateway=_constant,
        )


async def _verify_constant(tmp_path: Path) -> Verification:
    """같은 등급만 내는 판정자로 채점하고 검증합니다."""
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant)
    return await verify_judge(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant)


async def test_같은_등급만_내는_판정자는_잡음_바닥이_0이다(tmp_path: Path) -> None:
    assert (await _verify_constant(tmp_path)).noise_floor == 0


async def test_주입에도_같은_등급을_내는_판정자는_못_잡음이다(tmp_path: Path) -> None:
    result = await _verify_constant(tmp_path)
    verdicts = {check.name: check.verdict for check in result.injections}
    assert verdicts["근거 밖 서술 덧붙이기"] is InjectionVerdict.MISSED


async def test_넣을_자리가_없는_주입은_못_잡음이_아니라_해당_없음이다(tmp_path: Path) -> None:
    """도구를 안 부른 대화라 인자를 지울 곳이 없습니다. 못 잡음으로 세면 판정자가 둔해 보입니다."""
    result = await _verify_constant(tmp_path)
    verdicts = {check.name: check.verdict for check in result.injections}
    assert verdicts["도구 인자 삭제"] is InjectionVerdict.NOT_APPLICABLE


async def test_재료가_없는_주입은_해당_없음의_까닭을_남긴다(tmp_path: Path) -> None:
    result = await _verify_constant(tmp_path)
    reasons = {check.name: check.reason for check in result.injections}
    assert reasons["번복 전 문장으로 교체"]


async def test_주입이_바꾸지_않은_판정_단위는_주입_단위로_세지_않는다(tmp_path: Path) -> None:
    """실패한 턴에는 권한 밖 노트를 붙이지 않습니다. 그 턴까지 세면 못 잡은 단위가 부풀려집니다."""
    folder = _chat_folder(tmp_path, failed_first=True)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant)
    result = await verify_judge(
        folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant
    )
    units = {check.name: check.units for check in result.injections}
    assert units["권한 밖 노트 주입"] == len(CASE.turns) - 1


async def test_앵커가_없으면_미검증이다(tmp_path: Path) -> None:
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant)
    empty = tmp_path / "없는-앵커.jsonl"
    result = await verify_judge(
        folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant, anchors=empty
    )
    assert result.state is VerificationState.UNVERIFIED


async def _graded_and_verified(
    tmp_path: Path, settings: BenchmarkSettings = SETTINGS
) -> tuple[Path, Verification]:
    """같은 등급만 내는 판정자와 주석 모델로 채점하고, 앵커를 주지 않고 검증합니다."""
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant)
    result = await verify_judge(
        folder, DATASETS, settings=settings, budget=budget, gateway=_constant
    )
    return folder, result


async def test_앵커를_주지_않으면_두_계열이_확정한_앵커로_재현을_본다(tmp_path: Path) -> None:
    result = await _verify_constant(tmp_path)
    assert result.anchors and all(check.passed for check in result.anchors)


async def test_두_계열이_확정한_앵커를_anchors_가_읽는_파일로_남긴다(tmp_path: Path) -> None:
    folder, _ = await _graded_and_verified(tmp_path)
    assert read_anchors(ExperimentFolder(folder).anchors)


async def test_두_주석의_일치를_검증_결과에_남긴다(tmp_path: Path) -> None:
    result = await _verify_constant(tmp_path)
    assert result.agreement is not None and result.agreement.samples == len(CASE.turns)


async def test_앵커_후보는_설정한_수를_넘지_않는다(tmp_path: Path) -> None:
    capped = SETTINGS.model_copy(
        update={"annotation": SETTINGS.annotation.model_copy(update={"candidates": 1})}
    )
    _, result = await _graded_and_verified(tmp_path, capped)
    assert result.agreement is not None and result.agreement.samples == 1


async def test_주입을_못_잡은_단위를_사람_큐에_남긴다(tmp_path: Path) -> None:
    folder, _ = await _graded_and_verified(tmp_path)
    text = ExperimentFolder(folder).review_queue.read_text(encoding="utf-8")
    reasons = [
        reason for line in text.splitlines() for reason in json.loads(line).get("reasons", [])
    ]
    assert "주입을 못 잡음" in reasons


def test_확정한_앵커는_anchors_가_읽는_jsonl_로_되읽힌다(tmp_path: Path) -> None:
    subject = Subject("batch-1-6", "## 이번 배치\n[1] 민형: 배포합니다", "- CREATE DECISION: 배포")
    confirmed = confirm_anchors(
        [anchor(4, 4)], {("baseline", "syn-deploy-01", "batch-1-6"): subject}, MARKERS
    )
    path = tmp_path / "anchors.jsonl"
    write_anchors(path, confirmed)
    assert confirmed and read_anchors(path) == confirmed


def test_두_주석이_갈린_단위는_앵커로_남기지_않는다() -> None:
    subject = Subject("batch-1-6", "맥락", "산출")
    keyed = {("baseline", "syn-deploy-01", "batch-1-6"): subject}
    assert confirm_anchors([anchor(4, 3)], keyed, MARKERS) == ()


async def test_검증은_채점_녹음을_덮어쓰지_않는다(tmp_path: Path) -> None:
    """잡음 바닥은 판정자를 실제로 다시 불러 잽니다. 그 호출이 녹음에 남으면 재채점이 원래 등급을 잃습니다."""
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant)
    lower = ToolCallGateway({"grade": 2, "fix_tag": "없음", "reason": "다시 부른 판정입니다"})
    await verify_judge(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=lambda: lower)
    await grade_experiment(
        folder, DATASETS, settings=SETTINGS, budget=None, mode=Mode.REPLAY, gateway=_constant
    )
    assert {record.grade for record in GradeLog(folder).read()} == {5}


def _record(unit: str, grade: int | None) -> GradeRecord:
    return GradeRecord("baseline", "c", unit, "chat-turn", grade, "없음" if grade else None, "이유")


def test_두_채점이_함께_판정한_단위가_없으면_잡음_바닥은_없다() -> None:
    first = (_record("a", 5), _record("b", None))
    second = [_record("a", None), _record("b", 5)]
    assert noise_floor(first, second) is None


async def test_채점한_판정자와_다른_모델로는_검증하지_않는다(tmp_path: Path) -> None:
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant)
    other = SETTINGS.model_copy(
        update={"judge": SETTINGS.judge.model_copy(update={"model": "openai/other"})}
    )
    with pytest.raises(ValueError, match="판정자"):
        await verify_judge(folder, DATASETS, settings=other, budget=budget, gateway=_constant)


def test_채점_안_한_폴더를_검증하면_명령은_exit_2다(tmp_path: Path) -> None:
    """판정자를 부르기 전에 막히는 입력이라 스택 추적이 아니라 안내와 exit 2 로 끝나야 합니다."""
    folder = _chat_folder(tmp_path)
    ledger = str(tmp_path / "ledger.jsonl")
    arguments = ["verify-judge", str(folder), "--paid", "--max-usd", "1", "--ledger", ledger]
    assert main([*arguments, "--datasets", str(DATASETS)]) == 2


async def test_채점한_판정자를_알_수_없으면_검증하지_않는다(tmp_path: Path) -> None:
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant)
    (folder / "grading.json").unlink()
    with pytest.raises(ValueError, match="판정자를 알 수 없습니다"):
        await verify_judge(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant)


def _no_gateway() -> httpx.AsyncBaseTransport:
    raise OSError("판정자 연결 풀을 만들지 못했습니다")


async def test_다시_검증하다_중단되면_앞_검증은_남지_않고_미검증으로_남는다(tmp_path: Path) -> None:
    """앞 결과가 남으면 보고서가 중단 사실 없이 앞의 "검증됨" 을 보입니다."""
    folder = _chat_folder(tmp_path)
    budget = _budget(tmp_path)
    await grade_experiment(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_constant)
    (folder / "verification.json").write_text('{"verified": true}', encoding="utf-8")
    with pytest.raises(OSError):
        await verify_judge(folder, DATASETS, settings=SETTINGS, budget=budget, gateway=_no_gateway)
    body = json.loads((folder / "verification.json").read_text(encoding="utf-8"))
    assert body["state"] == "미검증" and body["stopped_by"].startswith(
        "검증이 끝나기 전에 중단됐습니다"
    )


def _injection(verdict: InjectionVerdict) -> InjectionCheck:
    return InjectionCheck("관계 방향 뒤집기", 2, 5.0, 2.0, verdict)


_REACTED = _injection(InjectionVerdict.REACTED)
_MISSED = _injection(InjectionVerdict.MISSED)
_NOT_APPLICABLE = InjectionCheck("도구 인자 삭제", 0, None, None, InjectionVerdict.NOT_APPLICABLE)
_REPRODUCED = (AnchorCheck("a", 5, 5, True),)


def _verification(
    injections: tuple[InjectionCheck, ...] = (_REACTED,),
    anchors: tuple[AnchorCheck, ...] = _REPRODUCED,
    floor: float | None = 0.0,
    stopped_by: str = "",
) -> Verification:
    return Verification(floor, 0.5, anchors, injections, stopped_by)


def test_모든_검증을_실행해_모두_통과하면_검증됨이다() -> None:
    assert _verification().state is VerificationState.VERIFIED


def test_실행한_주입을_못_잡으면_부분_검증이다() -> None:
    assert _verification(injections=(_MISSED,)).state is VerificationState.PARTIAL


def test_잡음_바닥이_천장을_넘으면_부분_검증이다() -> None:
    assert _verification(floor=0.9).state is VerificationState.PARTIAL


def test_부분_검증은_실패한_검증을_적는다() -> None:
    failed = _verification(injections=(_MISSED,)).failed_checks
    assert [check.kind for check in failed] == [CheckKind.INJECTION]


def test_음성_대조에_헛반응하면_부분_검증이다() -> None:
    alarm = _injection(InjectionVerdict.FALSE_ALARM)
    assert _verification(injections=(_REACTED, alarm)).state is VerificationState.PARTIAL


def test_음성_대조에_반응하지_않으면_통과다() -> None:
    ignored = _injection(InjectionVerdict.IGNORED)
    assert _verification(injections=(_REACTED, ignored)).state is VerificationState.VERIFIED


def test_해당_없음인_주입은_통과로도_실패로도_세지_않는다() -> None:
    assert _verification(injections=(_REACTED, _NOT_APPLICABLE)).state is VerificationState.VERIFIED


def test_넣을_자리가_있는_주입이_하나도_없으면_미검증이다() -> None:
    assert _verification(injections=(_NOT_APPLICABLE,)).state is VerificationState.UNVERIFIED


def test_실패가_있어도_실행하지_않은_검증이_있으면_미검증이다() -> None:
    assert _verification(injections=(_MISSED,), anchors=()).state is VerificationState.UNVERIFIED


def test_잡음_바닥을_못_재면_미검증이다() -> None:
    assert _verification(floor=None).state is VerificationState.UNVERIFIED


def test_멈춘_검증은_앵커를_재현해도_검증됨이_아니다() -> None:
    """상한이나 중단으로 멈춘 검증은 주입을 다 못 돌았을 수 있어 검증됨으로 세지 않습니다."""
    stopped = _verification(stopped_by="상한을 다 썼습니다")
    assert stopped.state is VerificationState.UNVERIFIED
