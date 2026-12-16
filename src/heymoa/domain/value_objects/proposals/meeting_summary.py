"""회의 요약이 명제를 읽는 규칙입니다. 프레임워크도 서버도 없이 참인 문장만 둡니다."""

from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = ["CONCLUSION_KINDS"]

CONCLUSION_KINDS = frozenset({ProposalKind.DECISION, ProposalKind.ACTION_ITEM})
"""회의가 낸 결론으로 세는 종류입니다."""
