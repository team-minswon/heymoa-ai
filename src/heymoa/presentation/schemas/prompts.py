"""프롬프트 경로의 wire 모양입니다. 본문은 활성 버전에만 싣습니다 — 이력까지 실으면 응답이 버전 수만큼 커집니다."""

from datetime import datetime
from typing import Annotated

from pydantic import StringConstraints

from heymoa.application.dto.prompts import PromptCatalogDto, PromptOrigin
from heymoa.presentation.schemas.base import Wire

__all__ = ["PromptCatalogResponse", "RegisterPromptRequest", "RegisteredPromptResponse"]

NonEmpty = Annotated[str, StringConstraints(min_length=1)]


class RegisterPromptRequest(Wire):
    name: NonEmpty
    text: NonEmpty


class RegisteredPromptResponse(Wire):
    name: str
    version: str
    created: bool
    """False 면 같은 본문의 버전이 이미 있었습니다."""


class PromptVersionWire(Wire):
    version: str
    origin: PromptOrigin
    registered_at: datetime


class PromptActivationWire(Wire):
    version: str
    deploy_commit: str
    activated_at: datetime


class PromptWire(Wire):
    name: str
    active_version: str | None
    active_text: str | None
    versions: list[PromptVersionWire]
    activations: list[PromptActivationWire]


class PromptCatalogResponse(Wire):
    prompts: list[PromptWire]

    @classmethod
    def from_catalog(cls, catalog: PromptCatalogDto) -> "PromptCatalogResponse":
        names = sorted({v.name for v in catalog.versions})
        return cls(
            prompts=[
                PromptWire(
                    name=name,
                    active_version=active.version if (active := catalog.active.get(name)) else None,
                    active_text=active.text if active else None,
                    versions=[
                        PromptVersionWire(
                            version=v.version, origin=v.origin, registered_at=v.registered_at
                        )
                        for v in catalog.versions
                        if v.name == name
                    ],
                    activations=[
                        PromptActivationWire(
                            version=a.version,
                            deploy_commit=a.deploy_commit,
                            activated_at=a.activated_at,
                        )
                        for a in catalog.activations
                        if a.name == name
                    ],
                )
                for name in names
            ]
        )
