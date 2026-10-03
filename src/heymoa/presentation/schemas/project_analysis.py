from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, field_validator, model_validator

from heymoa.application.dto.project_analysis.job import ProjectAnalysisRequestDto, ProjectPurpose
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.policies.callback import CallbackTarget, TrustedOrigins
from heymoa.presentation.schemas.base import Wire
from heymoa.presentation.schemas.project_input import ProjectInputBody, ProjectTsid

__all__ = ["CreateProjectAnalysisRequest", "project_analysis_request"]


class CreateProjectAnalysisRequest(Wire):
    request_id: ProjectTsid
    purpose: ProjectPurpose
    callback_url: AnyHttpUrl
    inputs: ProjectInputBody

    @field_validator("callback_url", mode="before")
    @classmethod
    def _reject_userinfo(cls, value: object) -> object:
        if isinstance(value, str) and urlsplit(value).username is not None:
            raise ValueError("callback URL에 사용자 정보를 넣을 수 없습니다")
        return value

    @model_validator(mode="after")
    def _require_request(self) -> "CreateProjectAnalysisRequest":
        parts = urlsplit(str(self.callback_url))
        if (
            parts.path != f"/internal/v1/callbacks/project-analyses/{self.request_id}"
            or parts.query
            or parts.fragment
        ):
            raise ValueError("callback 경로가 계약과 다릅니다")
        return self

    def to_request(self, callback: CallbackTarget) -> ProjectAnalysisRequestDto:
        return ProjectAnalysisRequestDto(
            parse_tsid(self.request_id),
            self.purpose,
            self.inputs.to_input(),
            callback,
        )

    def trusted_request(self, origins: TrustedOrigins) -> ProjectAnalysisRequestDto:
        """신뢰 목록 밖의 callback 이면 `ValueError` 입니다. 결과가 임의 서버로 나가지 않게 막습니다."""
        url = str(self.callback_url)
        target = origins.target_for(url) if origins.trusts(url) else None
        if target is None:
            raise ValueError("허용된 callback 출처가 아닙니다.")
        return self.to_request(target)


def project_analysis_request(
    body: Mapping[str, Any], origins: TrustedOrigins
) -> ProjectAnalysisRequestDto:
    """큐 경로가 server 에 되물은 본문입니다. callback 출처까지 검사합니다."""
    return CreateProjectAnalysisRequest.model_validate(body).trusted_request(origins)
