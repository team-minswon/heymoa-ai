import json

from heymoa.infrastructure.agent.live.context import RenderedContext
from heymoa.infrastructure.agent.live.shortlist import ShortlistResult

__all__ = ["render_model_input"]


def render_model_input(context: RenderedContext, shortlist: ShortlistResult) -> str:
    texts = (*context.window_texts, *context.batch_texts)
    if len(texts) != len(context.line_map):
        raise ValueError("렌더링된 text와 line map의 길이가 다릅니다")

    transcript = [
        {"line": mapped.line, "source": mapped.source.value, "text": text}
        for mapped, text in zip(context.line_map, texts, strict=True)
    ]
    candidates: list[dict[str, object]] = []
    for head, selected in zip(shortlist.heads, shortlist.items, strict=True):
        close_reason = head.close_reason.value if head.close_reason is not None else "null"
        candidates.append(
            {
                "ordinal": head.ordinal,
                "revision": head.revision,
                "kind": head.kind.value,
                "status": head.status.value,
                "closeReason": close_reason,
                "channel": selected.channel.value,
                "content": head.content,
            }
        )
    return json.dumps(
        {"transcript": transcript, "candidates": candidates},
        ensure_ascii=False,
        separators=(",", ":"),
    )
