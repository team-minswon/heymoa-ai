"""고정 승인 후보를 운영의 후보·조건 검증 그래프로 판정합니다."""

from benchmarks.project.cases import RelationCase
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationCallResultDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingLinker

__all__ = ["relate"]


async def relate(case: RelationCase, linker: MeetingLinker, run_id: Tsid) -> RelationCallResultDto:
    """승격 후보의 강한 관계·이어짐과 단위별 실행 결과를 받습니다."""
    return await linker.analyze_projects(case.inputs, run_id)
