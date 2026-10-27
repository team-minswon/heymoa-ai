"""프롬프트 버전 표 — 실제 Postgres. 같은 본문 재등록과 같은 버전 재활성화가 아무것도 늘리지 않는지 봅니다."""

from collections.abc import Iterator

import pytest
from sqlalchemy import event, text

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


async def test_같은_yml로_다시_활성화하면_이력이_늘지_않는다(prompts: PromptVersionDao) -> None:
    await prompts.activate_prompts({"chat/note": "지시"}, COMMIT)
    await prompts.activate_prompts({"chat/note": "지시"}, COMMIT)
    assert len((await prompts.load_catalog()).activations) == 1


async def test_활성_버전은_이름의_마지막_활성화다(prompts: PromptVersionDao) -> None:
    await prompts.activate_prompts({"chat/note": "옛 지시"}, COMMIT)
    await prompts.activate_prompts({"chat/note": "새 지시"}, "b" * 40)
    assert (await prompts.load_active_versions())["chat/note"].text == "새 지시"


async def test_lab_후보는_활성_버전을_바꾸지_않는다(prompts: PromptVersionDao) -> None:
    await prompts.activate_prompts({"chat/note": "지시"}, COMMIT)
    await PromptVersionService(prompts).register_candidate("chat/note", "후보")
    assert (await prompts.load_active_versions())["chat/note"].text == "지시"


async def test_본문이_바뀐_이름만_활성화가_바뀐다(prompts: PromptVersionDao) -> None:
    service = PromptVersionService(prompts)
    await service.activate_prompts({"chat/note": "지시", "live/context": "맥락"}, COMMIT)
    changed = await service.activate_prompts(
        {"chat/note": "새 지시", "live/context": "맥락"}, COMMIT
    )
    assert changed == ["chat/note"]


async def test_활성화_도중_실패하면_앞선_이름도_활성화되지_않는다(
    prompts: PromptVersionDao,
) -> None:
    with pytest.raises(Exception):  # noqa: B017 — Postgres 가 NUL 문자를 거절하는 오류면 무엇이든 됩니다
        await prompts.activate_prompts({"a/ok": "지시", "b/bad": "깨진\x00본문"}, COMMIT)
    assert await prompts.load_active_versions() == {}


async def test_활성화_문장_수는_이름_수와_상관없다(prompts: PromptVersionDao) -> None:
    statements: list[str] = []

    def count(*args: object) -> None:
        statements.append(str(args[2]))

    event.listen(prompts.database.engine, "before_cursor_execute", count)
    await prompts.activate_prompts({"one": "지시"}, COMMIT)
    single = len(statements)
    statements.clear()
    await prompts.activate_prompts({f"name/{i}": f"지시 {i}" for i in range(5)}, COMMIT)
    event.remove(prompts.database.engine, "before_cursor_execute", count)
    assert len(statements) == single


async def test_영어_등록은_한국어_활성_버전과_이력을_유지합니다(prompts: PromptVersionDao) -> None:
    await prompts.activate_prompts({"chat/note": "한국어 지시"}, COMMIT)
    before = await prompts.load_catalog()
    await prompts.activate_prompts(
        {"chat/note": "한국어 지시", "en:chat/note": "English instructions"}, "b" * 40
    )
    after = await prompts.load_catalog()
    korean_before = (
        before.active["chat/note"],
        [row for row in before.versions if row.name == "chat/note"],
        [row for row in before.activations if row.name == "chat/note"],
    )
    korean_after = (
        after.active["chat/note"],
        [row for row in after.versions if row.name == "chat/note"],
        [row for row in after.activations if row.name == "chat/note"],
    )
    assert korean_after == korean_before


async def test_영어_DB_활성_본문을_접두사_원천으로_읽습니다(prompts: PromptVersionDao) -> None:
    from heymoa.infrastructure.container.adapters import build_prompts

    await prompts.activate_prompts(
        {"chat/note": "한국어 지시", "en:chat/note": "English instructions"}, COMMIT
    )
    source = build_prompts(prompts, {"chat/note": "English YAML"}, prefix="en:")
    resolved = await source.resolve("chat/note")
    assert (resolved.name, resolved.text) == ("en:chat/note", "English instructions")
