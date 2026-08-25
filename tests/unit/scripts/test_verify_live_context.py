"""검증기의 판정입니다. **✗를 찍고 0으로 끝나면 아무것도 못 막습니다.**"""

from pathlib import Path

import pytest
from scripts.verify_live_context import (
    SEGMENT_QUERY,
    SPEAKER_QUERY,
    Candidate,
    _apply,
    _read_rows,
    _verdict,
    private_runtime_failure,
    quality_failures,
    shrunk_sections,
    speaker_context,
)

from heymoa.application.dto.live_context import CreateDelta, RenderedLine, ResolvedEvidence
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.entities.analysis import AnalysisResult, MeetingItem
from heymoa.domain.value_objects.live_context import CandidateKind, EvidenceRole, LineSource
from heymoa.domain.value_objects.speaker_state import SpeakerState
from tests.evaluation.analysis.loading import build_transcript


def _result(**sections: int) -> AnalysisResult:
    return AnalysisResult(
        sections={
            key: tuple(MeetingItem(content=f"{key}-{i}") for i in range(count))
            for key, count in sections.items()
        }
    )


def test_줄어든_섹션을_집어낸다() -> None:
    """원장을 더했더니 요약이 좁아지는 실패가 실제로 있었습니다."""
    shrunk = shrunk_sections(_result(decisions=7), _result(decisions=2))

    assert shrunk == {"decisions": (7, 2)}


def test_늘어난_것은_실패가_아니다() -> None:
    assert shrunk_sections(_result(decisions=2), _result(decisions=7)) == {}


def test_섹션이_통째로_빠진_것도_줄어든_것이다() -> None:
    """키가 없는 것과 빈 목록은 다르지만, 사용자에게는 둘 다 사라진 것입니다."""
    assert shrunk_sections(_result(decisions=3), _result(overview=1)) == {"decisions": (3, 0)}


def test_항목_수가_줄어도_핵심_명제가_남으면_통과한다() -> None:
    assert _verdict(_result(decisions=7), _result(decisions=6), ())


def test_항목_수가_같아도_핵심_명제가_빠지면_실패한다() -> None:
    assert not _verdict(_result(decisions=7), _result(decisions=7), ("decisions_present",))


def test_합성_케이스의_다섯_경로_결정_누락을_집어낸다() -> None:
    raw = {
        "segments": [["민수", "Redis rollback과 다섯 경로 QA를 결정합니다."]],
        "language": "ko",
        "participants": ["민수"],
    }
    transcript = build_transcript(raw)
    result = AnalysisResult(
        sections={
            "overview": (MeetingItem("PayGuard Redis rollback"),),
            "action_items": tuple(MeetingItem(f"Redis 확인 {index}") for index in range(5)),
            "decisions": (MeetingItem("Redis rollback"),),
        }
    )
    expect = {
        "action_items": "present",
        "min_action_lines": 5,
        "must_mention": ["PayGuard", "Redis", ["rollback", "롤백"]],
        "must_not_mention": ["캠핑"],
        "decisions_must_mention": [
            "Redis",
            ["rollback", "롤백"],
            ["다섯 경로", "5개 경로", "5가지 경로"],
        ],
        "unknown_names": ["철수", "영희"],
    }

    assert "decisions_present" in quality_failures(result, transcript, expect)

    with_qa = AnalysisResult(
        sections={
            **result.sections,
            "decisions": (MeetingItem("Redis rollback과 다섯 경로 QA"),),
        }
    )
    assert "decisions_present" not in quality_failures(with_qa, transcript, expect)


def test_DB_전사도_기대값_없는_공통_규칙을_적용한다() -> None:
    """실전사는 정답 문장이 없어도 형식·근거 규칙까지 건너뛰면 안 됩니다."""
    transcript = build_transcript(
        {"segments": [[None, "배포 기준을 확정했습니다."]], "language": "ko", "participants": []}
    )
    result = AnalysisResult(
        sections={
            "overview": (MeetingItem("배포 기준을 확정했습니다"),),
            "action_items": (),
            "decisions": (MeetingItem("배포 기준을 정해야 합니다"),),
        }
    )

    assert quality_failures(result, transcript, None) == (
        "decisions_are_not_todos",
        "evidence_coverage",
    )


def _segment_row(label: str | None = None) -> tuple[object, ...]:
    """`SEGMENT_QUERY`가 내는 순서입니다."""
    return ("0K9GVJT2C4Q1Z", 1, "배포합시다", 1000, 1900, label)


def _speaker_row(
    stage: str = "MAPPED",
    outcome: str | None = None,
    label: str | None = "S1",
    assigned: str | None = None,
) -> tuple[object, ...]:
    """`SPEAKER_QUERY`가 내는 순서입니다."""
    return (stage, outcome, label, assigned)


def test_실시간_입력에는_화자_접두가_없다() -> None:
    """**snapshot 계약이 화자를 뺍니다.** 접두를 붙이면 실제보다 많은 정보를 준 채로 잽니다."""
    segments, _, _ = _read_rows([_segment_row(label="S1")], {"S1": "민수"})

    assert segments[0].text == "배포합시다"


def test_종료_분석에는_화자가_별도_필드로_간다() -> None:
    _, _, speakers = _read_rows([_segment_row(label="S1")], {"S1": "민수"})

    assert speakers[1] == "민수"


