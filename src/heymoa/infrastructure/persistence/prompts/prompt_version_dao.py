from collections.abc import Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from heymoa.application.dto.prompts import PromptActivationDto, PromptOrigin, PromptVersionDto
from heymoa.application.interfaces.prompts import PromptVersions
from heymoa.domain.value_objects.prompt_version import prompt_version
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import READ_ONLY, current_session
from heymoa.infrastructure.persistence.prompts.records import (
    PromptActivationRecord,
    PromptVersionRecord,
)

__all__ = ["PromptVersionDao"]

_VERSION = PromptVersionRecord
_ACTIVATION = PromptActivationRecord


@component
class PromptVersionDao(BaseDao, PromptVersions):
    @transactional()
    def register_version(
        self, name: str, text: str, origin: PromptOrigin
    ) -> tuple[PromptVersionDto, bool]:
        session = current_session()
        version = prompt_version(text)
        inserted = session.execute(
            insert(_VERSION)
            .values(name=name, version=version, text=text, origin=origin)
            .on_conflict_do_nothing(index_elements=[_VERSION.name, _VERSION.version])
            .returning(_VERSION.name)
        ).first()
        row = session.get_one(_VERSION, (name, version))
        return _to_version(row), inserted is not None

    @transactional()
    def activate_version(self, name: str, version: str, deploy_commit: str) -> bool:
        session = current_session()
        if session.get(_VERSION, (name, version)) is None:
            raise LookupError(f"등록되지 않은 프롬프트 버전입니다: {name} {version}")
        active = session.scalar(
            select(_ACTIVATION.version)
            .where(_ACTIVATION.name == name)
            .order_by(_ACTIVATION.id.desc())
            .limit(1)
        )
        if active == version:
            return False
        session.add(_ACTIVATION(name=name, version=version, deploy_commit=deploy_commit))
        return True

    @transactional(READ_ONLY)
    def load_active_versions(self) -> Mapping[str, PromptVersionDto]:
        latest = (
            select(_ACTIVATION.name, _ACTIVATION.version)
            .distinct(_ACTIVATION.name)
            .order_by(_ACTIVATION.name, _ACTIVATION.id.desc())
            .subquery()
        )
        rows = current_session().scalars(
            select(_VERSION).join(
                latest, (latest.c.name == _VERSION.name) & (latest.c.version == _VERSION.version)
            )
        )
        return {row.name: _to_version(row) for row in rows}

    @transactional(READ_ONLY)
    def find_version(self, name: str, version: str) -> PromptVersionDto | None:
        row = current_session().get(_VERSION, (name, version))
        return None if row is None else _to_version(row)

    @transactional(READ_ONLY)
    def load_versions(self) -> Sequence[PromptVersionDto]:
        rows = current_session().scalars(
            select(_VERSION).order_by(_VERSION.name, _VERSION.registered_at)
        )
        return [_to_version(row) for row in rows]

    @transactional(READ_ONLY)
    def load_activations(self) -> Sequence[PromptActivationDto]:
        rows = current_session().scalars(
            select(_ACTIVATION).order_by(_ACTIVATION.name, _ACTIVATION.id)
        )
        return [
            PromptActivationDto(row.name, row.version, row.deploy_commit, row.activated_at)
            for row in rows
        ]


def _to_version(row: PromptVersionRecord) -> PromptVersionDto:
    return PromptVersionDto(row.name, row.version, row.text, row.origin, row.registered_at)
