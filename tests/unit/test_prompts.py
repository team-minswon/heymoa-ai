"""키가 곧 스위치입니다 — 구현 둘 중 무엇을 쓸지는 조립 지점이 정합니다."""

from typing import Any

from pydantic import SecretStr

from heymoa_ai.infrastructure import prompts as prompts_module
from heymoa_ai.infrastructure.config import ObservabilitySettings, Settings
from heymoa_ai.infrastructure.prompts import LangfusePrompts, StaticPrompts
from heymoa_ai.presentation.di import build_prompt_source


def test_키가_없으면_코드_상수를_쓴다() -> None:
    settings = Settings(observability=ObservabilitySettings(langfuse_public_key=SecretStr("")))

    assert isinstance(build_prompt_source(settings), StaticPrompts)


def test_키가_있으면_langfuse에서_당긴다() -> None:
    settings = Settings(
        observability=ObservabilitySettings(langfuse_public_key=SecretStr("pk-lf-test"))
    )

    assert isinstance(build_prompt_source(settings), LangfusePrompts)


def test_코드_상수_구현은_fallback을_그대로_돌려준다() -> None:
    resolved = StaticPrompts().resolve("chat/meeting", "코드-상수")

    assert (resolved.text, resolved.langfuse_prompt) == ("코드-상수", None)


def test_langfuse에서_당기고_client를_링크로_준다(monkeypatch: Any) -> None:
    seen: dict[str, Any] = {}

    class _Prompt:
        prompt = "langfuse-에서-온-값"
        is_fallback = False

    client = _Prompt()

    class _Client:
        def get_prompt(self, name: str, /, **kwargs: Any) -> _Prompt:
            seen["name"] = name
            seen.update(kwargs)
            return client

    monkeypatch.setattr(prompts_module, "get_client", lambda: _Client())

    resolved = LangfusePrompts().resolve("chat/meeting", "코드-상수")

    assert resolved.text == "langfuse-에서-온-값"
    # 링크를 걸려면 client 객체 그대로를 넘겨야 합니다 (텍스트가 아니라).
    assert resolved.langfuse_prompt is client
    assert seen["fallback"] == "코드-상수"
    assert seen["label"] == "production"
    assert seen["type"] == "text"
    assert seen["fetch_timeout_seconds"] == prompts_module.FETCH_TIMEOUT_SECONDS
    assert seen["max_retries"] == prompts_module.MAX_RETRIES


def test_fallback이_쓰이면_링크를_만들지_않는다(monkeypatch: Any) -> None:
    """Langfuse가 죽어 fallback으로 답하면 그 텍스트는 코드 상수라 링크할 버전이 없습니다."""

    class _Prompt:
        prompt = "코드-상수"
        is_fallback = True

    monkeypatch.setattr(
        prompts_module,
        "get_client",
        lambda: type("C", (), {"get_prompt": lambda self, name, /, **kw: _Prompt()})(),
    )

    resolved = LangfusePrompts().resolve("chat/meeting", "코드-상수")

    assert (resolved.text, resolved.langfuse_prompt) == ("코드-상수", None)


def test_섹션과_프로필에_prompt_name이_다_있다() -> None:
    from heymoa_ai.infrastructure.analysis.sections import SECTIONS
    from heymoa_ai.infrastructure.chat.profiles import PROFILES

    section_names = {s.prompt_name for s in SECTIONS}
    profile_names = {p.prompt_name for p in PROFILES.values()}

    assert section_names == {"analysis/overview", "analysis/action_items", "analysis/insights"}
    assert profile_names == {"chat/meeting", "chat/note", "chat/workspace"}
