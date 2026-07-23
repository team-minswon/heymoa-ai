"""키가 곧 스위치입니다 — 있을 때만 Langfuse에서 당기고, 없으면 코드 상수로 답합니다."""

from typing import Any

from pydantic import SecretStr

from heymoa_ai.infrastructure import prompts as prompts_module
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.prompts import resolve_prompt


def test_settings가_None이면_fallback을_그대로_돌려준다() -> None:
    assert resolve_prompt("chat/meeting", "코드-상수", None) == "코드-상수"


def test_키가_없으면_fallback을_그대로_돌려준다() -> None:
    settings = Settings(langfuse_public_key=SecretStr(""))

    assert resolve_prompt("chat/meeting", "코드-상수", settings) == "코드-상수"


def test_키가_있으면_langfuse에서_당긴다(monkeypatch: Any) -> None:
    settings = Settings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )
    seen: dict[str, Any] = {}

    class _Prompt:
        prompt = "langfuse-에서-온-값"

    class _Client:
        def get_prompt(self, name: str, /, **kwargs: Any) -> _Prompt:
            seen["name"] = name
            seen.update(kwargs)
            return _Prompt()

    monkeypatch.setattr(prompts_module, "get_client", lambda: _Client())

    result = resolve_prompt("chat/meeting", "코드-상수", settings)

    assert result == "langfuse-에서-온-값"
    # fallback을 반드시 넘겨야 Langfuse 장애가 챗봇 장애가 안 됩니다.
    assert seen["fallback"] == "코드-상수"
    assert seen["label"] == "production"
    assert seen["type"] == "text"
    # Langfuse 장애가 요청 지연으로 번지지 않게 상한을 겁니다 (SDK 기본은 5s×3회).
    assert seen["fetch_timeout_seconds"] == prompts_module.FETCH_TIMEOUT_SECONDS
    assert seen["max_retries"] == prompts_module.MAX_RETRIES


def test_섹션과_프로필에_prompt_name이_다_있다() -> None:
    from heymoa_ai.infrastructure.analysis.sections import SECTIONS
    from heymoa_ai.infrastructure.chat.profiles import PROFILES

    section_names = {s.prompt_name for s in SECTIONS}
    profile_names = {p.prompt_name for p in PROFILES.values()}

    assert section_names == {"analysis/overview", "analysis/action_items", "analysis/insights"}
    assert profile_names == {"chat/meeting", "chat/note", "chat/workspace"}
