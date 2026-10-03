"""실시간 lane 의 표준 모양 넷과 모델 출력입니다.

발화 · 명제 · 근거 · 선별 명제가 표준이고, `ModelInputDto` 이 그것을 순서대로 담아 번호를
정의합니다. 모델 출력(`ProposalOutputDto`)도 명제입니다. 서버 계약의 이름은 여기 없습니다.
"""

from heymoa.application.dto.live.change import ChangeDto, ChangeResultDto, DroppedDto
from heymoa.application.dto.live.citation import CitationDto
from heymoa.application.dto.live.model_input import ModelInputDto
from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.live.proposal_output import CitedLineDto, ProposalOutputDto
from heymoa.application.dto.live.result import ClassificationResultDto
from heymoa.application.dto.live.shortlisted_proposal import ShortlistedProposalDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto, SnapshotValidationError
from heymoa.application.dto.live.utterance import UtteranceDto

__all__ = [
    "ChangeDto",
    "ChangeResultDto",
    "CitationDto",
    "CitedLineDto",
    "ClassificationResultDto",
    "DroppedDto",
    "LiveSnapshotDto",
    "ModelInputDto",
    "ProposalDto",
    "ProposalOutputDto",
    "ShortlistedProposalDto",
    "SnapshotValidationError",
    "UtteranceDto",
]
