"""DB의 한국어·영어 이름과 지정 버전의 경계를 확인합니다."""

from collections.abc import Mapping
from datetime import UTC, datetime

import pytest

from heymoa.application.dto.prompts import PINNED_PROMPT_VERSIONS, PromptOrigin, PromptVersionDto
from heymoa.application.interfaces.prompts import PinnedPromptMissingError, PromptLookup
from heymoa.application.interfaces.storage import StorageUnavailableError
from heymoa.domain.value_objects.prompt_version import prompt_version
from heymoa.infrastructure.container.adapters import build_prompts

NAME = "chat/note"
EN = "en:chat/note"


def _version(name: str, text: str) -> PromptVersionDto:
    return PromptVersionDto(name, prompt_version(text), text, PromptOrigin.YML, datetime.now(UTC))


class Versions(PromptLookup):
    def __init__(self, active: Mapping[str, str], *, down: bool = False) -> None:
        self.active = {name: _version(name, text) for name, text in active.items()}
        self.down = down

    async def load_active_versions(self) -> Mapping[str, PromptVersionDto]:
        if self.down:
            raise StorageUnavailableError("DB에 닿지 못했습니다")
        return self.active

    async def find_version(self, name: str, version: str) -> PromptVersionDto | None:
        found = self.active.get(name)
        return found if found is not None and found.version == version else None


async def test_영어는_영어_DB_이름과_본문을_사용합니다() -> None:
    prompts = build_prompts(
        Versions({NAME: "한국어", EN: "English DB"}), {NAME: "English YAML"}, prefix="en:"
    )
    resolved = await prompts.resolve(NAME)
    assert (resolved.name, resolved.text) == (EN, "English DB")


@pytest.mark.parametrize("down", [False, True])
async def test_영어_DB가_없거나_실패하면_영어_YAML을_사용합니다(down: bool) -> None:
    prompts = build_prompts(
        Versions({NAME: "한국어"}, down=down), {NAME: "English YAML"}, prefix="en:"
    )
    resolved = await prompts.resolve(NAME)
    assert (resolved.name, resolved.text) == (EN, "English YAML")


async def test_영어_지정_버전은_접두사_이름으로_읽습니다() -> None:
    prompts = build_prompts(
        Versions({NAME: "한국어", EN: "Pinned English"}), {NAME: "YAML"}, prefix="en:"
    )
    token = PINNED_PROMPT_VERSIONS.set({EN: prompt_version("Pinned English")})
    try:
        resolved = await prompts.resolve(NAME)
        assert (resolved.name, resolved.text) == (EN, "Pinned English")
    finally:
        PINNED_PROMPT_VERSIONS.reset(token)


async def test_영어_지정_버전이_한국어에만_있으면_실패합니다() -> None:
    prompts = build_prompts(Versions({NAME: "한국어"}), {NAME: "YAML"}, prefix="en:")
    token = PINNED_PROMPT_VERSIONS.set({EN: prompt_version("한국어")})
    try:
        with pytest.raises(PinnedPromptMissingError, match="en:chat/note"):
            await prompts.resolve(NAME)
    finally:
        PINNED_PROMPT_VERSIONS.reset(token)


async def test_한국어_지정이_영어_호출에_번지지_않습니다() -> None:
    prompts = build_prompts(
        Versions({NAME: "한국어", EN: "English DB"}), {NAME: "YAML"}, prefix="en:"
    )
    token = PINNED_PROMPT_VERSIONS.set({NAME: "sha256:missing"})
    try:
        assert (await prompts.resolve(NAME)).text == "English DB"
    finally:
        PINNED_PROMPT_VERSIONS.reset(token)


async def test_접두사가_없는_원천은_영어_지정의_영향을_받지_않습니다() -> None:
    prompts = build_prompts(Versions({NAME: "한국어", EN: "English DB"}), {NAME: "기본"})
    token = PINNED_PROMPT_VERSIONS.set({EN: "sha256:missing"})
    try:
        resolved = await prompts.resolve(NAME)
        assert (resolved.name, resolved.text) == (NAME, "한국어")
    finally:
        PINNED_PROMPT_VERSIONS.reset(token)
