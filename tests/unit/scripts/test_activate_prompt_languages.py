"""배포 등록 입력이 두 언어의 독립 이름을 유지하는지 확인합니다."""

from collections.abc import Mapping, Sequence

import pytest
from scripts import activate_prompts

from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies.loading import load_languages


def test_등록_명령은_두_언어의_모든_본문을_분리해서_넘깁니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, str] = {}

    async def activate(prompts: Mapping[str, str], commit: str) -> Sequence[str]:
        assert commit == "test-commit"
        seen.update(prompts)
        return list(prompts)

    monkeypatch.setattr(activate_prompts, "_activate", activate)
    activate_prompts.main(["--commit", "test-commit"])
    bundles = load_languages()
    assert seen == {
        **bundles[Language.KO].prompt_fallbacks,
        **{f"en:{name}": text for name, text in bundles[Language.EN].prompt_fallbacks.items()},
    }
