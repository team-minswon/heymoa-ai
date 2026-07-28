"""전사 행을 언제 버리고 어떤 순서로 두는가.

**프레임워크를 다 지워도 참인 규칙입니다.** wire 스키마도 저장소도 모르고 시각 둘과
텍스트 하나만 봅니다. 여기가 유일한 자리라 판정이 두 벌이 되지 않습니다.
"""

__all__ = [
    "BLANK_TEXT",
    "NEGATIVE_OFFSET",
    "REVERSED_SPAN",
    "ordering_key",
    "unusable_reason",
]

BLANK_TEXT = "빈 세그먼트"
NEGATIVE_OFFSET = "음수 offset"
REVERSED_SPAN = "시각 역전"
"""폐기 사유입니다. **로그 집계 키라 문구가 바뀌면 CloudWatch 집계가 끊깁니다.**"""


def unusable_reason(text: str, start_ms: int, end_ms: int) -> str | None:
    """쓸 수 없으면 사유를, 쓸 수 있으면 `None`을 돌려줍니다.

    **예외를 던지지 않습니다.** 던지면 행 하나가 요청 전체를 거절시키고, server가 그
    400을 삼켜 워치독이 같은 payload로 재시도합니다 (APP-195).
    """
    if not text.strip():
        return BLANK_TEXT
    if start_ms < 0 or end_ms < 0:
        return NEGATIVE_OFFSET
    if end_ms < start_ms:
        return REVERSED_SPAN
    return None


def ordering_key(start_ms: int, end_ms: int) -> tuple[int, int]:
    """전사를 세우는 순서입니다. **순서는 전사의 성질이지 전송 형식의 성질이 아닙니다.**

    어긋난 채 넘기면 LLM이 뒤섞인 대화를 읽습니다. 거절하지 않고 정렬하는 이유는
    화자가 겹치는 구간에서 순서가 흔들리는 것이 정상이기 때문입니다.
    """
    return (start_ms, end_ms)
