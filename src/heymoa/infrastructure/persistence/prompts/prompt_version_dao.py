from collections.abc import Collection, Mapping, Sequence

from sqlalchemy import Select, select
from sqlalchemy.dialects.postgresql import insert

from heymoa.application.dto.prompts import (
    PromptActivationDto,
    PromptCatalogDto,
    PromptOrigin,
    PromptVersionDto,
)
from heymoa.application.interfaces.prompts import PromptVersions
from heymoa.domain.value_objects.prompt_version import prompt_version
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    Isolation,
    TransactionOptions,
    current_session,
)
from heymoa.infrastructure.persistence.prompts.records import (
    PromptActivationRecord,
    PromptVersionRecord,
)

__all__ = ["PromptVersionDao"]

_VERSION = PromptVersionRecord
_ACTIVATION = PromptActivationRecord

_SNAPSHOT = TransactionOptions(
    read_only=True, isolation=Isolation.SERIALIZABLE, serialization_retries=3
)
"""세 표를 한 시점에서 읽습니다. READ COMMITTED 는 문장마다 다른 시점을 봅니다."""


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
    def activate_prompts(self, prompts: Mapping[str, str], deploy_commit: str) -> Sequence[str]:
        """이름 수와 상관없이 문장 셋입니다: 버전 등록, 지금 활성 조회, 이력 추가."""
        if not prompts:
            return []
        versions = {name: prompt_version(text) for name, text in prompts.items()}
        session = current_session()
        session.execute(
            insert(_VERSION)
            .values(
                [
                    {"name": n, "version": versions[n], "text": t, "origin": PromptOrigin.YML}
                    for n, t in prompts.items()
                ]
            )
            .on_conflict_do_nothing(index_elements=[_VERSION.name, _VERSION.version])
        )
        active = dict(session.execute(_latest_activations(prompts)).tuples().all())
        changed = sorted(n for n, v in versions.items() if active.get(n) != v)
        if changed:
            session.execute(
                insert(_ACTIVATION).values(
                    [
                        {"name": n, "version": versions[n], "deploy_commit": deploy_commit}
                        for n in changed
                    ]
                )
            )
        return changed

    @transactional(READ_ONLY)
    def load_active_versions(self) -> Mapping[str, PromptVersionDto]:
        return _load_active()

    @transactional(READ_ONLY)
    def find_version(self, name: str, version: str) -> PromptVersionDto | None:
        row = current_session().get(_VERSION, (name, version))
        return None if row is None else _to_version(row)

    @transactional(_SNAPSHOT)
    def load_catalog(self) -> PromptCatalogDto:
        session = current_session()
        versions = session.scalars(select(_VERSION).order_by(_VERSION.name, _VERSION.registered_at))
        activations = session.scalars(
            select(_ACTIVATION).order_by(_ACTIVATION.name, _ACTIVATION.id)
        )
        return PromptCatalogDto(
            _load_active(),
            [_to_version(row) for row in versions],
            [
                PromptActivationDto(row.name, row.version, row.deploy_commit, row.activated_at)
                for row in activations
            ],
        )


def _latest_activations(names: Collection[str] | None = None) -> Select[tuple[str, str]]:
    """이름마다 마지막 활성화 줄의 (이름, 버전)입니다."""
    latest = select(_ACTIVATION.name, _ACTIVATION.version).distinct(_ACTIVATION.name)
    if names is not None:
        latest = latest.where(_ACTIVATION.name.in_(names))
    return latest.order_by(_ACTIVATION.name, _ACTIVATION.id.desc())


def _load_active() -> dict[str, PromptVersionDto]:
    latest = _latest_activations().subquery()
    rows = current_session().scalars(
        select(_VERSION).join(
            latest, (latest.c.name == _VERSION.name) & (latest.c.version == _VERSION.version)
        )
    )
    return {row.name: _to_version(row) for row in rows}


def _to_version(row: PromptVersionRecord) -> PromptVersionDto:
    return PromptVersionDto(row.name, row.version, row.text, row.origin, row.registered_at)
