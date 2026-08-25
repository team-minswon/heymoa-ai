"""분석 접수의 wire 포맷. `analysisId`·`noteId`는 13자 TSID 문자열입니다."""

import re
from collections import Counter
from functools import cached_property
from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import (
    AnyHttpUrl,
    ConfigDict,
    Field,
    StringConstraints,
    WithJsonSchema,
    model_validator,
)

from heymoa.application.dto.analysis_job import AnalysisJob
from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.entities.ledger import (
    CandidateLedger,
    LedgerCandidate,
    LedgerEvidence,
    LedgerRejection,
)
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.domain.value_objects.discard_reason import DiscardReason
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
    EvidenceRole,
)
from heymoa.domain.value_objects.speaker_state import SpeakerState
from heymoa.presentation.schemas.base import Wire

__all__ = [
    "CALLBACK_PATH",
    "CANONICAL_TSID",
    "ID_MAX_LENGTH",
    "AnalysisAcceptedResponse",
    "CandidateLedgerIn",
    "CreateAnalysisRequest",
    "TranscriptSegmentIn",
]

_REPEATED_SLASH = re.compile(r"/{2,}")

Offset = Annotated[int, WithJsonSchema({"type": "integer", "minimum": 0})]
"""발행하는 스키마는 엄격하고 런타임은 관대합니다. 그 비대칭이 의도입니다.

`ge=0`으로 검증까지 걸면 음수 행 하나가 요청 전체를 400으로 만듭니다. 못 쓰는 행은
버리고 나머지로 분석합니다.
"""

CALLBACK_PATH = "/internal/v1/callbacks/analyses/{analysis_id}"
"""계약이 정한 경로 형태입니다. 계약이 바뀌면 이 한 줄만 고칩니다."""

ID_MAX_LENGTH = 32
"""`analysis_results.analysis_id` 컬럼 폭입니다.

여기서 안 막으면 202를 주고 모델을 다 돌린 뒤 저장에서 터집니다. 그러면 heymoa-server는
callback을 영영 못 받습니다.
"""

Id = Annotated[str, StringConstraints(min_length=1, max_length=ID_MAX_LENGTH)]

CANONICAL_TSID = r"^[0-9A-HJKMNP-TV-Z]{13}$"
"""heymoa-server의 callback 경로가 요구하는 모양입니다.

**`analysisId`에만 겁니다.** 다른 식별자를 같이 좁히면 어느 것 때문에 거절됐는지 못 가리고,
지금 실제로 관측된 실패는 이것 하나입니다.
"""

AnalysisId = Annotated[
    str, StringConstraints(min_length=1, max_length=ID_MAX_LENGTH, pattern=CANONICAL_TSID)
]
"""**여기서 막지 않으면 늦게 죽습니다.**

형식이 틀린 값이 202로 접수되고, 모델을 다 부른 뒤(과금), callback이 400으로 죽습니다.
그 회의의 결과는 어디에도 못 가고 워치독이 재요청할 때마다 다시 과금됩니다.
접수에서 거절하면 돈을 안 씁니다.
"""

Revision = Annotated[int, WithJsonSchema({"type": "integer", "minimum": 1})]
LedgerContent = Annotated[str, WithJsonSchema({"type": "string", "minLength": 1, "maxLength": 500})]
"""원장 값은 발행 스키마만 계약대로 엄격하고 런타임은 관대합니다.

**검증까지 걸면 후보 하나가 요청 전체를 400으로 만들고**, 그 400은 그 회의의 요약을
마감시킵니다. 원장은 보조 입력이라 이상하면 통째로 안 쓰면 됩니다.
"""

CallbackUrl = Annotated[AnyHttpUrl, WithJsonSchema({"type": "string", "format": "uri"})]
"""scheme과 host는 이 타입이 봅니다. 스키마는 계약의 모양(`format: uri`)으로 고정합니다.

받아도 되는 출처인지는 라우트가 봅니다. 형식이 맞아도 남의 주소면 안 됩니다.
"""


class TranscriptSegmentIn(Wire):
    """전사 세그먼트 하나입니다.

    못 쓰는 행이어도 예외를 던지지 않습니다. 던지면 행 하나가 요청 전체를 거절시킵니다.
    판정은 도메인이 하고 버리는 것은 요청 수준에서 합니다.
    """

    segment_id: Id = Field(description="전사 세그먼트 id (13자 TSID). 분석 항목의 근거가 됩니다")
    text: str = Field(description="세그먼트 발화 내용. 공백만 있으면 이 행을 버립니다")
    start_ms: Offset = Field(description="세션 시작 기준 offset (밀리초)")
    end_ms: Offset = Field(description="세그먼트 끝 offset. 시작보다 앞서면 이 행을 버립니다")
    speaker: str | None = Field(default=None, description="화자 식별자. 없으면 생략합니다")

    def to_domain(self) -> TranscriptSegment:
        return TranscriptSegment(
            segment_id=self.segment_id,
            text=self.text,
            start_ms=self.start_ms,
            end_ms=self.end_ms,
            speaker=self.speaker,
        )


