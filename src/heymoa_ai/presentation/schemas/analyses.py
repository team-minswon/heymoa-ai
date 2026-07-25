"""server → 우리 요청의 wire 포맷. analysisId·noteId는 13자 TSID 문자열입니다."""

from typing import Literal
from urllib.parse import urlparse, urlsplit

from pydantic import Field, field_validator, model_validator

from heymoa_ai.application.dto.analysis import AnalysisJob, JobSegment
from heymoa_ai.presentation.schemas.base import Wire

__all__ = ["AnalysisAcceptedResponse", "CreateAnalysisRequest", "TranscriptSegmentIn"]

CALLBACK_PATH = "/internal/v1/callbacks/analyses/{analysis_id}"
"""callbackUrl의 경로 형태. 계약(`../docs` origin/main `contracts/openapi3-ai.yml`)이 원본입니다.

계약이 바뀌면 이 상수 한 줄만 고칩니다. Field description·예시·검증이 모두 여기서 나옵니다.
"""

ID_MAX_LENGTH = 32
"""`analysis_results.analysis_id` 컬럼 폭과 맞춥니다.

여기서 안 막으면 202를 주고 LLM을 다 돌린 뒤 저장에서 터집니다. 그 예외는 소비자가
로그로만 남기므로 heymoa-server는 callback을 영영 못 받습니다.
"""


class TranscriptSegmentIn(Wire):
    """전사 세그먼트 하나입니다."""

    text: str = Field(description="세그먼트 발화 내용. 공백만 있으면 거절합니다")
    startMs: int = Field(ge=0, description="세션 시작 기준 offset (밀리초)")  # noqa: N815 — 계약이 camelCase입니다
    endMs: int = Field(ge=0, description="세그먼트 끝 offset. startMs보다 앞설 수 없습니다")  # noqa: N815
    speaker: str | None = Field(default=None, description="화자 식별자. 없으면 생략합니다")

    @field_validator("text")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        """공백만 있는 세그먼트는 전사가 아닙니다. LLM까지 보내면 비용만 듭니다."""
        if not value.strip():
            raise ValueError("빈 세그먼트")
        return value

    @model_validator(mode="after")
    def _check_span(self) -> "TranscriptSegmentIn":
        """끝이 시작보다 앞이면 전사가 깨진 겁니다. 각각 0 이상인지만 봐서는 못 잡습니다."""
        if self.endMs < self.startMs:
            raise ValueError(f"endMs({self.endMs})가 startMs({self.startMs})보다 앞이다")
        return self


class CreateAnalysisRequest(Wire):
    """회의 종료 후 heymoa-server가 보내는 분석 요청입니다."""

    model_config = Wire.model_config | {
        "json_schema_extra": {
            "examples": [
                {
                    "analysisId": "01JABCDEFGHIJ",
                    "noteId": "01JKLMNOPQRST",
                    "callbackUrl": "http://heymoa-server"
                    + CALLBACK_PATH.format(analysis_id="01JABCDEFGHIJ"),
                    "language": "ko",
                    "participants": ["민수", "지원"],
                    "segments": [
                        {
                            "text": "배포 스크립트 고치자",
                            "startMs": 0,
                            "endMs": 1200,
                            "speaker": "민수",
                        }
                    ],
                }
            ]
        }
    }

    analysisId: str = Field(  # noqa: N815
        min_length=1,
        max_length=ID_MAX_LENGTH,
        description="heymoa-server가 발급한 잡 id (13자 TSID). 멱등성 키입니다",
    )
    noteId: str = Field(  # noqa: N815
        min_length=1, max_length=ID_MAX_LENGTH, description="분석 대상 노트 id (13자 TSID)"
    )
    callbackUrl: str = Field(  # noqa: N815
        description=f"결과를 POST할 heymoa-server URL (경로는 {CALLBACK_PATH})"
    )
    language: str | None = Field(default=None, description="전사 언어 코드 (예: ko, en)")
    participants: list[str] = Field(default_factory=list, description="참석자 표시 이름 목록")
    segments: list[TranscriptSegmentIn] = Field(
        min_length=1, description="전사 세그먼트 전체 (시간순). 비어 있으면 분석할 게 없습니다"
    )

    @field_validator("callbackUrl")
    @classmethod
    def _require_http_url(cls, value: str) -> str:
        """여기서 안 막으면 202를 주고 분석까지 끝낸 뒤 발송에서 터집니다.

        그 예외는 소비자가 로그로만 남기므로 server는 성공도 실패도 못 받습니다.
        """
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"http(s) 절대 URL이 아니다: {value!r}")
        return value

    @model_validator(mode="after")
    def _check_callback_path(self) -> "CreateAnalysisRequest":
        """경로·analysisId가 계약과 다르면 notifier가 404를 받아 성공·실패 callback이 모두 유실됩니다.

        origin은 라우트(APP-160)가 봅니다. 여기선 경로가 계약대로인지만 봅니다 — 경로에
        analysisId가 박혀 있어 payload만으로 판정됩니다. query·fragment가 붙으면 계약이
        고정한 URL 형태를 벗어나므로 거절합니다.
        """
        parts = urlsplit(self.callbackUrl)
        expected = CALLBACK_PATH.format(analysis_id=self.analysisId)
        if parts.path != expected or parts.query or parts.fragment:
            raise ValueError(f"callback 경로가 계약과 다르다: {self.callbackUrl!r}")
        return self

    def to_job(self) -> AnalysisJob:
        return AnalysisJob(
            analysis_id=self.analysisId,
            note_id=self.noteId,
            callback_url=self.callbackUrl,
            language=self.language,
            participants=tuple(self.participants),
            # 순서가 어긋난 전사를 그대로 넘기면 LLM이 뒤섞인 대화를 읽습니다. 거절하지 않고
            # 정렬하는 이유는 화자가 겹치는 구간에서 순서가 흔들리는 게 정상이기 때문입니다.
            segments=tuple(
                JobSegment(text=s.text, start_ms=s.startMs, end_ms=s.endMs, speaker=s.speaker)
                for s in sorted(self.segments, key=lambda s: (s.startMs, s.endMs))
            ),
        )


class AnalysisAcceptedResponse(Wire):
    """202 본문입니다. 결과는 여기 담기지 않고 callbackUrl로 갑니다."""

    model_config = Wire.model_config | {
        "json_schema_extra": {"examples": [{"analysisId": "01JABCDEFGHIJ", "status": "ACCEPTED"}]}
    }

    analysisId: str = Field(description="요청에 담겨 온 잡 id를 그대로 돌려줍니다")  # noqa: N815
    status: Literal["ACCEPTED"] = "ACCEPTED"
