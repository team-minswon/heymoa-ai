"""`--check`가 대조를 안 하고 성공하지 않는가.

**이 자리가 게이트입니다.** 실행 중인 대조(`drift.watch`)는 Langfuse 장애를 갈림으로
세지 않지만, 사람이 돌리는 게이트는 "못 읽었다"를 통과로 보고하면 안 됩니다.
"""

from typing import Any

import pytest
from scripts.register_prompts import _check, main

from heymoa.infrastructure.llm.prompts import ResolvedPrompt

FALLBACKS = {"chat/scoped": "코드-본문"}


class _Client:
    """Langfuse client 대역입니다. 스크립트가 넘기는 인자 모양이 곧 검증 대상입니다."""

    def __init__(self, text: str | None) -> None:
        self._text = text

    def get_prompt(self, name: str, /, **kwargs: Any) -> Any:
        if self._text is None:
            raise RuntimeError(name)
        return _Prompt(self._text)


class _Prompt:
    def __init__(self, text: str) -> None:
        self.prompt = text
        self.is_fallback = False


def test_같으면_0을_낸다() -> None:
    assert _check(_Client("코드-본문"), FALLBACKS) == 0


def test_갈리면_1을_낸다() -> None:
    assert _check(_Client("다른-본문"), FALLBACKS) == 1


def test_하나도_못_읽으면_1을_낸다() -> None:
    """대조를 못 한 것은 통과가 아닙니다. 0을 내면 CI가 갈림을 못 본 채 초록입니다."""
    assert _check(_Client(None), FALLBACKS) == 1


def test_대조가_실제로_production_본문을_읽는다() -> None:
    """생성자 인자가 어긋나면 조회가 전부 실패하고 위 셋이 다 `확인 못 함`이 됩니다."""
    seen: list[ResolvedPrompt] = []

    class _Recording(_Client):
        def get_prompt(self, name: str, /, **kwargs: Any) -> Any:
            seen.append(ResolvedPrompt("chat/note", "코드-본문"))
            return _Prompt("코드-본문")

    _check(_Recording("코드-본문"), FALLBACKS)

    assert len(seen) == len(FALLBACKS)


def test_키가_없으면_기본은_0으로_끝낸다(monkeypatch: pytest.MonkeyPatch) -> None:
    """로컬에서 키 없이 돌려도 실패로 세지 않습니다."""
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "")

    assert main([]) == 0


def test_끈_배포는_키가_있어도_Langfuse를_안_부르고_0으로_끝낸다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """크레딧이 소진돼 API 가 403 이어도 배포가 실패하면 안 됩니다(APP-1021).

    `--require-keys` 를 붙여도 같습니다 — 끈 상태에서 키가 꼭 있어야 할 이유가 없습니다.
    클라이언트를 만들면 이 테스트가 터지게 `Langfuse` 를 막아 둡니다.
    """
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-x")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-x")
    monkeypatch.setenv("LANGFUSE_ENABLED", "false")

    def _forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("끈 배포가 Langfuse 클라이언트를 만들었습니다")

    monkeypatch.setattr("langfuse.Langfuse", _forbidden)

    assert main(["--require-keys"]) == 0
    assert main([]) == 0
    assert main(["--check"]) == 0


def test_키를_요구하면_키가_없을_때_2를_낸다(monkeypatch: pytest.MonkeyPatch) -> None:
    """배포가 「등록 안 함」을 성공으로 보고하지 않게 합니다."""
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "")

    assert main(["--require-keys"]) == 2
