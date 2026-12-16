"""스냅샷의 전사를 모델 입력의 앞 맥락과 이번 발화로 만듭니다."""

from unicodedata import normalize

from heymoa.application.dto.live import LiveSnapshotDto, ModelInputDto, UtteranceDto
from heymoa.application.interfaces.live.tokenizer import TokenCodec

__all__ = ["build_model_input"]


def build_model_input(
    snapshot: LiveSnapshotDto,
    tokenizer: TokenCodec,
    max_window_tokens: int = 300,
) -> ModelInputDto:
    """모델 입력을 만듭니다. 명제는 비워 두고 인출이 채웁니다."""
    if max_window_tokens < 0:
        raise ValueError("window token 예산은 음수일 수 없습니다")
    window = _window_utterances(snapshot.window, tokenizer, max_window_tokens)
    batch = tuple(_normalized(utterance) for utterance in snapshot.batch)
    return ModelInputDto(window, batch, ())


def _window_utterances(
    window: tuple[UtteranceDto, ...],
    tokenizer: TokenCodec,
    max_window_tokens: int,
) -> tuple[UtteranceDto, ...]:
    remaining = max_window_tokens
    selected: list[UtteranceDto] = []
    for utterance in reversed(window):
        if remaining <= 0:
            break
        text = normalize("NFC", utterance.text)
        token_count = tokenizer.size_of(text)
        if token_count <= remaining:
            selected.append(_with_text(utterance, text))
            remaining -= token_count
            continue
        suffix, _ = tokenizer.longest_suffix(text, remaining)
        if suffix:
            selected.append(_with_text(utterance, suffix))
        break
    return tuple(reversed(selected))


def _normalized(utterance: UtteranceDto) -> UtteranceDto:
    return _with_text(utterance, normalize("NFC", utterance.text))


def _with_text(utterance: UtteranceDto, text: str) -> UtteranceDto:
    return UtteranceDto(utterance.segment_id, utterance.sequence, text, utterance.started_at_ms)
