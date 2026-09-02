"""후보 원장의 참조 구현입니다.

정본은 heymoa-server 이고 아직 구현이 없습니다. 이것은 replay 를 돌리기 위해
`docs/issues/APP-452-context-classifier/spec.md` 의 revision 전이표를 실행 가능한
형태로 옮긴 것입니다. **제품 경로에서 쓰지 않습니다.**

spec 이 애매해서 여기서 임의로 정한 곳은 `# ⚠ spec 미정` 으로 표시합니다. 그 표시가
곧 server 구현 전에 합의해야 할 목록입니다.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from unicodedata import normalize

from heymoa.application.dto.live import Change, Citation
from heymoa.application.dto.live_context import CandidateHead
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
    EvidenceRole,
    Operation,
)

__all__ = ["LedgerViolationError", "ReferenceLedger"]


class LedgerViolationError(Exception):
    """delta 가 원장 계약을 어겼습니다. classifier 가 걸렀어야 하는 것입니다."""


type _EvidenceKey = tuple[int, str, str]
"""(revision, segmentId, role) — REAFFIRM 의 중복 판정 단위입니다."""


@dataclass(frozen=True, slots=True)
class _Candidate:
    candidate_id: Tsid
    ordinal: int
    revision: int
    kind: CandidateKind
    status: CandidateStatus
    close_reason: CloseReason | None
    content: str
    created_sequence: int
    last_evidence_sequence: int
    ai_semantic_revision_count: int
    evidence: frozenset[_EvidenceKey]

    def head(self) -> CandidateHead:
        return CandidateHead(
            candidate_id=self.candidate_id,
            ordinal=self.ordinal,
            revision=self.revision,
            kind=self.kind,
            status=self.status,
            close_reason=self.close_reason,
            content=self.content,
            created_sequence=self.created_sequence,
            last_evidence_sequence=self.last_evidence_sequence,
            ai_semantic_revision_count=self.ai_semantic_revision_count,
        )


def _pair(candidate: "_Candidate") -> tuple[str, int]:
    """(candidateId, ordinal). ordinal 만 내면 TSID 로 후보를 찾는 쪽이 못 씁니다."""
    return candidate.candidate_id.to_string(), candidate.ordinal


def _sequences(evidence: Iterable[Citation]) -> tuple[int, ...]:
    """context anchor 는 부르는 쪽이 넘기지 않습니다 — lastEvidenceSequence 계산에서 제외입니다."""
    return tuple(item.utterance.sequence for item in evidence)


def _supports(evidence: Iterable[Citation]) -> tuple[int, ...]:
    return tuple(item.utterance.sequence for item in evidence if item.role is EvidenceRole.SUPPORTS)


def _keys(revision: int, evidence: Iterable[Citation]) -> frozenset[_EvidenceKey]:
    return frozenset(
        (revision, item.utterance.segment_id.to_string(), item.role.value) for item in evidence
    )


class ReferenceLedger:
    """delta 를 후보 집합에 적용해 다음 cycle 의 snapshot candidates 를 만듭니다."""

    def __init__(self, *, new_id: Callable[[], Tsid] = new_tsid) -> None:
        self._new_id = new_id
        self._by_id: dict[str, _Candidate] = {}
        self._order: list[str] = []

    @property
    def candidates(self) -> tuple[CandidateHead, ...]:
        return tuple(self._by_id[key].head() for key in self._order)

    def seed(self, heads: Sequence[CandidateHead]) -> None:
        """기존 후보로 원장을 채웁니다. evidence 이력이 없으므로 REAFFIRM 중복 판정은
        seed 이후에 붙은 evidence 에만 적용됩니다.  # ⚠ spec 미정 — 재개 시 evidence 복원 규칙
        """
        for head in heads:
            candidate = _Candidate(
                candidate_id=head.candidate_id,
                ordinal=head.ordinal,
                revision=head.revision,
                kind=head.kind,
                status=head.status,
                close_reason=head.close_reason,
                content=head.content,
                created_sequence=head.created_sequence,
                last_evidence_sequence=head.last_evidence_sequence,
                ai_semantic_revision_count=head.ai_semantic_revision_count,
                evidence=frozenset(),
            )
            key = head.candidate_id.to_string()
            if key not in self._by_id:
                self._order.append(key)
            self._by_id[key] = candidate

    @property
    def ordinals(self) -> dict[str, int]:
        """candidate_id → ordinal 입니다. ordinal 은 발급 뒤 안 바뀌므로 최종 상태면 됩니다.

        delta 기록의 `target` 이 candidate_id 라, 이것 없이는 **어느 후보를 건드린
        delta 인지 사후에 못 맞춥니다.** 그러면 AMEND·CORRECT 의 근거를 후보에 못 붙이고,
        통과선 #9 의 겹침 판정이 CREATE 시점 근거만 보게 됩니다 — 그 편향의 상한을 재보니
        대응률 구간이 43~100% 여서 **아무것도 말하지 못했습니다.**
        """
        return {candidate_id: candidate.ordinal for candidate_id, candidate in self._by_id.items()}

    def apply(self, deltas: Sequence[Change]) -> tuple[tuple[tuple[str, int], ...], ...]:
        """delta 를 순서대로 적용하고 **delta 마다** 그것이 발급한 (candidateId, ordinal) 을 냅니다.

        반환은 `deltas` 와 길이가 같고 자리가 맞습니다. CREATE 는 하나, RESOLVE 는 1~3개,
        나머지 연산은 빈 튜플입니다.

        **cycle 단위로 내면 안 됩니다.** 한 cycle 이 CREATE 를 셋 내면 세 delta 가 같은 셋을
        저마다 주장하게 되고, 그러면 (1) 합계가 부풀고 (2) **어느 delta 가 어느 후보를
        만들었는지가 사라집니다.** 루브릭은 "이 delta 를 회의록에 남기겠는가" 를 묻는데 그
        delta 의 후보를 못 짚으면 채점 결과를 후보에 되붙일 수 없습니다. v082 에서 실제로
        고유 320 개가 짝 544 개로 실려 나왔습니다.

        ordinal 만 내지 않습니다. 온톨로지 쪽이 사람 검토 종이를 만들 때 TSID 로 후보를
        찾으므로 짝이 필요하다고 요구했고, 짝은 정수보다 잃는 것이 없습니다.

        거절되면 아무것도 바꾸지 않고 예외를 냅니다. 그래서 거절된 run 은 발급된 것이
        없습니다 — 부르는 쪽이 빈 튜플을 받거나 예외를 받습니다.

        이 반환값이 없으면 **보고와 원장이 갈립니다.** 보고에는 분류기가 낸 delta 가 남는데
        원장이 그 run 을 통째로 거절했을 수 있고, 그것을 재생하는 쪽(사람 검토 종이·간선
        파생)은 없는 후보를 세게 됩니다. CREATE 는 `target` 이 없어 내용 문자열로 맞추는
        수밖에 없는데, AMEND 가 content 를 바꾸면 그 맞춤도 끊깁니다.
        """
        snapshot = dict(self._by_id), list(self._order)
        try:
            issued = tuple(self._apply_one(delta) for delta in deltas)
        except LedgerViolationError:
            self._by_id, self._order = snapshot[0], snapshot[1]
            raise
        return issued

    def _apply_one(self, delta: Change) -> tuple[tuple[str, int], ...]:
        """이 변경 하나가 발급한 후보를 냅니다. 발급이 없으면 빈 튜플입니다."""
        match delta.operation:
            case Operation.CREATE:
                assert delta.kind is not None and delta.content is not None
                return (_pair(self._create(delta.kind, delta.content, delta.citations)),)
            case Operation.AMEND | Operation.CORRECT:
                self._replace_content(delta)
            case Operation.RETRACT:
                self._close(delta, CloseReason.RETRACTED)
            case Operation.RESOLVE:
                return self._resolve(delta)
            case Operation.REAFFIRM:
                self._reaffirm(delta)
        return ()

    # --- operations -----------------------------------------------------

    def _create(
        self,
        kind: CandidateKind,
        content: str,
        evidence: Sequence[Citation],
    ) -> _Candidate:
        sequences = _sequences(evidence)
        if not sequences:
            raise LedgerViolationError("CREATE 에 evidence 가 없습니다")
        candidate = _Candidate(
            candidate_id=self._new_id(),
            ordinal=self._next_ordinal(),
            revision=1,
            kind=kind,
            status=CandidateStatus.OPEN,
            close_reason=None,
            content=content,
            created_sequence=min(sequences),
            last_evidence_sequence=max(sequences),
            ai_semantic_revision_count=0,
            evidence=_keys(1, evidence),
        )
        key = candidate.candidate_id.to_string()
        self._by_id[key] = candidate
        self._order.append(key)
        return candidate

    def _replace_content(self, delta: Change) -> None:
        assert delta.target is not None and delta.content is not None
        current = self._target(delta.target.id, delta.target.revision)
        if normalize("NFC", delta.content) == normalize("NFC", current.content):
            raise LedgerViolationError("AMEND/CORRECT 는 기존과 다른 content 만 허용합니다")
        self._store(
            replace(
                current,
                revision=current.revision + 1,
                content=delta.content,
                last_evidence_sequence=max(
                    current.last_evidence_sequence, *_sequences(delta.citations)
                ),
                ai_semantic_revision_count=current.ai_semantic_revision_count + 1,
                evidence=current.evidence | _keys(current.revision + 1, delta.citations),
            )
        )

    def _close(self, delta: Change, reason: CloseReason) -> None:
        assert delta.target is not None
        current = self._target(delta.target.id, delta.target.revision)
        self._store(
            replace(
                current,
                revision=current.revision + 1,
                status=CandidateStatus.CLOSED,
                close_reason=reason,
                last_evidence_sequence=max(
                    current.last_evidence_sequence, *_sequences(delta.citations)
                ),
                ai_semantic_revision_count=current.ai_semantic_revision_count + 1,
                evidence=current.evidence | _keys(current.revision + 1, delta.citations),
            )
        )

    def _resolve(self, delta: Change) -> tuple[tuple[str, int], ...]:
        assert delta.target is not None
        question = self._target(delta.target.id, delta.target.revision)
        if question.kind is not CandidateKind.QUESTION:
            raise LedgerViolationError("RESOLVE target 은 QUESTION 이어야 합니다")
        if not 1 <= len(delta.results) <= 3:
            raise LedgerViolationError("RESOLVE 결과는 1~3개입니다")
        # Question closed revision 은 기존 lastEvidenceSequence 를 유지합니다 (spec).
        self._store(
            replace(
                question,
                revision=question.revision + 1,
                status=CandidateStatus.CLOSED,
                close_reason=CloseReason.RESOLVED,
                ai_semantic_revision_count=question.ai_semantic_revision_count + 1,
            )
        )
        issued: list[tuple[str, int]] = []
        for result in delta.results:
            if result.kind is CandidateKind.QUESTION:
                raise LedgerViolationError("RESOLVE 결과 kind 는 QUESTION 일 수 없습니다")
            created = self._create(result.kind, result.content, result.citations)
            # SUPPORTS 만 세지 않습니다. role 은 간선 라벨이라 어떤 근거든 "건드린 시점"입니다.
            self._store(replace(created, last_evidence_sequence=max(_sequences(result.citations))))
            issued.append(_pair(created))
        return tuple(issued)

    def _reaffirm(self, delta: Change) -> None:
        assert delta.target is not None
        current = self._target(delta.target.id, delta.target.revision)
        fresh = _keys(current.revision, delta.citations) - current.evidence
        if not fresh:
            return  # 전부 재전송이면 no-op. lastEvidenceSequence 도 안 움직입니다.
        added = tuple(
            item.utterance.sequence
            for item in delta.citations
            if (current.revision, item.utterance.segment_id.to_string(), item.role.value) in fresh
        )
        self._store(
            replace(
                current,
                last_evidence_sequence=max(current.last_evidence_sequence, *added),
                evidence=current.evidence | fresh,
            )
        )

    # --- helpers --------------------------------------------------------

    def _target(self, candidate_id: Tsid, expected_revision: int) -> _Candidate:
        current = self._by_id.get(candidate_id.to_string())
        if current is None:
            raise LedgerViolationError(f"모르는 candidate 입니다: {candidate_id.to_string()}")
        if current.status is CandidateStatus.CLOSED:
            raise LedgerViolationError("닫힌 후보는 target 이 될 수 없습니다")
        if current.revision != expected_revision:
            raise LedgerViolationError(
                f"revision 이 다릅니다: 기대 {expected_revision}, 현재 {current.revision}"
            )
        return current

    def _store(self, candidate: _Candidate) -> None:
        self._by_id[candidate.candidate_id.to_string()] = candidate

    def _next_ordinal(self) -> int:
        return max((item.ordinal for item in self._by_id.values()), default=0) + 1
