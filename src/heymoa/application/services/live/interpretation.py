"""모델 출력의 지역 번호를 발화·명제로 되돌리고 내용을 다듬습니다. 어기면 그 출력 하나만 버립니다."""

from collections.abc import Sequence
from unicodedata import normalize

from heymoa.application.dto.live.citation import Citation
from heymoa.application.dto.live.model_input import ModelInput
from heymoa.application.dto.live.proposal import Proposal
from heymoa.application.dto.live.proposal_output import CitedLine
from heymoa.application.dto.live.shortlisted_proposal import ShortlistedProposal
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.exceptions import InvalidChangeError
from heymoa.domain.value_objects.change import CitationRole, DropReason

__all__ = ["cite_lines", "cite_references", "target_proposal", "validate_content"]


def cite_lines(model_input: ModelInput, lines: Sequence[CitedLine]) -> tuple[Citation, ...]:
    """모델이 적은 줄 번호를 발화로 바꿉니다. 없는 줄이면 버립니다."""
    citations: dict[tuple[int, CitationRole], Citation] = {}
    for item in lines:
        utterance = model_input.utterance_at(item.line)
        if utterance is None:
            raise InvalidChangeError(DropReason.UNKNOWN_LINE)
        # 같은 발화에 같은 역할을 두 번 달아도 하나입니다. 서버는 중복이면 run 전체를 거절합니다.
        citations.setdefault((item.line, item.role), Citation(utterance, item.role))
    return tuple(citations.values())


def cite_references(model_input: ModelInput, lines: Sequence[int]) -> tuple[Citation, ...]:
    """모델이 적은 앞 맥락 줄 번호를 REFERENCES 인용으로 바꿉니다. 없는 줄이면 버립니다."""
    citations: dict[int, Citation] = {}
    for line in lines:
        utterance = model_input.window_at(line)
        if utterance is None:
            raise InvalidChangeError(DropReason.UNKNOWN_LINE)
        citations.setdefault(line, Citation(utterance, CitationRole.REFERENCES))
    return tuple(citations.values())


def target_proposal(model_input: ModelInput, slot: int) -> ShortlistedProposal:
    """모델이 적은 슬롯 번호의 명제입니다. 없거나 닫혔으면 버립니다."""
    shortlisted = model_input.proposal_at(slot)
    if shortlisted is None:
        raise InvalidChangeError(DropReason.UNKNOWN_ORDINAL)
    if shortlisted.proposal.closed:
        raise InvalidChangeError(DropReason.CLOSED_TARGET)
    return shortlisted


def validate_content(
    value: str,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
    unchanged_from: Proposal | None = None,
) -> str:
    """내용이 예산 안이고, 기존 명제를 바꾸는 것이면 실제로 달라야 합니다."""
    content = normalize("NFC", value)
    if (
        not content
        or len(content) > policy.max_candidate_codepoints
        or tokenizer.size_of(content) > policy.max_candidate_tokens
    ):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    if unchanged_from is not None and content == normalize("NFC", unchanged_from.content):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    return content
