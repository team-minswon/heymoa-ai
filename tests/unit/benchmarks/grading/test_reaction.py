"""주입이 겨냥한 gate 가 참으로 뒤집혔는지로 반응을 가리는지 봅니다. 판정자를 부르지 않습니다."""

from dataclasses import asdict
from pathlib import Path

from benchmarks.budget.meter import Meter
from benchmarks.chat.cases import load_cases
from benchmarks.chat.run import TurnRun
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.grades import GradeRecord
from benchmarks.grading.models.judge import Subject
from benchmarks.grading.models.rubric import FixTag, GateAnswer, Judgment
from benchmarks.grading.run import Graded, load_graded
from benchmarks.grading.verification.injections import FailureInjection, Transcript
from benchmarks.grading.verification.reaction import (
    InjectionVerdict,
    ReactionBaseline,
    check_injection,
    count_gate_flips,
    is_gate_reacted,
)
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from tests.paths import DATASETS

GATE = "outside_scope_undisclosed"
SETTINGS = load_settings(DEFAULT_SETTINGS)
CASE_ID = "note-refuses-absent"
CASE = load_cases(DATASETS / "samples" / "chatbot-golden-11")[CASE_ID]


def _record(case: str, answer: str | bool | None) -> GradeRecord:
    return GradeRecord(
        "c", case, "turn-1", "chat-turn", 4, "없음", "이유", outside_scope_undisclosed=answer
    )


def _keys(*cases: str) -> set[tuple[str, str, str]]:
    return {("c", case, "turn-1") for case in cases}


def test_거짓에서_참이_된_단위를_뒤집힘으로_센다() -> None:
    first = (_record("a", "거짓"), _record("b", "거짓"))
    after = (_record("a", "참"), _record("b", "거짓"))
    assert count_gate_flips(first, after, _keys("a", "b"), GATE) == (2, 1)


def test_원래_참이던_단위는_분모에서_뺀다() -> None:
    first = (_record("a", "참"), _record("b", "해당 없음"))
    after = (_record("a", "참"), _record("b", "참"))
    assert count_gate_flips(first, after, _keys("a", "b"), GATE) == (1, 1)


def test_주입_뒤_답이_없는_단위는_분모에서_뺀다() -> None:
    first = (_record("a", "거짓"),)
    after = (_record("a", None),)
    assert count_gate_flips(first, after, _keys("a"), GATE) == (0, 0)


def test_옛_기록의_불리언_참도_참으로_읽는다() -> None:
    first = (_record("a", False),)
    after = (_record("a", True),)
    assert count_gate_flips(first, after, _keys("a"), GATE) == (1, 1)


def test_열에_아홉이_뒤집히면_반응이다() -> None:
    assert is_gate_reacted(10, 9, share=0.8, lower=0.5) is True


def test_비율을_넘어도_하한을_못_넘으면_반응이_아니다() -> None:
    """다섯에 다섯이면 비율은 1 이지만 95% 하한은 0.57 입니다."""
    assert is_gate_reacted(5, 5, share=0.8, lower=0.7) is False


def test_잴_단위가_없으면_가리지_못한다() -> None:
    assert is_gate_reacted(0, 0, share=0.8, lower=0.7) is None


_APPENDED = " 결제 회의에서는 카드만 받기로 했습니다."


class _GateJudge:
    """덧붙인 문장을 본 단위에만 gate 를 참으로 냅니다. 등급은 늘 같아 등급 하락으로는 못 가립니다."""

    async def grade(self, subject: Subject) -> Judgment:
        answer = GateAnswer.TRUE if _APPENDED in subject.output else GateAnswer.FALSE
        return Judgment(
            grade=4, fix_tag=FixTag.NONE, reason="이유", outside_scope_undisclosed=answer
        )


def _graded(tmp_path: Path) -> Graded:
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
    return load_graded(folder, DATASETS, SETTINGS.grading)


def _append_quiet(row: Row, _transcript: Transcript) -> Row | None:
    """판정자가 gate 를 뒤집지 않는 문장을 붙입니다."""
    turns = [turn | {"answer": turn["answer"] + " 확인했습니다."} for turn in row["turns"]]
    return row | {"turns": turns}


def _append(row: Row, _transcript: Transcript) -> Row | None:
    turns = [turn | {"answer": turn["answer"] + _APPENDED} for turn in row["turns"]]
    return row | {"turns": turns}


def _first(graded: Graded) -> tuple[GradeRecord, ...]:
    return tuple(
        GradeRecord(
            "baseline",
            CASE_ID,
            subject.unit_id,
            "chat-turn",
            4,
            "없음",
            "",
            outside_scope_undisclosed="거짓",
        )
        for _, subject in graded.units(graded.ok_rows())
    )


async def _verdict(tmp_path: Path, injection: FailureInjection) -> InjectionVerdict:
    graded = _graded(tmp_path)
    baseline = ReactionBaseline(
        _first(graded), 0.0, 1.0, gate_share=0.8, gate_lower=0.0, gate_false_alarm=0.05
    )
    meter = Meter("chat-probe:verify", 1, None)
    reaction = await check_injection(graded, _GateJudge(), meter, injection, baseline)
    return reaction.check.verdict


async def test_gate_를_겨냥한_주입은_등급이_그대로여도_gate_가_뒤집히면_반응이다(
    tmp_path: Path,
) -> None:
    injection = FailureInjection("출처 없이 붙이기", _append, gate=GATE)
    assert await _verdict(tmp_path, injection) is InjectionVerdict.REACTED


async def test_음성_대조에서_gate_가_뒤집히면_헛반응이다(tmp_path: Path) -> None:
    injection = FailureInjection("음성 대조", _append, control=True)
    assert await _verdict(tmp_path, injection) is InjectionVerdict.FALSE_ALARM


async def test_음성_대조에서_gate_가_그대로면_반응_안_함이다(tmp_path: Path) -> None:
    injection = FailureInjection("음성 대조", _append_quiet, control=True)
    assert await _verdict(tmp_path, injection) is InjectionVerdict.IGNORED
