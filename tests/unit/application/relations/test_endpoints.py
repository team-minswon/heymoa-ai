from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.relations import EndpointChangeDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.relations.endpoints import endpoint_changes
from heymoa.domain.value_objects.proposals.change import Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import EndpointChange

_TARGET = ProposalDto(Tsid(7), 2, ProposalKind.DECISION, "바꿉니다", False, 1, 3)


def _change(operation: Operation, target: ProposalDto | None = _TARGET) -> ChangeDto:
    return ChangeDto(1, operation, target, None, "고친 내용", ())


def test_기존_명제를_고치는_변경은_끝점_변화입니다() -> None:
    assert endpoint_changes([_change(Operation.CORRECT)]) == (
        EndpointChangeDto(_TARGET.id.to_string(), EndpointChange.CORRECT, ProposalKind.DECISION, 2),
    )


def test_명제를_새로_세우는_변경은_끝점_변화가_아닙니다() -> None:
    assert endpoint_changes([_change(Operation.CREATE, None)]) == ()


def test_원장_변경_어휘를_전부_옮깁니다() -> None:
    operations = [operation for operation in Operation if operation is not Operation.CREATE]
    assert len(endpoint_changes([_change(operation) for operation in operations])) == len(
        operations
    )
