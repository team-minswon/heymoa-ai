"""모델 입력을 JSON 으로 폅니다. 무엇을 **안 보내는지**와 **어떤 번호로 보내는지**가 내용입니다.

번호가 전부 지역 번호입니다 — 줄은 이번 발화 안 1..N, 명제는 선별 안 1..12. 전역 값을
보내면 스키마 enum 도 전역이어야 하고, 그러면 스키마가 매 cycle 달라져 캐시가 깨집니다.
되돌리는 것은 `ModelInputDto` 의 순서입니다.

**앞 맥락은 자기 번호 공간을 갖습니다.** 배치와 같은 정수가 있어도 출력 문법이 `evidence`
(배치)와 `references`(앞 맥락)로 가르므로 섞이지 않고, 앞 맥락에 근거 role 을 다는 일은
문법에서 불가능합니다.

JSON 키는 프롬프트가 부르는 이름이라 여기서 안 바꿉니다. 바꾸면 프롬프트와 eval 이 같이 갑니다.
"""

import json

from heymoa.application.dto.live import ModelInputDto

__all__ = ["render_model_input"]


def render_model_input(model_input: ModelInputDto) -> str:
    return json.dumps(
        {
            "WINDOW": [
                {"line": number, "text": utterance.text}
                for number, utterance in model_input.window_lines().numbered_items()
            ],
            "BATCH_LINES": [
                {"line": number, "text": utterance.text}
                for number, utterance in model_input.lines().numbered_items()
            ],
            # id·상태·축은 안 보냅니다. revision은 기존 명제 전이에 필요한 현재 판만 보냅니다.
            "candidates": [
                {
                    "slot": number,
                    "revision": item.proposal.revision,
                    "kind": item.proposal.kind.value,
                    "content": item.proposal.content,
                }
                for number, item in model_input.slots().numbered_items()
            ],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
