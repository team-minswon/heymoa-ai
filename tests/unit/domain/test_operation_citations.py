"""변경 종류마다 어떤 역할의 인용으로 성립하는가 — 표 한 줄이 곧 규칙입니다."""

from collections.abc import Callable
from itertools import combinations

import pytest

from heymoa.domain.value_objects.proposals.change import CitationRole as R
from heymoa.domain.value_objects.proposals.change import Operation

_SUPPORT_LIKE = frozenset({R.SUPPORTS, R.REFERENCES})

_SPEC: dict[Operation, Callable[[frozenset[R]], bool]] = {
    # APP-547 spec "AI 가 지키는 것" 표를 문장 그대로 옮긴 것입니다. 표를 바꾸면 여기부터 바꿉니다.
    Operation.CREATE: lambda p: R.SUPPORTS in p and p <= _SUPPORT_LIKE,
    Operation.REAFFIRM: lambda p: R.SUPPORTS in p and p <= _SUPPORT_LIKE,
    Operation.RESOLVE: lambda p: R.SUPPORTS in p and p <= _SUPPORT_LIKE,
    Operation.AMEND: lambda p: (
        bool(p & {R.SUPPORTS, R.CONDITIONS}) and p <= {R.SUPPORTS, R.CONDITIONS, R.REFERENCES}
    ),
    Operation.CORRECT: lambda p: (
        {R.SUPPORTS, R.REFUTES} <= p and p <= {R.SUPPORTS, R.REFUTES, R.REFERENCES}
    ),
    # RETRACT 만 APP-539 가 풀었습니다 — 앞 맥락 참조를 다른 연산과 같이 받습니다.
    Operation.RETRACT: lambda p: R.RETRACTS in p and p <= {R.RETRACTS, R.REFERENCES},
}

_ROLE_SETS = [
    frozenset(chosen) for size in range(1, len(R) + 1) for chosen in combinations(R, size)
]


@pytest.mark.parametrize("roles", _ROLE_SETS, ids=lambda p: "+".join(sorted(p)))
@pytest.mark.parametrize("operation", list(Operation))
def test_인용_역할_표는_APP_547_spec과_같다(operation: Operation, roles: frozenset[R]) -> None:
    assert operation.accepts_citations(roles) is _SPEC[operation](roles)


@pytest.mark.parametrize("operation", list(Operation))
def test_인용이_없는_변경은_성립하지_않는다(operation: Operation) -> None:
    assert operation.accepts_citations([]) is False


def test_인용이_상한을_넘는_변경은_성립하지_않는다() -> None:
    """역할이 맞아도 발화 넷을 가리키면 서버 `CitationRule.count` 를 넘습니다."""
    assert Operation.CREATE.accepts_citations([R.SUPPORTS] * 4) is False
