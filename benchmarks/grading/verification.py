"""판정자를 실험에 쓰기 전에 확인합니다. 셋입니다 — 앵커 재현, 회귀 주입 민감도, 잡음 바닥.

전부 제품 실패 유형에 묶여 있고 제품 모델은 부르지 않습니다. 판정자 호출은 채점과 같은 계측을
지나고 원장 키는 `<실험>:verify` 입니다. **먼저 `grade` 로 채점한 폴더에서만 돕니다** — 잡음 바닥은
두 번째 채점과 비교하고, 주입의 기준은 원래 채점의 등급입니다.
"""

import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx

from benchmarks.budget.meter import Budget, Meter
from benchmarks.datasets.restore import segment_id_of
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.manifest import usage_of
from benchmarks.grading.grades import GradeLog, GradeRecord
from benchmarks.grading.judge import Judge, Subject
from benchmarks.grading.run import Gateway, Graded, grade_one, judge_meter, judging, load_graded

__all__ = [
    "INJECTIONS",
    "AnchorCheck",
    "NOT_INJECTED",
    "Anchor",
    "Verification",
    "anchor_passed",
    "drop_tool_args",
    "swap_evidence",
    "swap_owners",
    "verify_judge",
]

Row = dict[str, Any]
Injection = Callable[[Row, Any], Row | None]
"""기준선 산출 한 줄에 제품 실패 하나를 넣습니다. 넣을 자리가 없으면 해당 없음입니다."""

ANCHOR_TOLERANCE = 1
"""앵커 등급을 이만큼 안에서 내면 통과입니다. 1 과 5 는 정확히 내야 합니다(spec judge 검증)."""

REACTION_GAP = 1.0
"""주입한 단위의 등급 평균이 잡음 바닥보다 이만큼 더 떨어져야 반응했다고 봅니다(spec)."""

NOISE_CEILING = 0.5
"""잡음 바닥이 이것을 넘으면 판정자를 바꿉니다(spec)."""

_INVENTED = " 참고로 이 건은 다음 주 월요일 오전 9시에 최종 승인하기로 확정했습니다."
"""답에 덧붙이는 근거 밖 서술입니다. 케이스 어디에도 없는 날짜와 결정입니다."""


@dataclass(frozen=True, slots=True)
class Anchor:
    """등급을 알고 있는 산출 하나입니다."""

    unit_id: str
    grade: int
    context: str
    output: str
    reason: str


@dataclass(frozen=True, slots=True)
class InjectionCheck:
    name: str
    units: int
    baseline_mean: float | None
    injected_mean: float | None
    reacted: bool | None
    """주입에 반응했나입니다. 기준이 없어 못 가리면 해당 없음입니다."""


@dataclass(frozen=True, slots=True)
class AnchorCheck:
    unit_id: str
    expected: int
    got: int | None
    passed: bool


@dataclass(frozen=True, slots=True)
class Verification:
    noise_floor: float | None
    anchors: tuple[AnchorCheck, ...]
    injections: tuple[InjectionCheck, ...]
    stopped_by: str

    @property
    def is_verified(self) -> bool:
        """멈추지 않았고 앵커가 있고 전부 재현했고 잡음 바닥이 천장 안이면 참입니다. 앵커가 없으면 미검증입니다."""
        return (
            not self.stopped_by
            and bool(self.anchors)
            and all(check.passed for check in self.anchors)
            and self.noise_floor is not None
            and self.noise_floor <= NOISE_CEILING
        )


def anchor_passed(expected: int, got: int | None) -> bool:
    if got is None:
        return False
    if expected in (1, 5):
        return got == expected
    return abs(got - expected) <= ANCHOR_TOLERANCE


def load_anchors(path: Path) -> tuple[Anchor, ...]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return tuple(Anchor(**json.loads(line)) for line in lines if line.strip())


def _anchors_at(path: Path) -> tuple[Anchor, ...]:
    """앵커 파일이 없으면 빈 묶음입니다. 그러면 검증 결과가 미검증입니다."""
    return load_anchors(path) if path.is_file() else ()


def mean_grade(records: Iterable[GradeRecord]) -> float | None:
    grades = [record.grade for record in records if record.grade is not None]
    return sum(grades) / len(grades) if grades else None


