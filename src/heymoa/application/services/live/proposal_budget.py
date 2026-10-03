"""명제 본문이 모델에게 보여 줄 수 있는 크기인지 봅니다."""

from unicodedata import normalize

from heymoa.application.dto.live import ProposalDto, SnapshotValidationError
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy

__all__ = ["validate_proposals"]


def validate_proposals(
    proposals: tuple[ProposalDto, ...], tokenizer: TokenCodec, policy: ClassificationPolicy
) -> None:
    """명제 본문이 정책의 코드포인트·토큰 예산 안인지 봅니다.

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
