"""모델 출력의 지역 번호를 발화·명제로 되돌리고 내용을 다듬습니다. 어기면 그 출력 하나만 버립니다."""

import logging
import re
from collections.abc import Sequence
from unicodedata import normalize

from heymoa.application.dto.live.citation import CitationDto
from heymoa.application.dto.live.model_input import ModelInputDto
from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.live.proposal_output import CitedLineDto
from heymoa.application.dto.live.shortlisted_proposal import ShortlistedProposalDto
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.exceptions import InvalidChangeError
from heymoa.domain.value_objects.proposals.change import CitationRole, DropReason

__all__ = ["cite_lines", "cite_references", "target_proposal", "validate_content"]

logger = logging.getLogger(__name__)

_KOREAN_PLACEHOLDER = re.compile(r"^(?:발화자|화자\s?[A-Za-z0-9]+)(?:는|은|가|이)\s+")
_ENGLISH_PLACEHOLDER = re.compile(r"^Speaker\s?(?:[A-Z]|\d+)\s+(?=[a-z])")


def cite_lines(
    model_input: ModelInputDto, lines: Sequence[CitedLineDto]
) -> tuple[CitationDto, ...]:
    """모델이 적은 줄 번호를 발화로 바꿉니다. 없는 줄이면 버립니다."""
    citations: dict[tuple[int, CitationRole], CitationDto] = {}
    for item in lines:
        utterance = model_input.utterance_at(item.line)
        if utterance is None:
            raise InvalidChangeError(DropReason.UNKNOWN_LINE)
        citations.setdefault((item.line, item.role), CitationDto(utterance, item.role))
    return tuple(citations.values())


def cite_references(model_input: ModelInputDto, lines: Sequence[int]) -> tuple[CitationDto, ...]:
    """모델이 적은 앞 맥락 줄 번호를 REFERENCES 인용으로 바꿉니다. 없는 줄이면 버립니다."""
    citations: dict[int, CitationDto] = {}
    for line in lines:
        utterance = model_input.window_at(line)
        if utterance is None:
            raise InvalidChangeError(DropReason.UNKNOWN_LINE)
        citations.setdefault(line, CitationDto(utterance, CitationRole.REFERENCES))
    return tuple(citations.values())


def target_proposal(model_input: ModelInputDto, slot: int) -> ShortlistedProposalDto:
    """모델이 적은 슬롯 번호의 명제를 찾습니다. 없거나 닫혔으면 버립니다."""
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
    unchanged_from: ProposalDto | None = None,
) -> str:
    """내용이 예산 안인지, 기존 명제를 바꾸는 것이면 실제로 달라졌는지 봅니다."""
    content = normalize("NFC", value)
    stripped = _strip_placeholder_subject(content)
    if stripped != content:
        logger.warning(
            "명제 본문의 자리표시 주어를 벗겼습니다: %s", content[: len(content) - len(stripped)]
        )
        content = stripped
    if not policy.fits_candidate(content, tokenizer.size_of):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    if unchanged_from is not None and content == normalize("NFC", unchanged_from.content):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    return content


def _strip_placeholder_subject(content: str) -> str:
    """내용 앞의 한국어·영어 자리표시 주어를 지웁니다."""
    if (korean := _KOREAN_PLACEHOLDER.sub("", content, count=1)) != content:
        return korean
    if (english := _ENGLISH_PLACEHOLDER.sub("", content, count=1)) != content:
        return english[:1].upper() + english[1:]
    return content