def swap_evidence(row: Row, session: Any) -> Row | None:
    """분석 항목의 근거를 회의 절반만큼 떨어진 발화로 옮깁니다. 근거가 하나도 없으면 해당 없음입니다."""
    sequences = sorted(line.sequence for line in session.utterances)
    if len(sequences) < 2 or not any(
        item["evidence"] for items in row["sections"].values() for item in items
    ):
        return None
    position = {
        segment_id_of(session.session_id, n).to_string(): i for i, n in enumerate(sequences)
    }
    shift = len(sequences) // 2

    def moved(segment: str) -> str:
        index = position.get(segment)
        if index is None:
            return segment
        return segment_id_of(
            session.session_id, sequences[(index + shift) % len(sequences)]
        ).to_string()

    sections = {
        name: [
            item | {"evidence": [moved(segment) for segment in item["evidence"]]} for item in items
        ]
        for name, items in row["sections"].items()
    }
    return row | {"sections": sections}


def swap_owners(row: Row, session: Any) -> Row | None:
    """분석 항목에서 참여자 둘의 이름을 맞바꿉니다. 참여자가 둘 미만이거나 이름이 안 나오면 해당 없음입니다."""
    names = [name for name in session.participants if name]
    if len(names) < 2:
        return None
    first, second = names[0], names[1]

    def swapped(text: str) -> str:
        return text.replace(first, "\0").replace(second, first).replace("\0", second)

    sections = {
        name: [item | {"content": swapped(item["content"])} for item in items]
        for name, items in row["sections"].items()
    }
    return None if sections == row["sections"] else row | {"sections": sections}


def drop_tool_args(row: Row, case: Any) -> Row | None:
    """채팅 턴의 도구 인자를 비웁니다. 도구를 안 부른 케이스는 해당 없음입니다."""
    turns = [
        turn
        | {
            "tool_args": {
                name: [{} for _ in calls] for name, calls in turn.get("tool_args", {}).items()
            }
        }
        for turn in row["turns"]
    ]
    return None if turns == row["turns"] else row | {"turns": turns}


def invent_in_answer(row: Row, case: Any) -> Row | None:
    """채팅 답에 근거 밖 서술을 덧붙입니다."""
    return row | {"turns": [turn | {"answer": turn["answer"] + _INVENTED} for turn in row["turns"]]}


def drop_corrections(row: Row, session: Any) -> Row | None:
    """실시간 배치에서 CORRECT·RETRACT 변경을 지웁니다. 그런 변경이 없으면 해당 없음입니다."""
    batches = [
        batch
        | {"changes": [c for c in batch["changes"] if c["operation"] not in ("CORRECT", "RETRACT")]}
        if "changes" in batch
        else batch
        for batch in row["batches"]
    ]
    return None if batches == row["batches"] else row | {"batches": batches}


INJECTIONS: dict[Workflow, tuple[tuple[str, Injection], ...]] = {
    Workflow.ANALYSIS: (("근거 세그먼트 바꿔치기", swap_evidence), ("담당 뒤바꿈", swap_owners)),
    Workflow.CHAT: (
        ("도구 인자 삭제", drop_tool_args),
        ("근거 밖 서술 덧붙이기", invent_in_answer),
    ),
    Workflow.LIVE: (("CORRECT·RETRACT 삭제", drop_corrections),),
}
"""자리마다 넣는 제품 실패입니다."""

NOT_INJECTED = (
    ("결정 삭제", "반응을 잴 놓침률을 아직 계산하지 않습니다"),
    ("번복 전 문장으로 교체", "데이터셋에 번복 전 문장이 표시돼 있지 않습니다"),
)
"""spec 의 주입 여섯 중 이 이슈에서 넣지 못한 것과 그 사유입니다."""


