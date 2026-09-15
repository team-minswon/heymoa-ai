"""실시간 lane 의 표준 모양 넷과 모델 출력입니다.

발화 · 명제 · 근거 · 선별 명제가 표준이고, `ModelInput` 이 그것을 순서대로 담아 번호를
정의합니다. 모델 출력(`ProposalOutput`)도 명제입니다. 서버 계약의 이름은 여기 없습니다.
"""

from heymoa.application.dto.live.candidate_units import (
    CandidateReason,
    CandidateVerdict,
    DraftQualifier,
    DraftUnit,
    SemanticTransition,
    TranscriptCluster,
    TranscriptClusterRole,
)
from heymoa.application.dto.live.change import Change, ChangeResult, Dropped
from heymoa.application.dto.live.citation import Citation
from heymoa.application.dto.live.model_input import ModelInput
from heymoa.application.dto.live.proposal import Proposal
from heymoa.application.dto.live.proposal_output import CitedLine, ProposalOutput
from heymoa.application.dto.live.result import ClassificationResult
from heymoa.application.dto.live.shortlisted_proposal import ShortlistedProposal
from heymoa.application.dto.live.snapshot import LiveSnapshot, SnapshotValidationError
from heymoa.application.dto.live.utterance import Utterance

__all__ = [
    "Change",
    "ChangeResult",
    "CandidateReason",
    "CandidateVerdict",
    "Citation",
    "CitedLine",
    "ClassificationResult",
    "Dropped",
    "DraftQualifier",
    "DraftUnit",
    "LiveSnapshot",
    "ModelInput",
    "Proposal",
    "ProposalOutput",
    "SemanticTransition",
    "ShortlistedProposal",
    "SnapshotValidationError",
    "TranscriptCluster",
    "TranscriptClusterRole",
    "Utterance",
]