LEDGER_REQUIRED = frozenset({"snapshot_key", "candidates"})
CANDIDATE_REQUIRED = frozenset(
    {
        "candidate_id",
        "revision",
        "kind",
        "status",
        "close_reason",
        "content",
        "evidence_links",
        "created_sequence",
        "last_evidence_sequence",
        "ai_semantic_revision_count",
    }
)
EVIDENCE_REQUIRED = frozenset({"segment_id", "sequence", "role"})
"""계약이 `required`로 정한 키입니다. **없는 것과 `null`인 것은 다릅니다** — 앞은 보낸 쪽이
계약을 안 지킨 것이고, 뒤는 계약이 허용한 값입니다.
"""


def _absent(model: Wire, required: frozenset[str]) -> bool:
    """계약이 요구한 키가 payload에 **없는가.** 기본값으로 채워진 것은 온 것이 아닙니다."""
    return bool(required - model.model_fields_set)


class LedgerEvidenceIn(Wire):
    """후보가 나온 전사 세그먼트입니다.

    **전부 선택 필드로 둡니다.** 필수로 두면 빠진 키 하나가 요청 전체를 400으로 만들고,
    그 400은 그 회의의 요약을 재시도 없이 마감시킵니다. 없는 것은 아래에서 격리로 봅니다.
    """

    segment_id: Id | None = Field(
        default=None, description="근거가 된 전사 세그먼트 id (13자 TSID)"
    )
    sequence: int | None = Field(default=None, description="그 세그먼트의 노트 안 순번")
    role: EvidenceRole | None = Field(default=None, description="근거의 역할")

    def to_domain(self) -> LedgerEvidence | None:
        """계약이 non-null로 정한 값이 하나라도 비면 `None`입니다.

        **기본값으로 메우지 않습니다.** 메우면 없는 근거가 있는 것처럼 보입니다.
        """
        if self.segment_id is None or self.sequence is None or self.role is None:
            return None
        return LedgerEvidence(segment_id=self.segment_id, sequence=self.sequence, role=self.role)


class LedgerCandidateIn(Wire):
    """회의 중에 판정한 후보 하나입니다."""

    candidate_id: Id | None = Field(default=None, description="후보 id (13자 TSID)")
    revision: Revision | None = Field(
        default=None, description="이 후보의 revision. 내용이 바뀔 때마다 오릅니다"
    )
    kind: CandidateKind | None = Field(default=None, description="후보의 유형")
    status: CandidateStatus | None = Field(default=None, description="열려 있는지 닫혔는지")
    close_reason: CloseReason | None = Field(
        default=None, description="닫힌 사유. 열려 있으면 생략"
    )
    content: LedgerContent | None = Field(default=None, description="후보 본문")
    evidence_links: list[LedgerEvidenceIn] = Field(
        default_factory=list, description="이 후보가 나온 전사 세그먼트"
    )
    created_sequence: int | None = Field(default=None, description="후보가 처음 생긴 순번")
    last_evidence_sequence: int | None = Field(default=None, description="마지막 근거의 순번")
    ai_semantic_revision_count: int | None = Field(
        default=None, description="AI가 의미를 고친 횟수"
    )
    """**렌더에 안 쓰지만 선언은 합니다.** `Wire`가 `extra="forbid"`라 server가 보내는 필드를
    하나라도 빠뜨리면 요청 전체가 400이고, 그 400은 그 회의의 요약을 마감시킵니다.
    """

    @property
    def keys_present(self) -> bool:
        """계약이 요구한 키가 이 후보와 그 근거에 다 있는가. **값은 안 봅니다.**"""
        return not _absent(self, CANDIDATE_REQUIRED) and not any(
            _absent(link, EVIDENCE_REQUIRED) for link in self.evidence_links
        )

    def to_domain(self) -> LedgerCandidate | None:
        """계약이 **non-null로 정한 값**이 하나라도 비면 `None`입니다.

        nullable인 것은 `closeReason`·`createdSequence`·`lastEvidenceSequence`·
        `aiSemanticRevisionCount`뿐입니다. 나머지에 `null`이 오면 그 원장은 우리가 모르는
        규칙으로 만들어진 것이라 통째로 안 씁니다.
        """
        if (
            self.candidate_id is None
            or self.kind is None
            or self.status is None
            or self.revision is None
            or self.content is None
        ):
            return None
        links = [link.to_domain() for link in self.evidence_links]
        if any(link is None for link in links):
            return None
        return LedgerCandidate(
            candidate_id=self.candidate_id,
            revision=self.revision,
            kind=self.kind,
            status=self.status,
            close_reason=self.close_reason,
            content=self.content,
            evidence=tuple(link for link in links if link is not None),
        )


