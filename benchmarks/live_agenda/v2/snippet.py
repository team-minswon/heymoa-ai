"""긴 발화에서 요약 본문과 가장 겹치는 구간을 잘라 보여 줍니다. 생성 입력·판정 입력·정답 만들기가 같은 구간을 봅니다.

운영 회의는 한 사람이 길게 말한 발화가 많아, 앞부분만 자르면 요약의 근거가 잘려 나갑니다(10-15: 「유엔 지원금」 명제의
근거가 인용 줄 뒷부분에 있었는데 앞 80자만 보여 인용 오류처럼 보였음).
"""

import os

__all__ = ["focus"]

_WIDTH = 160
_CUT = bool(os.environ.get("LIVE_FOCUS_CUT"))


def focus(utterance: str, summary: str, width: int = _WIDTH) -> str:
    """인용한 확정 세그먼트를 그대로 돌려줍니다. 확정 세그먼트는 문장 중간에서 끊기지 않으므로 자르지 않습니다(10-15 사용자).

    `LIVE_FOCUS_CUT` 를 켜면 요약과 가장 겹치는 `width` 자 구간만 돌려줍니다(비교용).
    """
    if not _CUT or len(utterance) <= width:
        return utterance
    want = _grams(summary)
    step = max(1, width // 4)
    starts = range(0, len(utterance) - width + step, step)
    best = max(starts, key=lambda s: len(want & _grams(utterance[s : s + width])))
    body = utterance[best : best + width]
    return ("…" if best else "") + body + ("…" if best + width < len(utterance) else "")


def _grams(text: str) -> set[str]:
    t = "".join(text.split())
    return {t[i : i + 2] for i in range(len(t) - 1)}
