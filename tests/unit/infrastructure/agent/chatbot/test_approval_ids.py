"""승인 id 발급. 계약이 pattern을 못 박은 값입니다.

**형식이 틀리면 조용히 깨집니다.** server가 승인 row 등록을 건너뛰어서 카드는 뜨는데
눌러도 404이고, 스트림은 상한까지 기다리다 거절로 끝납니다. 거절할 자리는
`presentation/schemas/events.py`가 갖고, 여기서는 만드는 쪽을 봅니다.
"""

import re
import time

from heymoa.infrastructure.agent.chatbot.providers.nodes.approval import _new_id

# 계약(`asyncapi-web-server.yml`의 `ToolApprovalRequest.approvalId`)의 pattern입니다.
PATTERN = re.compile(r"^[0-9A-HJKMNP-TV-Z]{13}$")


def test_계약_pattern을_지킨다() -> None:
    assert all(PATTERN.match(_new_id()) for _ in range(1000))


def test_같은_밀리초에_발급해도_겹치지_않는다() -> None:
    """한 턴이 쓰기 도구를 여럿 부르면 같은 밀리초에 여러 개가 나옵니다."""
    ids = [_new_id() for _ in range(10_000)]

    assert len(set(ids)) == len(ids)


def test_시간순으로_증가한다() -> None:
    """상위 42비트가 시간입니다. 정렬만으로 발급 순서를 알 수 있어야 합니다."""
    first = _new_id()
    time.sleep(0.005)

    assert _new_id() > first
