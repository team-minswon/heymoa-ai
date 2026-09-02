"""스냅샷의 전사를 모델 입력의 앞 맥락과 이번 발화로 만듭니다.

앞 맥락은 토큰 예산 안에서 뒤에서부터 채우고, 예산에 걸리는 가장 오래된 발화 하나만
꼬리를 잘라 넣습니다. 이번 발화는 통째로 갑니다.
"""

from unicodedata import normalize

from heymoa.application.dto.live import ModelInput, Utterance
from heymoa.application.dto.live_context import ClassificationSnapshot, SnapshotSegment
from heymoa.application.interfaces.live.tokenizer import TokenCodec

__all__ = ["build_input"]


def build_input(
    snapshot: ClassificationSnapshot,
    tokenizer: TokenCodec,
    max_window_tokens: int = 300,
) -> ModelInput:
    """명제는 아직 비어 있습니다. 인출이 채웁니다."""
    if max_window_tokens < 0:
        raise ValueError("window token 예산은 음수일 수 없습니다")
    window = _window(snapshot.before_sequence, tokenizer, max_window_tokens)
    batch = tuple(_utterance(segment, normalize("NFC", segment.text)) for segment in snapshot.batch)
    return ModelInput(window, batch, ())


def _window(
    before_sequence: tuple[SnapshotSegment, ...],
    tokenizer: TokenCodec,
    max_window_tokens: int,
) -> tuple[Utterance, ...]:
    remaining = max_window_tokens
    selected: list[Utterance] = []
    for segment in reversed(before_sequence):
        if remaining <= 0:
            break
        text = normalize("NFC", segment.text)
        token_count = tokenizer.size_of(text)
        if token_count <= remaining:
            selected.append(_utterance(segment, text))
            remaining -= token_count
            continue
        suffix, _ = tokenizer.longest_suffix(text, remaining)
        if suffix:
            selected.append(_utterance(segment, suffix))
        break
    return tuple(reversed(selected))


def _utterance(segment: SnapshotSegment, text: str) -> Utterance:
    return Utterance(segment.segment_id, segment.sequence, text, segment.started_at_ms)
