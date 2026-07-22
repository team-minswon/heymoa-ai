"""승인 레지스트리 — 두 HTTP 요청 사이를 잇습니다.

SSE를 붙들고 있는 요청이 `wait`하고, 승인 요청이 `resolve`합니다.
`InProcessQueue`와 같은 제약(단일 인스턴스)이고 같은 방식으로 port 뒤에 둡니다.
"""

import asyncio
import logging

from heymoa_ai.domain.entities.chat import ApprovalDecision

__all__ = ["DEFAULT_TIMEOUT", "InProcessApprovalRegistry"]

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 300.0
"""승인 대기 상한입니다. 만료는 **거절**이지 오류가 아닙니다 — 계약이 그렇게 정했습니다."""


class InProcessApprovalRegistry:
    # ponytail: 단일 인스턴스 전제입니다. 인스턴스가 둘 이상이면 Redis pub/sub으로 교체합니다.
    def __init__(self, timeout: float = DEFAULT_TIMEOUT) -> None:
        self._timeout = timeout
        self._pending: dict[str, asyncio.Future[ApprovalDecision]] = {}

    @property
    def pending(self) -> frozenset[str]:
        """지금 기다리고 있는 `approvalId`들입니다.

        운영 점검용이고, 테스트가 승인을 보낼 시점을 알아내는 데도 씁니다 —
        `ASGITransport`가 스트림을 통째로 버퍼링해서 **테스트는 SSE로 승인 요청을
        실시간으로 못 봅니다.**
        """
        return frozenset(self._pending)

    async def wait(self, approval_id: str) -> ApprovalDecision:
        future: asyncio.Future[ApprovalDecision] = asyncio.get_running_loop().create_future()
        self._pending[approval_id] = future
        try:
            return await asyncio.wait_for(future, timeout=self._timeout)
        except TimeoutError:
            logger.info("승인 대기가 만료됐습니다. 거절로 처리합니다: approval_id=%s", approval_id)
            return "REJECTED"
        finally:
            # 만료된 id로 늦게 오는 승인은 404여야 합니다. 여기서 안 지우면 영영 남습니다.
            self._pending.pop(approval_id, None)

    def resolve(self, approval_id: str, decision: ApprovalDecision) -> bool:
        future = self._pending.get(approval_id)
        if future is None or future.done():
            return False
        future.set_result(decision)
        return True
