"""모델 입력을 JSON 으로 펼칩니다."""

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
