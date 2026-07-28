"""server → 우리 요청의 wire 포맷. analysisId·noteId는 13자 TSID 문자열입니다."""

import re
from collections import Counter
from typing import Any, Literal
from urllib.parse import urlparse, urlsplit, urlunsplit

from pydantic import Field, field_validator, model_validator

from heymoa_ai.application.dto.analysis import AnalysisJob, JobSegment
from heymoa_ai.presentation.schemas.base import Wire

__all__ = ["AnalysisAcceptedResponse", "CreateAnalysisRequest", "TranscriptSegmentIn"]

BLANK_TEXT = "빈 세그먼트"
NEGATIVE_OFFSET = "음수 offset"
REVERSED_SPAN = "시각 역전"
"""폐기 사유입니다. 로그에서 사유별로 세므로 문구가 바뀌면 집계가 끊깁니다."""

_REPEATED_SLASH = re.compile(r"/{2,}")

NON_NEGATIVE: dict[str, Any] = {"minimum": 0}
"""**발행하는 스키마는 계약대로 엄격하고, 런타임은 관대합니다.** 그 비대칭이 의도입니다.

계약(`TranscriptSegment.startMs/endMs`)이 `minimum: 0`이라 우리 OpenAPI도 그대로 내야
합니다 — server가 무엇을 보내야 하는지는 안 바뀌었습니다. 하지만 `ge=0`으로 **검증**까지
걸면 음수 행 하나가 요청 전체를 400으로 만들고, 그게 APP-195가 없앤 실패 모드입니다.

그래서 제약은 문서에만 싣고 판정은 `unusable_reason()`이 합니다. 계약을 어긴 행은
받아서 버립니다.
"""

CALLBACK_PATH = "/internal/v1/callbacks/analyses/{analysis_id}"
"""callbackUrl의 경로 형태. 계약(`../docs` origin/main `develop/MVP1/contracts/openapi3-ai.yml`)이 원본입니다.

계약이 바뀌면 이 상수 한 줄만 고칩니다. Field description·예시·검증이 모두 여기서 나옵니다.
"""

ID_MAX_LENGTH = 32
"""`analysis_results.analysis_id` 컬럼 폭과 맞춥니다.

여기서 안 막으면 202를 주고 LLM을 다 돌린 뒤 저장에서 터집니다. 그 예외는 소비자가
로그로만 남기므로 heymoa-server는 callback을 영영 못 받습니다.
"""


