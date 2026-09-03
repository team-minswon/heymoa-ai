"""모델 입력을 JSON 으로 폅니다. 무엇을 **안 보내는지**와 **어떤 번호로 보내는지**가 내용입니다.

번호가 전부 지역 번호입니다 — 줄은 이번 발화 안 1..N, 명제는 선별 안 1..12. 전역 값을
보내면 스키마 enum 도 전역이어야 하고, 그러면 스키마가 매 cycle 달라져 캐시가 깨집니다.
되돌리는 것은 `ModelInput` 의 순서입니다.

**앞 맥락에는 번호가 없습니다.** 인용 대상이 아니라 생략된 주어를 푸는 문맥이고, 번호를 안
주면 앞 맥락을 근거로 다는 일 자체가 불가능해집니다.

JSON 키는 프롬프트가 부르는 이름이라 여기서 안 바꿉니다. 바꾸면 프롬프트와 eval 이 같이 갑니다.
"""

import json

from heymoa.application.dto.live import ModelInput

__all__ = ["render_model_input"]


def render_model_input(model_input: ModelInput) -> str:
    return json.dumps(
        {
            "WINDOW": [utterance.text for utterance in model_input.window],
            "BATCH_LINES": [
                {"line": number, "text": utterance.text}
                for number, utterance in enumerate(model_input.batch, start=1)
            ],
            # id·판·상태·축은 안 보냅니다. 판은 모델이 안 쓰고, 상태는 열린 것만 보내므로 늘
            # 같으며, 축은 검색 내부 구현이라 프롬프트가 설명한 적이 없습니다.
            "candidates": [
                {"slot": number, "kind": item.proposal.kind.value, "content": item.proposal.content}
                for number, item in enumerate(model_input.proposals, start=1)
            ],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
