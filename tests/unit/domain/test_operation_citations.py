"""변경 종류마다 어떤 역할의 인용으로 성립하는가 — 표 한 줄이 곧 규칙입니다."""

import pytest

from heymoa.domain.value_objects.live_context import EvidenceRole as R
from heymoa.domain.value_objects.live_context import Operation


@pytest.mark.parametrize(
    ("operation", "roles", "expected"),
    [
        (Operation.CREATE, [R.SUPPORTS], True),
        (Operation.CREATE, [R.REFERENCES], False),
        (Operation.CREATE, [R.SUPPORTS, R.REFUTES], False),
        (Operation.CORRECT, [R.SUPPORTS, R.REFUTES], True),
        (Operation.CORRECT, [R.REFUTES], False),
        (Operation.AMEND, [R.CONDITIONS], True),
        (Operation.AMEND, [R.REFERENCES], False),
        (Operation.RETRACT, [R.RETRACTS], True),
        (Operation.RETRACT, [R.SUPPORTS], False),
        (Operation.REAFFIRM, [R.SUPPORTS, R.REFERENCES], True),
        (Operation.RESOLVE, [R.SUPPORTS], True),
    ],
)
def test_변경_종류마다_성립하는_인용_역할이_정해져_있습니다(
    operation: Operation, roles: list[R], expected: bool
) -> None:
    assert operation.accepts_citations(roles) is expected
