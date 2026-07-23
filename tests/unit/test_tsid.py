"""TSID 발급이 계약 pattern·유니크성을 지키는지 확인합니다."""

import re

from heymoa_ai.infrastructure.tsid import tsid

# 계약(agent-chat.components.asyncapi.yml ToolApprovalRequest.approvalId)의 pattern입니다.
_PATTERN = re.compile(r"^[0-9A-HJKMNP-TV-Z]{13}$")


def test_계약_pattern을_지킨다() -> None:
    for _ in range(1000):
        assert _PATTERN.match(tsid())


def test_같은_밀리초에_발급해도_겹치지_않는다() -> None:
    ids = [tsid() for _ in range(10_000)]
    assert len(set(ids)) == len(ids)


def test_시간순으로_대체로_증가한다() -> None:
    # 상위 42비트가 시간이라 밀리초가 지나면 정렬 순서가 커집니다.
    import time

    first = tsid()
    time.sleep(0.005)
    assert tsid() > first
