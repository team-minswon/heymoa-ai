"""등록은 멱등입니다 — production이 이미 같으면 새 버전을 안 만듭니다."""

from typing import Any

import scripts.register_prompts as reg


class _Prompt:
    def __init__(self, text: str) -> None:
        self.prompt = text


class _Client:
    def __init__(self, existing: dict[str, str]) -> None:
        self._existing = existing
        self.created: list[tuple[str, str]] = []

    def get_prompt(self, name: str, /, **kwargs: Any) -> _Prompt:
        if name not in self._existing:
            raise LookupError(name)  # 없으면 SDK가 예외를 냅니다 (fallback 없이 호출)
        return _Prompt(self._existing[name])

    def create_prompt(self, *, name: str, prompt: str, **kwargs: Any) -> _Prompt:
        self.created.append((name, prompt))
        self._existing[name] = prompt
        return _Prompt(prompt)


def test_production이_같으면_건너뛴다() -> None:
    client = _Client({"chat/meeting": "같은-내용"})

    assert reg._upsert(client, "chat/meeting", "같은-내용") == "skipped"
    assert client.created == []


def test_없으면_만든다() -> None:
    client = _Client({})

    assert reg._upsert(client, "chat/meeting", "새-내용") == "created"
    assert client.created == [("chat/meeting", "새-내용")]


def test_내용이_다르면_새_버전을_만든다() -> None:
    client = _Client({"chat/meeting": "옛-내용"})

    assert reg._upsert(client, "chat/meeting", "새-내용") == "created"
    assert client.created == [("chat/meeting", "새-내용")]
