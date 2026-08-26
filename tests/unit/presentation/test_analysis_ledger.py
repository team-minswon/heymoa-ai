"""요청에 실려 온 원장이 잡으로 넘어가는 자리입니다."""

from typing import Any

import pytest
from pydantic import ValidationError

from heymoa.application.identifiers import tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.presentation.schemas.analysis import CANONICAL_TSID, CreateAnalysisRequest

TARGET = CallbackTarget(url="http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z", token="")

BASE: dict[str, Any] = {
    "analysisId": "0K9GVJT2C4Q1Z",
    "noteId": "01JNOTE000001",
    "callbackUrl": "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z",
    "segments": [
        {"segmentId": "01JSEG0000000", "text": "목요일에 배포하자", "startMs": 0, "endMs": 1200}
    ],
}


def _ledger(segment_id: str = "01JSEG0000000", **overrides: Any) -> dict[str, Any]:
    candidate: dict[str, Any] = {
        "candidateId": "01JCAND000001",
        "revision": 9,
        "kind": "DECISION",
        "status": "OPEN",
        "closeReason": None,
        "content": "목요일에 배포한다",
        "evidenceLinks": [{"segmentId": segment_id, "sequence": 1, "role": "SUPPORTS"}],
        "createdSequence": 1,
        "lastEvidenceSequence": 1,
        "aiSemanticRevisionCount": 0,
        **overrides,
    }
    return {"snapshotKey": "snapshot-a", "candidates": [candidate]}


def _job(payload: dict[str, Any]) -> Any:
    return CreateAnalysisRequest.model_validate(payload).to_job(TARGET)


def test_원장이_없으면_잡에도_없다() -> None:
    """실시간 lane이 아직 안 켜졌거나 멈춘 회의입니다. 분석은 그대로 됩니다."""
    assert _job(BASE).ledger is None


def test_후보가_0건인_원장은_없는_것과_다르다() -> None:
    """읽었는데 후보가 없는 회의입니다. 못 읽은 것과 구분해야 A/B에서 갈립니다."""
    job = _job({**BASE, "candidateLedger": {"snapshotKey": "snapshot-a", "candidates": []}})

    assert job.ledger is not None


def test_snapshot_key를_그대로_들고_간다() -> None:
    assert _job({**BASE, "candidateLedger": _ledger()}).ledger.snapshot_key == "snapshot-a"


def test_이_전사_밖을_가리키는_원장은_버린다() -> None:
    """거절하지 않습니다. 원장 하나 때문에 회의 요약이 통째로 사라지면 안 됩니다."""
    job = _job({**BASE, "candidateLedger": _ledger(segment_id="01JSEGABSENT0")})

    assert job.ledger is None


def test_전사만_있는_요청은_그대로_202가_된다() -> None:
    """원장을 버려도 요청은 유효합니다."""
    job = _job({**BASE, "candidateLedger": _ledger(segment_id="01JSEGABSENT0")})

    assert len(job.transcript.segments) == 1


def test_head_필드를_더_보내도_받는다() -> None:
    """`extra="forbid"`라 선언 안 한 필드가 오면 400이고, 그 400은 요약을 마감시킵니다."""
    extended = _ledger(createdSequence=1, lastEvidenceSequence=2, aiSemanticRevisionCount=0)

    assert _job({**BASE, "candidateLedger": extended}).ledger is not None


REQUIRED_CANDIDATE_KEYS = (
    "candidateId",
    "revision",
    "kind",
    "status",
    "closeReason",
    "content",
    "evidenceLinks",
    "createdSequence",
    "lastEvidenceSequence",
    "aiSemanticRevisionCount",
)


def _full(**overrides: Any) -> dict[str, Any]:
    candidate = {
        "candidateId": "01JCAND000001",
        "revision": 9,
        "kind": "DECISION",
        "status": "OPEN",
        "closeReason": None,
        "content": "목요일에 배포한다",
        "evidenceLinks": [{"segmentId": "01JSEG0000000", "sequence": 1, "role": "SUPPORTS"}],
        "createdSequence": 1,
        "lastEvidenceSequence": 1,
        "aiSemanticRevisionCount": 0,
        **overrides,
    }
    return {"snapshotKey": "snapshot-a", "candidates": [candidate]}


@pytest.mark.parametrize("missing", REQUIRED_CANDIDATE_KEYS)
def test_계약이_요구한_키가_빠지면_원장을_안_쓴다(missing: str) -> None:
    """**없는 것과 `null`인 것은 다릅니다.** 앞은 보낸 쪽이 계약을 안 지킨 것입니다."""
    ledger = _full()
    del ledger["candidates"][0][missing]

    assert _job({**BASE, "candidateLedger": ledger}).ledger is None


@pytest.mark.parametrize("missing", ("snapshotKey", "candidates"))
def test_원장_봉투의_키가_빠져도_안_쓴다(missing: str) -> None:
    ledger = _full()
    del ledger[missing]

    assert _job({**BASE, "candidateLedger": ledger}).ledger is None


def test_근거의_키가_빠져도_400이_아니라_격리다() -> None:
    """필수로 두면 빠진 키 하나가 요청 전체를 400으로 만들고 그 회의가 마감됩니다."""
    ledger = _full(evidenceLinks=[{"segmentId": "01JSEG0000000", "sequence": 1}])

    assert _job({**BASE, "candidateLedger": ledger}).ledger is None


def test_명시적_null과_빈_배열은_정상이다() -> None:
    """계약이 허용한 값입니다. 빠진 것과 같게 다루면 정상 원장을 버립니다."""
    ledger = _full(closeReason=None, evidenceLinks=[], createdSequence=None)

    assert _job({**BASE, "candidateLedger": ledger}).ledger is not None