class CandidateLedgerIn(Wire):
    """회의 중에 쌓인 후보 원장입니다.

    **필드가 통째로 없는 것과 `candidates`가 빈 것은 다릅니다.** 앞은 원장을 못 읽었거나
    아직 안 보내는 것이고, 뒤는 읽었는데 후보가 0건인 회의입니다.
    """

    snapshot_key: str | None = Field(
        default=None, description="이 원장이 어느 시점의 것인지 되짚는 값"
    )
    candidates: list[LedgerCandidateIn] = Field(default_factory=list, description="후보 전체")

    def to_domain(self) -> CandidateLedger | None:
        """후보 하나라도 값이 계약과 다르면 **원장 전체가 `None`**입니다."""
        built = [candidate.to_domain() for candidate in self.candidates]
        if any(candidate is None for candidate in built):
            return None
        return CandidateLedger(
            candidates=tuple(c for c in built if c is not None),
            snapshot_key=self.snapshot_key,
        )


class CreateAnalysisRequest(Wire):
    """회의가 끝나면 heymoa-server가 보내는 분석 요청입니다."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "analysisId": "0K9GVJT2C4Q1Z",
                    "noteId": "01JKLMNOPQRST",
                    "callbackUrl": "http://heymoa-server"
                    + CALLBACK_PATH.format(analysis_id="0K9GVJT2C4Q1Z"),
                    "language": "ko",
                    "participants": ["민수", "지원"],
                    "speakerState": "NAMED",
                    "segments": [
                        {
                            "segmentId": "01JSEGMENT001",
                            "text": "배포 스크립트 고치자",
                            "startMs": 0,
                            "endMs": 1200,
                            "speaker": "민수",
                        }
                    ],
                }
            ]
        }
    )

    analysis_id: AnalysisId = Field(
        description="heymoa-server가 발급한 잡 id (13자 TSID). 멱등성 키입니다"
    )
    note_id: Id = Field(description="분석 대상 노트 id (13자 TSID)")
    callback_url: CallbackUrl = Field(
        description=f"결과를 POST할 heymoa-server URL (경로는 {CALLBACK_PATH})"
    )
    language: str | None = Field(default=None, description="전사 언어 코드 (예: ko, en)")
    participants: list[str] = Field(default_factory=list, description="참석자 표시 이름 목록")
    speaker_state: SpeakerState = Field(
        default=SpeakerState.NONE,
        description="화자 정보의 수준. 없으면 NONE — 화자 분리 전의 heymoa-server는 안 보냅니다",
    )
    """**선택 필드여야 합니다.** 필수로 두면 이 변경을 먼저 배포하는 순간 옛 server의 요청이
    전부 400이 되고, `Wire`가 `extra="forbid"`라 반대로 두면 server를 먼저 배포할 때 같은 일이
    납니다. 기본값이 있어야 **ai를 먼저 배포**할 수 있습니다.

    그리고 그 400은 보통의 400이 아닙니다 — server의 `AnalysisDispatchHandler`가 400 하나만
    확정 실패로 보고 **재시도 없이 그 회의의 요약을 마감합니다.**
    """
    candidate_ledger: CandidateLedgerIn | None = Field(
        default=None, description="회의 중에 쌓인 후보 원장. 보조 입력이라 없어도 분석은 됩니다"
    )
    """**선택 필드여야 합니다.** 필수로 두면 옛 server의 요청이 전부 400이 되고, 그 400은
    `AnalysisDispatchHandler`가 재시도 없이 그 회의의 요약을 마감시킵니다. `Wire`가
    `extra="forbid"`라 **ai를 먼저 배포**해야 하는 것도 `speaker_state`와 같습니다.
    """

    segments: list[TranscriptSegmentIn] = Field(
        min_length=1, description="전사 세그먼트 전체 (시간순)"
    )
    """계약이 `minItems: 1`로 정했습니다. 우리가 임의로 엄격한 것이 아닙니다.

    풀려면 계약을 먼저 고쳐야 하고, 안 그러면 계약 대조 테스트가 빨개집니다.
    """

    @model_validator(mode="after")
    def _require_usable_segment(self) -> "CreateAnalysisRequest":
        """행은 왔는데 전부 못 쓰는 경우입니다.

        `segments`의 `min_length`와 다른 메시지를 냅니다. 같은 말로 묶으면 server 로그만
        보고 무엇을 고쳐야 하는지 못 가립니다. 전자는 STT 품질, 후자는 전사가 통째로
        안 붙은 것입니다.
        """
        if not any(segment.usable for segment in self.spoken):
            raise ValueError("쓸 수 있는 전사 세그먼트가 하나도 없다")
        return self

    @model_validator(mode="after")
    def _check_callback_path(self) -> "CreateAnalysisRequest":
        """경로가 계약과 다르면 notifier가 404를 받아 성공도 실패도 유실됩니다.

        출처는 라우트가 봅니다. 여기서는 경로만 봅니다. 경로에 `analysisId`가 박혀 있어
        payload만으로 판정됩니다.

        중복 슬래시는 표기 차이로 보고 흡수합니다. 설정 끝의 슬래시 하나로 회의 분석이
        통째로 죽는 것은 과합니다. 접두사가 붙은 경로(`/api/internal/...`)는 거절합니다.
        표기 차이가 아니라 다른 배포 형태입니다.
        """
        parts = urlsplit(str(self.callback_url))
        normalized = _REPEATED_SLASH.sub("/", parts.path)
        expected = CALLBACK_PATH.format(analysis_id=self.analysis_id)
        if normalized != expected or parts.query or parts.fragment:
            # 값을 메시지에 안 넣습니다. 이 문구는 400 본문이자 경고 로그로 나가고, 이
            # 분기에 온 URL은 query를 달고 있을 가능성이 높습니다.
            raise ValueError("callback 경로가 계약과 다르다")
        self.callback_url = AnyHttpUrl(urlunsplit(parts._replace(path=normalized)))
        return self

    @cached_property
    def spoken(self) -> tuple[TranscriptSegment, ...]:
        """도메인 어휘로 옮긴 행 전부입니다. 못 쓰는 것도 들어 있습니다.

        검증과 로그와 잡이 같은 것을 봅니다. 자리마다 다시 옮기면 판정이 갈립니다.
        """
        return tuple(segment.to_domain() for segment in self.segments)

    def discarded(self) -> Counter[DiscardReason]:
        """버린 행을 사유별로 셉니다. 라우트가 로그에 남깁니다.

        조용히 버리면 전사가 왜 짧아졌는지 나중에 아무도 못 밝힙니다.
        """
        return Counter(
            reason for segment in self.spoken if (reason := segment.discard_reason) is not None
        )

    def to_job(self, callback: CallbackTarget) -> AnalysisJob:
        """못 쓰는 행을 뺀 것만 넘깁니다. 순서는 `Transcript`가 세웁니다."""
        return AnalysisJob(
            analysis_id=self.analysis_id,
            note_id=self.note_id,
            transcript=Transcript(
                segments=tuple(segment for segment in self.spoken if segment.usable),
                language=self.language,
                participants=tuple(self.participants),
                speaker_state=self.speaker_state,
            ),
            callback=callback,
            ledger=self.ledger(),
        )

    def ledger(self) -> CandidateLedger | None:
        """**쓸 수 있을 때만** 원장을 넘깁니다.

        이 전사와 안 맞는 원장은 없는 셈 칩니다. 거절하지 않는 이유는 원장이 보조 입력이라
        그것 하나 때문에 회의 요약이 통째로 사라지면 안 되기 때문입니다. 버린 사실은
        라우트가 로그로 남깁니다.
        """
        return None if self.candidate_ledger is None else self.ledger_outcome()[0]

    def ledger_outcome(self) -> tuple[CandidateLedger | None, LedgerRejection | None]:
        """쓸 원장과, 안 쓴다면 그 사유입니다. 라우트가 사유를 로그에 싣습니다."""
        if self.candidate_ledger is None:
            return None, None
        # **계약이 required로 정한 키가 빠진 것은 격리 사유입니다.** 400으로 만들지 않습니다 —
        # 그 400은 그 회의의 요약을 재시도 없이 마감시킵니다. 명시적 `null`과 `[]`은 정상입니다.
        if _absent(self.candidate_ledger, LEDGER_REQUIRED) or not all(
            candidate.keys_present for candidate in self.candidate_ledger.candidates
        ):
            return None, LedgerRejection.MISSING_FIELD
        # 키는 다 왔는데 계약이 non-null로 정한 자리에 `null`이 온 경우입니다.
        # **기본값으로 메우지 않습니다** — 메우면 없는 근거가 있는 것처럼 보입니다.
        ledger = self.candidate_ledger.to_domain()
        if ledger is None:
            return None, LedgerRejection.MALFORMED_FIELD
        spoken = {segment.segment_id for segment in self.spoken if segment.usable}
        rejection = ledger.rejection(spoken)
        return (None, rejection) if rejection else (ledger, None)


class AnalysisAcceptedResponse(Wire):
    """202 본문입니다. 결과는 여기 담기지 않고 `callbackUrl`로 갑니다."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"analysisId": "0K9GVJT2C4Q1Z", "status": "ACCEPTED"}]}
    )

    analysis_id: str = Field(description="요청에 담겨 온 잡 id를 그대로 돌려줍니다")
    status: Literal["ACCEPTED"] = "ACCEPTED"
