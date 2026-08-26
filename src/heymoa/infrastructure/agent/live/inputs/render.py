"""모델 입력. 무엇을 **안 보내는지**와 **어떤 번호로 보내는지**가 이 모듈의 내용입니다.

번호가 전부 **지역 번호**입니다 — 줄은 이번 batch 안 1..N, 후보는 shortlist 안 1..12.
전역 값을 보내면 스키마 enum 도 전역이어야 하고, 그러면 스키마가 매 cycle 달라져 캐시가
통째로 깨집니다 (`output.py` 참조). 되돌리는 것은 `project.py` 가 합니다.

**WINDOW 에는 번호가 없습니다.** 인용 대상이 아니라 생략된 주어를 푸는 문맥이고, 번호를 안
주면 window 를 근거로 다는 일 자체가 불가능해집니다 — 실측 drop 최다였던
`INVALID_LINE_SOURCE` 20건이 규칙이 아니라 문법에서 사라집니다.
"""

import json

from heymoa.application.dto.live_context import CandidateHead
from heymoa.domain.value_objects.live_context import CandidateStatus
from heymoa.infrastructure.agent.live.inputs.context import RenderedContext
from heymoa.infrastructure.agent.live.inputs.retrieve import Retrieved

__all__ = ["open_slots", "render_model_input"]


def open_slots(retrieved: Retrieved) -> tuple[CandidateHead, ...]:
    """모델에게 보일 후보입니다. **순서가 곧 슬롯 번호입니다.**

    `retrieve` 가 이미 CLOSED 를 거르므로 보통 항등입니다. 그래도 남깁니다 — `project.py` 가
    이 순서로 슬롯을 되돌리기 때문에, 렌더와 투영이 **같은 목록**을 봐야 합니다. 두 곳에서
    따로 거르면 슬롯 번호가 조용히 어긋나 엉뚱한 후보에 붙습니다. 여기 한 곳에서 만들고
    양쪽이 씁니다.
    """
    return tuple(head for head in retrieved.heads if head.status is CandidateStatus.OPEN)


def render_model_input(context: RenderedContext, slots: tuple[CandidateHead, ...]) -> str:
    return json.dumps(
        {
            "WINDOW": list(context.window_texts),
            "BATCH_LINES": [
                {"line": number, "text": text}
                for number, text in enumerate(context.batch_texts, start=1)
            ],
            # `revision` 은 `expectedTargetRevision` 을 모델에게 안 받기로 한 뒤 쓸 데가
            # 없고, `status` 는 OPEN 만 보내므로 늘 같은 값이며, `channel` 은 검색 내부
            # 구현이라 프롬프트가 설명한 적이 없습니다.
            "candidates": [
                {"slot": number, "kind": head.kind.value, "content": head.content}
                for number, head in enumerate(slots, start=1)
            ],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