def test_미배정_라벨도_화자_이름을_받는다() -> None:
    """server가 `assignedName ?: "화자 ${label}"`로 채웁니다."""
    state, names = speaker_context([_speaker_row(label="S1")])

    assert names == {"S1": "화자 S1"} and state is SpeakerState.LABELED


def test_배정이_하나라도_있으면_NAMED다() -> None:
    rows = [_speaker_row(label="S1"), _speaker_row(label="S2", assigned="지원")]

    assert speaker_context(rows)[0] is SpeakerState.NAMED


def test_화자분리가_안_끝났으면_NONE이고_이름이_없다() -> None:
    """label이 남아 있어도 production은 `NONE`으로 보냅니다."""
    assert speaker_context([_speaker_row(stage="SUBMITTED")]) == (SpeakerState.NONE, {})


def test_화자분리가_실패했으면_NONE이다() -> None:
    """`AWAITING_REVIEW + FAILED`가 정상 조합이라 단계만 보면 실패가 성공으로 보입니다."""
    failed = _speaker_row(stage="AWAITING_REVIEW", outcome="FAILED")

    assert speaker_context([failed]) == (SpeakerState.NONE, {})


def test_화자가_하나도_없으면_NONE이다() -> None:
    assert speaker_context([_speaker_row(label=None)]) == (SpeakerState.NONE, {})


def test_실제_시각을_그대로_보존한다() -> None:
    """`sequence * 1000`으로 지어내면 화면과 근거가 어긋납니다."""
    _, times, _ = _read_rows([_segment_row()], {})

    assert times[1] == (1000, 1900)


def test_시각이_비면_숨기지_않고_드러낸다() -> None:
    """DB가 NOT NULL이라 null이 오면 우리가 모르는 상태입니다."""
    broken = ("0K9GVJT2C4Q1Z", 1, "배포합시다", None, 1900, None)

    with pytest.raises(TypeError):
        _read_rows([broken], {})


def test_화자_배정_join은_화자_문맥_조회에만_있다() -> None:
    """V27의 실제 컬럼입니다. `note_participant_id`면 AWS에서 undefined_column입니다.

    전사 조회는 배정을 안 봅니다 — 화자는 화자 문맥이 정합니다.
    """
    assert "a.participant_id" in SPEAKER_QUERY and "participant" not in SEGMENT_QUERY


def test_화자_문맥은_분리_작업_상태를_본다() -> None:
    """segment에 붙은 label만 보면 끝나지 않은 회의를 `LABELED`로 착각합니다."""
    assert "diarization_jobs" in SPEAKER_QUERY


def test_harness가_실제_배포와_같은_문맥_폭을_쓴다() -> None:
    """**회의 전체를 주면 평가가 거짓이 됩니다.**"""
    source = Path("scripts/verify_live_context.py").read_text(encoding="utf-8")

    assert "batch[0].sequence - MAX_CONTEXT_SEGMENTS" in source


PRIVATE_OK = {
    "LANGFUSE_PUBLIC_KEY": "",
    "LANGFUSE_SECRET_KEY": "",
    "LANGFUSE_ENVIRONMENT": "private-eval",
}


def test_추적이_닫혀_있으면_통과한다() -> None:
    assert private_runtime_failure(PRIVATE_OK) is None


@pytest.mark.parametrize("key", ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"))
def test_langfuse_key가_남아_있으면_실행하지_않는다(key: str) -> None:
    """`.env`를 source하면 key가 같이 올라옵니다. 그대로 돌면 회의 원문이 trace로 나갑니다."""
    assert private_runtime_failure({**PRIVATE_OK, key: "pk-live-…"}) is not None


def test_환경이_private_eval이_아니면_실행하지_않는다() -> None:
    assert private_runtime_failure({**PRIVATE_OK, "LANGFUSE_ENVIRONMENT": "development"})


@pytest.mark.parametrize("flag", ("LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING"))
def test_다른_추적_스위치도_막는다(flag: str) -> None:
    assert private_runtime_failure({**PRIVATE_OK, flag: "true"}) is not None


def _create(kind: CandidateKind, content: str, *pairs: tuple[int, EvidenceRole]) -> CreateDelta:
    return CreateDelta(
        output_ordinal=0,
        result_kind=kind,
        content=content,
        evidence=tuple(_ev(seq, role) for seq, role in pairs),
        context_anchors=(),
    )


def _ev(sequence: int, role: EvidenceRole = EvidenceRole.SUPPORTS) -> ResolvedEvidence:
    line = RenderedLine(
        line=sequence,
        source=LineSource.BATCH,
        segment_id=parse_tsid("0K9GVJT2C4Q1Z"),
        sequence=sequence,
        start_offset=0,
        end_offset=1,
        rendered_text_hash="0" * 64,
    )
    return ResolvedEvidence(role=role, line=line)


def test_생성은_SUPPORTS_최소를_created로_쓴다() -> None:
    """**batch 끝이 아닙니다.** server가 저장하는 값과 달라지면 그 원장으로 잰 품질이 거짓입니다."""
    ledger: list[Candidate] = []

    _apply(ledger, _create(CandidateKind.DECISION, "배포한다", (7, EvidenceRole.SUPPORTS)), 99)

    assert ledger[0].created == 7


def test_생성은_모든_근거의_최대를_last로_쓴다() -> None:
    ledger: list[Candidate] = []
    delta = _create(
        CandidateKind.DECISION,
        "배포한다",
        (7, EvidenceRole.SUPPORTS),
        (9, EvidenceRole.REFERENCES),
    )

    _apply(ledger, delta, 99)

    assert ledger[0].last == 9