class TranscriptSegmentIn(Wire):
    """전사 세그먼트 하나입니다.

    **의미 판정으로 예외를 던지지 않습니다.** 던지면 행 하나가 요청 전체를 거절시키고,
    server가 그 400을 삼켜 워치독이 같은 payload로 재시도합니다 (APP-195). 판정은
    `unusable_reason()`으로 내놓고 버리는 것은 요청 수준에서 합니다.

    타입 오류는 여전히 pydantic이 거절합니다. `startMs`가 정수가 아닌 것은 계약 위반이지
    "내용이 빈 행"이 아닙니다.
    """

    text: str = Field(description="세그먼트 발화 내용. 공백만 있으면 이 행을 버립니다")
    startMs: int = Field(  # noqa: N815 — 계약이 camelCase입니다
        json_schema_extra=NON_NEGATIVE, description="세션 시작 기준 offset (밀리초)"
    )
    endMs: int = Field(  # noqa: N815
        json_schema_extra=NON_NEGATIVE,
        description="세그먼트 끝 offset. startMs보다 앞서면 이 행을 버립니다",
    )
    speaker: str | None = Field(default=None, description="화자 식별자. 없으면 생략합니다")

    def unusable_reason(self) -> str | None:
        """쓸 수 없으면 사유, 쓸 수 있으면 `None`입니다. 사유는 로그 집계 키라 고정 문구입니다."""
        if not self.text.strip():
            return BLANK_TEXT
        if self.startMs < 0 or self.endMs < 0:
            return NEGATIVE_OFFSET
        if self.endMs < self.startMs:
            return REVERSED_SPAN
        return None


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
            # **값을 메시지에 넣지 않습니다.** 이 문구는 400 응답 본문이자 경고 로그로
            # 나가는데(`errors.py`), URL에는 `?token=…` 같은 것이 붙을 수 있습니다.
            # 로그는 CloudWatch에 30일 남습니다. 어느 필드인지는 `loc`이 이미 말해 줍니다.
            raise ValueError("http(s) 절대 URL이 아니다")
        return value

    @model_validator(mode="after")
    def _require_usable_segment(self) -> "CreateAnalysisRequest":
        """행은 왔는데 전부 못 쓰는 경우입니다. 분석할 게 없으니 LLM을 돌리지 않습니다.

        `segments`의 `min_length`(행이 0개)와 **다른 메시지를 냅니다.** 둘을 같은 말로
        묶으면 server 로그만 보고 무엇을 고쳐야 하는지 못 가립니다 — 전자는 STT 품질,
        후자는 전사가 통째로 안 붙은 것입니다.
        """
        if all(segment.unusable_reason() is not None for segment in self.segments):
            raise ValueError("쓸 수 있는 전사 세그먼트가 하나도 없다")
        return self

    @model_validator(mode="after")
    def _check_callback_path(self) -> "CreateAnalysisRequest":
        """경로·analysisId가 계약과 다르면 notifier가 404를 받아 성공·실패 callback이 모두 유실됩니다.

        origin은 라우트(APP-160)가 봅니다. 여기선 경로가 계약대로인지만 봅니다 — 경로에
        analysisId가 박혀 있어 payload만으로 판정됩니다. query·fragment가 붙으면 계약이
        고정한 URL 형태를 벗어나므로 거절합니다.

        **중복 슬래시는 표기 차이로 보고 흡수합니다.** `callbackBaseUrl` 끝에 슬래시가
        붙은 설정 하나로 회의 분석이 통째로 죽는 건 과합니다. 정규화한 경로로 URL을 다시
        조립해 두는 이유는, 상대가 `//internal/...`을 정규화해 준다는 보장이 없어서입니다.
        접두사가 붙은 경로(`/api/internal/...`)는 여전히 거절합니다 — 표기 차이가 아니라
        다른 배포 형태이고, 추측으로 열어두면 결과가 엉뚱한 경로로 나갑니다.
        """
        parts = urlsplit(self.callbackUrl)
        normalized = _REPEATED_SLASH.sub("/", parts.path)
        expected = CALLBACK_PATH.format(analysis_id=self.analysisId)
        if normalized != expected or parts.query or parts.fragment:
            # 같은 이유로 값을 안 넣습니다 — 위 `_require_http_url` 주석을 보세요.
            # 여기가 특히 위험합니다. query가 붙었다는 것이 곧 거절 사유라, 이 분기에
            # 도달한 URL은 **query를 달고 있을 가능성이 높습니다.**
            raise ValueError("callback 경로가 계약과 다르다")
        self.callbackUrl = urlunsplit(parts._replace(path=normalized))
        return self

    def dropped(self) -> Counter[str]:
        """버린 행을 사유별로 셉니다. 라우트가 로그에 남깁니다.

        조용히 버리면 전사가 왜 짧아졌는지 나중에 아무도 못 밝힙니다.
        """
        return Counter(
            reason for segment in self.segments if (reason := segment.unusable_reason()) is not None
        )

    def to_job(self) -> AnalysisJob:
        usable = [s for s in self.segments if s.unusable_reason() is None]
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
                for s in sorted(usable, key=lambda s: (s.startMs, s.endMs))
            ),
        )


class AnalysisAcceptedResponse(Wire):
    """202 본문입니다. 결과는 여기 담기지 않고 callbackUrl로 갑니다."""

    model_config = Wire.model_config | {
        "json_schema_extra": {"examples": [{"analysisId": "01JABCDEFGHIJ", "status": "ACCEPTED"}]}
    }

    analysisId: str = Field(description="요청에 담겨 온 잡 id를 그대로 돌려줍니다")  # noqa: N815
    status: Literal["ACCEPTED"] = "ACCEPTED"