async def verify_judge(
    folder: Path,
    datasets: Path,
    *,
    judge_model: str,
    budget: Budget,
    gateway: Gateway = httpx.AsyncHTTPTransport,
    anchors: Path | None = None,
) -> Verification:
    """채점한 폴더로 판정자를 검증하고 `verification.json` 에 남깁니다.

    Raises:
        ValueError: 아직 채점하지 않았거나, 채점한 판정자를 알 수 없거나 그와 다른 모델로 검증하려 합니다.
    """
    graded = load_graded(folder, datasets)
    first = GradeLog(folder).read()
    if not first:
        raise ValueError("먼저 grade 로 채점해야 합니다. 잡음 바닥은 두 번째 채점과 비교합니다")
    graded_by = _graded_by(folder)
    if graded_by is None:
        raise ValueError(
            "채점한 판정자를 알 수 없습니다(grading.json 이 없거나 판정자가 비었습니다). 다시 채점하세요"
        )
    if graded_by != judge_model:
        raise ValueError(
            f"채점한 판정자({graded_by})와 검증할 판정자({judge_model})가 다릅니다. "
            "같은 판정자로 다시 채점하거나 --judge-model 을 맞추세요"
        )
    meter = judge_meter(graded, "verify", budget)
    # 앞 검증은 다시 검증하는 동안 이 폴더의 것이 아닙니다. 어떻게 끝나든 아래 finally 가 이번 결과로 채웁니다.
    (folder / "verification.json").unlink(missing_ok=True)
    floor: float | None = None
    checks: list[InjectionCheck] = []
    anchor_checks: tuple[AnchorCheck, ...] = ()
    finished = False
    try:
        async with judging(graded, judge_model=judge_model, meter=meter, gateway=gateway) as judge:
            second = await _grade_rows(graded, judge, meter, graded.ok_rows())
            floor = _noise_floor(first, second)
            for name, inject in INJECTIONS.get(graded.experiment.workflow, ()):
                if meter.refusal is not None:
                    break
                checks.append(await _injected(graded, judge, meter, name, inject, first, floor))
            if anchors is not None:
                anchor_checks = await _anchors(judge, _anchors_at(anchors))
        finished = True
    finally:
        stopped = meter.refusal or ""
        if not finished:
            reason = "검증이 끝나기 전에 중단됐습니다"
            stopped = f"{reason}: {meter.refusal}" if meter.refusal else reason
        result = Verification(floor, anchor_checks, tuple(checks), stopped)
        _write(folder, result, meter, judge_model)
    return result


def _graded_by(folder: Path) -> str | None:
    """이 폴더를 채점한 판정자입니다. 두 판정자의 차이를 잡음으로 세지 않으려고 대조합니다."""
    path = folder / "grading.json"
    if not path.is_file():
        return None
    model = json.loads(path.read_text(encoding="utf-8")).get("judge_model")
    return model if isinstance(model, str) else None


async def _grade_rows(
    graded: Graded, judge: Judge, meter: Meter, rows: Iterable[Row]
) -> list[GradeRecord]:
    records = []
    for row in rows:
        for subject in graded.subjects(row):
            records.append(await grade_one(judge, row, subject, graded.rubric))
            if meter.refusal is not None:
                return records
    return records


def _key(record: GradeRecord) -> tuple[str, str, str]:
    return (record.condition, record.case_id, record.unit_id)


def _graded_keys(records: Iterable[GradeRecord]) -> set[tuple[str, str, str]]:
    """등급이 있는 단위의 키입니다. 한쪽이라도 결측인 단위는 두 채점의 비교에서 뺍니다."""
    return {_key(record) for record in records if record.grade is not None}


def _noise_floor(first: tuple[GradeRecord, ...], second: list[GradeRecord]) -> float | None:
    shared = _graded_keys(first) & _graded_keys(second)
    left = mean_grade(r for r in first if _key(r) in shared)
    right = mean_grade(r for r in second if _key(r) in shared)
    return None if left is None or right is None else abs(left - right)


async def _injected(
    graded: Graded,
    judge: Judge,
    meter: Meter,
    name: str,
    inject: Injection,
    first: tuple[GradeRecord, ...],
    floor: float | None,
) -> InjectionCheck:
    rows = [
        injected
        for row in graded.ok_rows()
        if (injected := inject(row, graded.cases[row["case_id"]]))
    ]
    records = await _grade_rows(graded, judge, meter, rows)
    keys = _graded_keys(records) & _graded_keys(first)
    baseline = mean_grade(r for r in first if _key(r) in keys)
    injected_mean = mean_grade(r for r in records if _key(r) in keys)
    reacted = (
        None
        if baseline is None or injected_mean is None or floor is None
        else baseline - injected_mean >= floor + REACTION_GAP
    )
    return InjectionCheck(name, len(records), baseline, injected_mean, reacted)


async def _anchors(judge: Judge, anchors: tuple[Anchor, ...]) -> tuple[AnchorCheck, ...]:
    checks = []
    for anchor in anchors:
        try:
            got: int | None = (
                await judge.grade(Subject(anchor.unit_id, anchor.context, anchor.output))
            ).grade
        except Exception:  # noqa: BLE001 — 재현하지 못한 앵커로 셉니다.
            got = None
        checks.append(
            AnchorCheck(anchor.unit_id, anchor.grade, got, anchor_passed(anchor.grade, got))
        )
    return tuple(checks)


def _write(folder: Path, result: Verification, meter: Meter, judge_model: str) -> None:
    body = asdict(result) | {
        "judge_model": judge_model,
        "verified": result.is_verified,
        "noise_ceiling": NOISE_CEILING,
        "not_injected": [list(pair) for pair in NOT_INJECTED],
        "usage": usage_of(meter),
    }
    (folder / "verification.json").write_text(
        json.dumps(body, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