@pytest.mark.parametrize(
    "bad",
    (
        "01JSTACK000001",  # 14자 — 실제로 관측된 실패입니다
        "0K9GVJT2C4Q1",  # 12자
        "0k9gvjt2c4q1z",  # 소문자
        "0K9GVJT2C4Q1I",  # TSID가 안 쓰는 글자(I)
        "ZK9GVJT2C4Q1Z",  # 첫 글자가 F를 넘음 — 13자 TSID로는 안 나오는 값
        "",
    ),
)
def test_형식이_틀린_analysis_id는_접수에서_거절한다(bad: str) -> None:
    """**여기서 막지 않으면 모델을 다 부른 뒤 callback이 400으로 죽습니다.**

    실제 스택에서 14자 id가 202로 통과하고 4.2초짜리 모델 호출을 마친 뒤 죽는 것을 봤습니다.
    """
    payload = {
        **BASE,
        "analysisId": bad,
        "callbackUrl": f"http://server/internal/v1/callbacks/analyses/{bad}",
    }

    with pytest.raises(ValidationError):
        CreateAnalysisRequest.model_validate(payload)


def test_canonical_tsid는_그대로_받는다() -> None:
    assert CreateAnalysisRequest.model_validate(BASE).analysis_id == BASE["analysisId"]


def test_발행하는_스키마가_런타임과_같은_패턴을_싣는다() -> None:
    """**런타임 거절만 보면 발행 스키마가 갈려도 안 보입니다.**

    생성 클라이언트는 발행 스키마를 봅니다. 그것이 더 느슨하면 우리가 거절할 값을 만들어
    보내고, 그 요청은 202도 못 받습니다.
    """
    schema = CreateAnalysisRequest.model_json_schema()

    assert schema["properties"]["analysisId"]["pattern"] == CANONICAL_TSID


def test_접수_패턴이_실제_파서와_같은_것을_쓴다() -> None:
    """**계약에는 `pattern`이 없습니다.** `minLength/maxLength`와 "13자 TSID"라는 설명뿐이라
    모양을 우리가 좁혔고, 그러면 좁힌 것이 파서와 갈릴 수 있습니다. 실제로 갈려 있었습니다 —
    접수는 `Z…`를 받고 파서는 거절했습니다.
    """
    assert CANONICAL_TSID == tsid.CANONICAL_TSID


NON_NULL_CANDIDATE_KEYS = ("candidateId", "revision", "kind", "status", "content")


@pytest.mark.parametrize("field", NON_NULL_CANDIDATE_KEYS)
def test_계약이_non_null로_정한_자리에_null이_오면_원장을_안_쓴다(field: str) -> None:
    """**키가 있는 것과 값이 온 것은 다릅니다.**

    `null`을 기본값으로 메우면 없는 근거가 있는 것처럼 보이고, 그대로 쓰면 요청이 500이 됩니다.
    """
    ledger = _full()
    ledger["candidates"][0][field] = None

    assert _job({**BASE, "candidateLedger": ledger}).ledger is None


@pytest.mark.parametrize("field", ("segmentId", "sequence", "role"))
def test_근거의_값이_null이면_원장을_안_쓴다(field: str) -> None:
    ledger = _full()
    ledger["candidates"][0]["evidenceLinks"][0][field] = None

    assert _job({**BASE, "candidateLedger": ledger}).ledger is None


def test_nullable로_정한_자리의_null은_그대로_받는다() -> None:
    """`closeReason`·`createdSequence`·`lastEvidenceSequence`·`aiSemanticRevisionCount`뿐입니다."""
    ledger = _full(
        closeReason=None,
        createdSequence=None,
        lastEvidenceSequence=None,
        aiSemanticRevisionCount=None,
    )

    assert _job({**BASE, "candidateLedger": ledger}).ledger is not None


@pytest.mark.parametrize(
    ("field", "unknown"),
    (
        ("kind", "NEW_KIND"),
        ("status", "ARCHIVED"),
        ("closeReason", "MERGED_ELSEWHERE"),
    ),
)
def test_모르는_enum_값은_400이_아니라_격리다(field: str, unknown: str) -> None:
    """**server가 kind를 하나 늘리면 우리가 그 회의를 통째로 잃습니다.**

    원장은 보조 입력이라 이상하면 안 쓰면 그만인데, enum을 그대로 선언하면 후보 하나가
    요청 전체를 400으로 만듭니다. 그 400은 전사만으로 했어야 할 분석까지 마감시킵니다.
    """
    ledger = _ledger(**{field: unknown})

    assert _job({**BASE, "candidateLedger": ledger}).ledger is None


def test_모르는_enum_값이어도_202는_준다() -> None:
    """격리가 요청 거절이 되면 안 됩니다. 접수는 그대로 되고 원장만 빠집니다."""
    payload = {**BASE, "candidateLedger": _ledger(kind="NEW_KIND")}

    assert CreateAnalysisRequest.model_validate(payload).analysis_id == BASE["analysisId"]


def test_모르는_근거_역할도_격리다() -> None:
    ledger = _ledger()
    ledger["candidates"][0]["evidenceLinks"][0]["role"] = "MENTIONS"

    assert _job({**BASE, "candidateLedger": ledger}).ledger is None


def test_아는_enum_값은_그대로_통과한다() -> None:
    """격리가 넓으면 정상 원장까지 조용히 버립니다."""
    assert _job({**BASE, "candidateLedger": _ledger()}).ledger is not None
