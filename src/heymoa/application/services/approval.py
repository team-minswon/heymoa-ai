from heymoa.application.interfaces.approval import ApprovalGate
from heymoa.domain.exceptions import ApprovalNotFoundError
from heymoa.domain.value_objects.approval import ApprovalDecision

__all__ = ["ApprovalService"]


class ApprovalService:
    def __init__(self, gate: ApprovalGate) -> None:
        self._gate = gate

    async def __call__(
        self, chat_id: str, approval_id: str, decision: ApprovalDecision
    ) -> None:
        if not await self._gate.resolve(chat_id, approval_id, decision):
            raise ApprovalNotFoundError(approval_id)
