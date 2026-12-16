"""커밋이 다른 두 결과를 나란히 놓아도 되는지 보고, 무엇이 달랐는지 셉니다.

**데이터셋 지문이 다르면 비교하지 않습니다.** 표본이 다르면 지표 차이가 조건 탓인지 표본 탓인지 못 가립니다.
**재생과 게이트웨이 실행을 같은 표에 놓지 않습니다** — 재생의 토큰은 녹음 당시 값이고 비용은 과금 없음이라,
섞으면 한쪽 열이 다른 것을 잽니다.
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from benchmarks.experiment.definition import Variable
from benchmarks.experiment.manifest import ExperimentRecord

__all__ = ["Alignment", "ReportError", "align_records", "require_comparable"]

_PAID_MODES = frozenset({"record", "live"})

_DECLARED_FIELDS = {
    Variable.PROMPT: frozenset({"prompt_hashes", "prompt_sources"}),
    Variable.MODEL: frozenset({"policy_hashes", "call_sites", "served", "student"}),
    Variable.INPUT: frozenset({"policy_hashes"}),
    Variable.BUDGET: frozenset({"policy_hashes"}),
    Variable.STRUCTURE: frozenset({"policy_hashes"}),
}
"""변수마다 달라져도 되는 기록 필드입니다. 모델 설정은 정책 안에 있어 모델을 바꾸면 정책 지문도 바뀝니다."""

_BRANCH_FIELD = "code_rev"
"""브랜치 사이 비교는 커밋이 다른 것이 전제라, 코드 커밋 차이는 표에만 싣고 선언 밖으로 세지 않습니다."""


class ReportError(ValueError):
    """보고서로 나란히 놓을 수 없는 폴더들입니다."""


@dataclass(frozen=True, slots=True)
class Difference:
    """두 결과가 기록한 조건 한 칸의 차이입니다."""

    field: str
    """기록 필드 이름입니다. 프롬프트는 `prompt_hashes.<프롬프트 이름>` 처럼 이름마다 나눕니다."""

    baseline: str
    candidate: str
    declared: bool
    """정의가 선언한 변수가 바꿀 수 있는 칸인가입니다."""


@dataclass(frozen=True, slots=True)
class Alignment:
    """나란히 놓을 수 있는 두 결과의 차이입니다."""

    dataset_fingerprint: str
    variable: str
    """후보 정의가 선언한 변수입니다."""

    differences: tuple[Difference, ...]

    @property
    def undeclared_differences(self) -> tuple[Difference, ...]:
        """선언 밖 차이입니다. 하나라도 있으면 지표 차이를 변수 탓으로만 읽지 않습니다."""
        return tuple(difference for difference in self.differences if not difference.declared)


def require_comparable(
    baseline: ExperimentRecord, *, workflow: str, mode: str, dataset_fingerprint: str
) -> None:
    """후보와 나란히 놓을 수 있는 기준선인지 봅니다. 후보를 돌리기 전에도 부릅니다.

    Raises:
        ReportError: 자리·모드 부류·데이터셋 지문 중 하나가 다릅니다.
    """
    if baseline.workflow != workflow:
        raise ReportError(f"자리가 다른 실행입니다: {baseline.workflow}·{workflow}")
    if (baseline.mode in _PAID_MODES) != (mode in _PAID_MODES):
        raise ReportError(
            f"재생과 게이트웨이 실행을 같은 표에 놓지 않습니다: {baseline.mode}·{mode}"
        )
    if baseline.dataset_fingerprint != dataset_fingerprint:
        shown = (baseline.dataset_fingerprint[:12] or "없음", dataset_fingerprint[:12] or "없음")
        raise ReportError(f"데이터셋 지문이 다른 결과는 비교하지 않습니다: {'·'.join(shown)}")


def align_records(
    baseline: ExperimentRecord,
    candidate: ExperimentRecord,
    *,
    baseline_workflow: str | None = None,
) -> Alignment:
    """두 결과를 맞춰 보고 차이를 셉니다. 선언은 후보의 변수입니다.

    조건 이름은 결과마다 달라(`baseline`·`candidate`) 대조에 쓰지 않고, 조건마다의 값을 모아 비교합니다.

    Raises:
        ReportError: `require_comparable` 과 같습니다.
    """
    require_comparable(
        baseline,
        workflow=baseline_workflow or candidate.workflow,
        mode=candidate.mode,
        dataset_fingerprint=candidate.dataset_fingerprint,
    )
    declared = _DECLARED_FIELDS[Variable(candidate.variable)] | {_BRANCH_FIELD}
    pairs = {
        "code_rev": (baseline.code_rev, candidate.code_rev),
        "language": (baseline.language, candidate.language),
        "student": (baseline.student, candidate.student),
        "policy_hashes": (
            _distinct(baseline.policy_hashes.values()),
            _distinct(candidate.policy_hashes.values()),
        ),
        **_by_prompt("prompt_hashes", baseline.prompt_hashes, candidate.prompt_hashes),
        **_by_prompt("prompt_sources", baseline.prompt_sources, candidate.prompt_sources),
        "call_sites": (
            _distinct(baseline.call_sites.values()),
            _distinct(candidate.call_sites.values()),
        ),
        "served": (_distinct([baseline.served]), _distinct([candidate.served])),
        "search_double": (baseline.search_double, candidate.search_double),
        "search_index": (
            _distinct(baseline.search_index.values()),
            _distinct(candidate.search_index.values()),
        ),
    }
    differences = tuple(
        Difference(field, left, right, field.split(".", 1)[0] in declared)
        for field, (left, right) in pairs.items()
        if left != right
    )
    return Alignment(candidate.dataset_fingerprint, candidate.variable, differences)


def _by_prompt(
    field: str,
    baseline: Mapping[str, Mapping[str, str]],
    candidate: Mapping[str, Mapping[str, str]],
) -> dict[str, tuple[str, str]]:
    """프롬프트 이름마다 두 결과의 값입니다. 하나만 바꿨을 때 그것만 차이로 나오게 나눕니다."""
    names = sorted(
        {name for side in (baseline, candidate) for each in side.values() for name in each}
    )
    return {
        f"{field}.{name}": (
            _distinct(each.get(name, "") for each in baseline.values()),
            _distinct(each.get(name, "") for each in candidate.values()),
        )
        for name in names
    }


def _distinct(values: Iterable[object]) -> str:
    """조건마다의 값을 겹치지 않게 모아 한 칸으로 적습니다."""
    texts = {
        value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
        for value in values
    }
    return " · ".join(sorted(texts))
