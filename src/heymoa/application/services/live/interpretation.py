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
from heymoa.domain.value_objects.change import CitationRole, DropReason

__all__ = ["cite_lines", "cite_references", "target_proposal", "validate_content"]

logger = logging.getLogger(__name__)

# 실시간 lane 은 화자를 모릅니다(화자 분리는 회의 뒤). 모델이 1인칭 주어를 「발화자는」으로 지어 넣으면
# 그 말이 할 일·이슈 본문으로 끝까지 복사됩니다. 프롬프트가 1차로 막고, 새는 것만 여기서 벗기고 셉니다.
# 「담당자는」은 질문 문장(「담당자는 누구인가요?」)과 겹쳐 벗기지 않습니다.
_KOREAN_PLACEHOLDER = re.compile(r"^(?:발화자|화자\s?[A-Za-z0-9]+)(?:는|은|가|이)\s+")
# 영어는 「Speaker A will …」의 주어만 벗기고 남은 동사를 문장 머리로 올립니다. 「The speaker …」는
# 기기(스피커)와 겹쳐 두고, 소유격(「Speaker A's」)은 뒤가 소문자 동사가 아니라 남습니다.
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
        # 같은 발화에 같은 역할을 두 번 달아도 하나입니다. 서버는 중복이면 run 전체를 거절합니다.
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
    unchanged_from: ProposalDto | None = None,
) -> str:
    """내용이 예산 안이고, 기존 명제를 바꾸는 것이면 실제로 달라야 합니다."""
    content = normalize("NFC", value)
    stripped = _strip_placeholder_subject(content)
    if stripped != content:
        logger.warning(
            "명제 본문의 자리표시 주어를 벗겼습니다: %s", content[: len(content) - len(stripped)]
        )
        content = stripped
    if (
        not content
        or len(content) > policy.max_candidate_codepoints
        or tokenizer.size_of(content) > policy.max_candidate_tokens
    ):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    if unchanged_from is not None and content == normalize("NFC", unchanged_from.content):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    return content


def _strip_placeholder_subject(content: str) -> str:
    """두 언어 표는 문자 체계가 겹치지 않아 함께 적용합니다."""
    if (korean := _KOREAN_PLACEHOLDER.sub("", content, count=1)) != content:
        return korean
    if (english := _ENGLISH_PLACEHOLDER.sub("", content, count=1)) != content:
        return english[:1].upper() + english[1:]
    return content
