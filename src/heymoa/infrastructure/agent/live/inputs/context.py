"""스냅샷의 전사를 모델 입력의 앞 맥락과 이번 발화로 만듭니다.

앞 맥락은 토큰 예산 안에서 뒤에서부터 채우고, 예산에 걸리는 가장 오래된 발화 하나만
꼬리를 잘라 넣습니다. 이번 발화는 통째로 갑니다.
"""

from unicodedata import normalize

from heymoa.application.dto.live import LiveSnapshot, ModelInput, Proposal, Utterance
from heymoa.application.dto.live.snapshot import SnapshotValidationError
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy

__all__ = ["build_model_input", "validate_proposals"]


def build_model_input(
    snapshot: LiveSnapshot,
    tokenizer: TokenCodec,
    max_window_tokens: int = 300,
) -> ModelInput:
    """명제는 아직 비어 있습니다. 인출이 채웁니다."""
    if max_window_tokens < 0:
        raise ValueError("window token 예산은 음수일 수 없습니다")
    window = _window_utterances(snapshot.window, tokenizer, max_window_tokens)
    batch = tuple(_normalized(utterance) for utterance in snapshot.batch)
    return ModelInput(window, batch, ())


def validate_proposals(
    proposals: tuple[Proposal, ...], tokenizer: TokenCodec, policy: ClassificationPolicy
) -> None:
    """명제 본문이 렌더 예산 안인지 봅니다. 스냅샷 불변식이 아니라 정책 값이라 여기 있습니다.

    Raises:
        SnapshotValidationError: 본문이 비었거나 NFC 가 아니거나 예산을 넘을 때.
    """
    for proposal in proposals:
        content = normalize("NFC", proposal.content)
        if (
            not content
            or content != proposal.content
            or len(content) > policy.max_candidate_codepoints
            or tokenizer.size_of(content) > policy.max_candidate_tokens
        ):
            raise SnapshotValidationError("명제 content가 허용 범위를 벗어났습니다")


def _window_utterances(
    window: tuple[Utterance, ...],
    tokenizer: TokenCodec,
    max_window_tokens: int,
) -> tuple[Utterance, ...]:
    remaining = max_window_tokens
    selected: list[Utterance] = []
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


def _normalized(utterance: Utterance) -> Utterance:
    return _with_text(utterance, normalize("NFC", utterance.text))


def _with_text(utterance: Utterance, text: str) -> Utterance:
    return Utterance(utterance.segment_id, utterance.sequence, text, utterance.started_at_ms)
