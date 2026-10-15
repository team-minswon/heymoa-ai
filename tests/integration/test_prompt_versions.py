"""프롬프트 버전 표 — 실제 Postgres. 같은 본문 재등록과 같은 버전 재활성화가 아무것도 늘리지 않는지 봅니다."""

from collections.abc import Iterator

import pytest
from sqlalchemy import text

from heymoa.application.dto.prompts import PromptOrigin
from heymoa.application.services.prompt_version_service import PromptVersionService
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.prompts.prompt_version_dao import PromptVersionDao
from tests.doubles.database import database_for

_TRUNCATE = text("TRUNCATE prompt_activations, prompt_versions")
COMMIT = "a" * 40


@pytest.fixture
def prompts(migrated: str) -> Iterator[PromptVersionDao]:
    made: TransactionRunner = database_for(migrated)
    with made.engine.begin() as connection:
        connection.execute(_TRUNCATE)
    yield PromptVersionDao(made)
    with made.engine.begin() as connection:
        connection.execute(_TRUNCATE)
    made.engine.dispose()


async def test_같은_본문을_다시_등록하면_새로_만들지_않는다(prompts: PromptVersionDao) -> None:
    await prompts.register_version("chat/note", "지시", PromptOrigin.YML)
    _, created = await prompts.register_version("chat/note", "지시", PromptOrigin.LAB)
    assert created is False


async def test_재등록은_처음_출처를_남긴다(prompts: PromptVersionDao) -> None:
    await prompts.register_version("chat/note", "지시", PromptOrigin.YML)
    again, _ = await prompts.register_version("chat/note", "지시", PromptOrigin.LAB)
    assert again.origin is PromptOrigin.YML


async def test_이미_활성인_버전은_이력을_늘리지_않는다(prompts: PromptVersionDao) -> None:
    version, _ = await prompts.register_version("chat/note", "지시", PromptOrigin.YML)
    await prompts.activate_version("chat/note", version.version, COMMIT)
    await prompts.activate_version("chat/note", version.version, COMMIT)
    assert len(await prompts.load_activations()) == 1


async def test_활성_버전은_이름의_마지막_활성화다(prompts: PromptVersionDao) -> None:
    old, _ = await prompts.register_version("chat/note", "옛 지시", PromptOrigin.YML)
    new, _ = await prompts.register_version("chat/note", "새 지시", PromptOrigin.YML)
    await prompts.activate_version("chat/note", old.version, COMMIT)
    await prompts.activate_version("chat/note", new.version, "b" * 40)
    assert (await prompts.load_active_versions())["chat/note"].text == "새 지시"


async def test_등록되지_않은_버전은_활성화하지_않는다(prompts: PromptVersionDao) -> None:
    with pytest.raises(LookupError):
        await prompts.activate_version("chat/note", "sha256:없음", COMMIT)


async def test_같은_yml로_다시_활성화하면_바뀐_이름이_없다(prompts: PromptVersionDao) -> None:
    service = PromptVersionService(prompts)
    await service.activate_prompts({"chat/note": "지시", "live/context": "맥락"}, COMMIT)
    assert (
        await service.activate_prompts({"chat/note": "지시", "live/context": "맥락"}, COMMIT) == []
    )


async def test_본문이_바뀐_이름만_활성화가_바뀐다(prompts: PromptVersionDao) -> None:
    service = PromptVersionService(prompts)
    await service.activate_prompts({"chat/note": "지시", "live/context": "맥락"}, COMMIT)
    changed = await service.activate_prompts(
        {"chat/note": "새 지시", "live/context": "맥락"}, COMMIT
    )
    assert changed == ["chat/note"]
