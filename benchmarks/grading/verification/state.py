"""판정자 검증 결과를 모으고 결과 폴더의 `verification.json` 에 씁니다.

검증은 셋이고 종류마다 통과 조건이 따로입니다. 전체 상태도 셋입니다 — 모두 실행해 모두 통과하면 검증됨,
모두 실행했는데 일부가 실패하면 부분 검증, 하나라도 실행하지 않았거나 멈췄으면 미검증입니다. 검증됨이 아니면
판정자 등급 기반 지표를 채택 판단에 쓰지 않습니다.
"""

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

from benchmarks.budget.meter import Meter
from benchmarks.experiment.manifest import usage_of
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.verification.anchors import AnchorCheck
from benchmarks.grading.verification.reaction import InjectionCheck, InjectionVerdict
from benchmarks.review.agreement import Agreement

__all__ = [
    "CheckKind",
    "CheckStatus",
    "Verification",
    "VerificationState",
    "write_verification",
]


class CheckKind(StrEnum):
    NOISE_FLOOR = "잡음 바닥"
    INJECTION = "주입 반응"
    ANCHOR = "앵커 재현"


class CheckStatus(StrEnum):
    PASSED = "통과"
    FAILED = "실패"
    NOT_RUN = "실행 안 함"


class VerificationState(StrEnum):
    VERIFIED = "검증됨"
    PARTIAL = "부분 검증"
    UNVERIFIED = "미검증"


@dataclass(frozen=True, slots=True)
class CheckResult:
    kind: CheckKind
    status: CheckStatus
    detail: str = ""
    """실패했거나 실행하지 않은 까닭입니다."""


@dataclass(frozen=True, slots=True)
class Verification:
    noise_floor: float | None
    noise_ceiling: float
    anchors: tuple[AnchorCheck, ...]
    injections: tuple[InjectionCheck, ...]
    stopped_by: str
    agreement: Agreement | None = None
    """앵커 후보에 두 계열이 따로 매긴 주석의 일치입니다. `--anchors` 로 앵커를 받았으면 해당 없음입니다."""

    @property
    def checks(self) -> tuple[CheckResult, ...]:
        return (
            _noise_check(self.noise_floor, self.noise_ceiling),
            _injection_check(self.injections),
            _anchor_check(self.anchors),
        )

    @property
    def failed_checks(self) -> tuple[CheckResult, ...]:
        return tuple(check for check in self.checks if check.status is CheckStatus.FAILED)

    @property
    def state(self) -> VerificationState:
        """멈췄거나 실행하지 않은 검증이 있으면 미검증, 실패가 있으면 부분 검증, 아니면 검증됨입니다."""
        statuses = {check.status for check in self.checks}
        if self.stopped_by or CheckStatus.NOT_RUN in statuses:
            return VerificationState.UNVERIFIED
        if CheckStatus.FAILED in statuses:
            return VerificationState.PARTIAL
        return VerificationState.VERIFIED


def _noise_check(floor: float | None, ceiling: float) -> CheckResult:
    """두 채점의 차이가 천장 안이면 통과입니다. 함께 판정한 단위가 없어 못 쟀으면 실행하지 않은 것입니다."""
    if floor is None:
        detail = "두 채점이 함께 판정한 단위가 없습니다"
        return CheckResult(CheckKind.NOISE_FLOOR, CheckStatus.NOT_RUN, detail)
    if floor > ceiling:
        detail = f"{floor:.2f} 이 천장 {ceiling} 을 넘었습니다"
        return CheckResult(CheckKind.NOISE_FLOOR, CheckStatus.FAILED, detail)
    return CheckResult(CheckKind.NOISE_FLOOR, CheckStatus.PASSED)


def _injection_check(injections: Sequence[InjectionCheck]) -> CheckResult:
    """넣은 주입마다 반응해야 통과입니다. 해당 없음은 세지 않고, 넣은 주입이 없으면 실행하지 않은 것입니다."""
    applied = [
        check for check in injections if check.verdict is not InjectionVerdict.NOT_APPLICABLE
    ]
    unmeasured = [check.name for check in applied if check.verdict is InjectionVerdict.UNMEASURED]
    failing = (InjectionVerdict.MISSED, InjectionVerdict.FALSE_ALARM)
    missed = [f"{check.name}({check.verdict})" for check in applied if check.verdict in failing]
    if not applied:
        detail = "넣을 자리가 있는 주입이 없습니다"
        return CheckResult(CheckKind.INJECTION, CheckStatus.NOT_RUN, detail)
    if unmeasured:
        detail = f"반응을 잴 수 없음: {'·'.join(unmeasured)}"
        return CheckResult(CheckKind.INJECTION, CheckStatus.NOT_RUN, detail)
    if missed:
        return CheckResult(CheckKind.INJECTION, CheckStatus.FAILED, f"실패: {'·'.join(missed)}")
    return CheckResult(CheckKind.INJECTION, CheckStatus.PASSED)


def _anchor_check(anchors: Sequence[AnchorCheck]) -> CheckResult:
    """앵커를 전부 재현해야 통과입니다. 앵커가 없으면 실행하지 않은 것입니다."""
    if not anchors:
        return CheckResult(CheckKind.ANCHOR, CheckStatus.NOT_RUN, "앵커가 없습니다")
    failed = [check.unit_id for check in anchors if not check.passed]
    if failed:
        return CheckResult(CheckKind.ANCHOR, CheckStatus.FAILED, f"재현 못 함: {'·'.join(failed)}")
    return CheckResult(CheckKind.ANCHOR, CheckStatus.PASSED)


def write_verification(folder: Path, result: Verification, meter: Meter, judge_model: str) -> None:
    body = asdict(result) | {
        "judge_model": judge_model,
        "state": result.state.value,
        "checks": [asdict(check) for check in result.checks],
        "usage": usage_of(meter),
    }
    ExperimentFolder(folder).verification.write_text(
        json.dumps(body, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
