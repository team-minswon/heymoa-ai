from collections.abc import Mapping
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, Field, field_validator, model_validator

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequestDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.policies.callback import CallbackTarget, TrustedOrigins
from heymoa.domain.value_objects.language import Language
from heymoa.presentation.schemas.base import Wire
from heymoa.presentation.schemas.meeting_input import MeetingInputBody, MeetingTsid

__all__ = ["CreateMeetingAnalysisRequest", "meeting_analysis_request"]

_RETIRED_READ_FIELDS = (
    "transcriptRevision",
    "speakerRevision",
    "speakerSourceRevision",
    "complete",
    "consistent",
)
"""`schemaVersion` 이 없는 옛 요청의 `read` 에만 오는 칸입니다. 늘 같은 값이라 읽지 않습니다(APP-922).
server 가 모두 `schemaVersion` 2 로 보내면 이 표와 떼어내는 검증기를 지웁니다."""


class CreateMeetingAnalysisRequest(Wire):
    schema_version: Literal[2] | None = None
    """입력 모양입니다. 없으면 옛 모양이라 `read` 의 옛 칸을 떼고 읽고, 2 면 새 모양만 받습니다."""
    request_id: MeetingTsid
    requested_regions: Annotated[
        list[AnalysisRegion], Field(min_length=1, max_length=len(AnalysisRegion))
    ]
    callback_url: AnyHttpUrl
    workspace_id: MeetingTsid
    requested_by: MeetingTsid
    inputs: MeetingInputBody
    language: Language = Language.KO

    @model_validator(mode="before")
    @classmethod
    def _drop_retired_read(cls, value: object) -> object:
        """옛 요청이면 `read` 의 옛 칸을 떼어 새 모양으로 읽습니다."""
        if not isinstance(value, dict) or any(
            value.get(key) is not None for key in ("schemaVersion", "schema_version")
        ):
            return value
        inputs = value.get("inputs")
        if not isinstance(inputs, dict) or not isinstance(inputs.get("read"), dict):
            return value
        read = {k: v for k, v in inputs["read"].items() if k not in _RETIRED_READ_FIELDS}
        return {**value, "inputs": {**inputs, "read": read}}

    @field_validator("callback_url", mode="before")
    @classmethod
    def _reject_userinfo(cls, value: object) -> object:
        if isinstance(value, str) and urlsplit(value).username is not None:
            raise ValueError("callback URL에 사용자 정보를 넣을 수 없습니다")
        return value

    @model_validator(mode="after")
    def _require_request(self) -> "CreateMeetingAnalysisRequest":
        if len(set(self.requested_regions)) != len(self.requested_regions):
            raise ValueError("요청 영역이 중복되었습니다")
        parts = urlsplit(str(self.callback_url))
        if (
            parts.path != f"/internal/v1/callbacks/meeting-analyses/{self.request_id}"
            or parts.query
            or parts.fragment
        ):
            raise ValueError("callback 경로가 계약과 다릅니다")
        return self

    def to_request(self, callback: CallbackTarget) -> MeetingAnalysisRequestDto:
        """접수 전에 원본 참조를 검사합니다. 준비 판단은 실행 서비스가 수행합니다."""
        return MeetingAnalysisRequestDto(
            parse_tsid(self.request_id),
            self.inputs.to_input(),
            frozenset(self.requested_regions),
            callback,
            KnowledgeReaderDto(parse_tsid(self.workspace_id), parse_tsid(self.requested_by)),
            language=self.language,
        )

    def trusted_request(self, origins: TrustedOrigins) -> MeetingAnalysisRequestDto:
        """신뢰 목록 밖의 callback 이면 `ValueError` 입니다. 결과가 임의 서버로 나가지 않게 막습니다."""
        url = str(self.callback_url)
        target = origins.target_for(url) if origins.trusts(url) else None
        if target is None:
            raise ValueError("허용된 callback 출처가 아닙니다.")
        return self.to_request(target)


def meeting_analysis_request(
    body: Mapping[str, Any], origins: TrustedOrigins
) -> MeetingAnalysisRequestDto:
    """큐 경로가 server 에 되물은 본문입니다. callback 출처까지 검사합니다."""
    return CreateMeetingAnalysisRequest.model_validate(body).trusted_request(origins)
