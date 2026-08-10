"""등록은 멱등입니다 — production이 이미 같으면 새 버전을 안 만듭니다.

`--check`는 진단입니다. 갈린 것만 실패로 세고, Langfuse를 못 읽은 것은 실패가 아닙니다.
"""

from typing import Any

import pytest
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


def test_끝_개행만_다르면_새_버전을_안_만든다() -> None:
    """등록과 점검이 같은 기준을 써야 합니다. 안 그러면 매 배포가 새 버전을 찍습니다."""
    client = _Client({"chat/meeting": "내용"})

    assert reg._upsert(client, "chat/meeting", "내용\n") == "skipped"


def test_check는_갈린_것이_있으면_1로_끝난다() -> None:
    """0으로 끝나면 갈림이 화면에만 뜨고 아무 파이프라인도 못 읽습니다."""
    client = _Client({"chat/meeting": "옛-내용"})

    assert reg._check(client, {"chat/meeting": "새-내용"}) == 1


def test_check는_production을_못_읽어도_0으로_끝난다() -> None:
    """Langfuse 장애를 갈림으로 세면 진단이 늑대소년이 됩니다."""
    client = _Client({})

    assert reg._check(client, {"chat/meeting": "내용"}) == 0


def test_check는_못_읽은_것을_같음으로_찍지_않는다(capsys: pytest.CaptureFixture[str]) -> None:
    """종료 코드가 0이라 화면에도 안 뜨면 미등록을 영영 모릅니다."""
    client = _Client({})

    reg._check(client, {"chat/meeting": "내용"})

    assert capsys.readouterr().out == "확인 못 함  chat/meeting\n"


def test_check는_production을_고치지_않는다() -> None:
    """진단이 대상을 바꾸면 갈렸는지를 두 번 다시 못 봅니다."""
    client = _Client({"chat/meeting": "옛-내용"})

    reg._check(client, {"chat/meeting": "새-내용"})

    assert client.created == []


class _RecordingClient(_Client):
    """조회에 실린 인자를 남깁니다. 대조가 무엇을 읽었는지가 판정의 전부입니다."""

    def __init__(self, existing: dict[str, str]) -> None:
        super().__init__(existing)
        self.seen: dict[str, Any] = {}

    def get_prompt(self, name: str, /, **kwargs: Any) -> _Prompt:
        self.seen.update(kwargs)
        return super().get_prompt(name, **kwargs)


def test_check는_캐시가_아니라_실제_production을_본다() -> None:
    """캐시된 옛 값으로 대조하면 Langfuse가 죽은 동안 갈렸는데도 `같음`으로 찍힙니다."""
    client = _RecordingClient({"chat/meeting": "내용"})

    reg._check(client, {"chat/meeting": "내용"})

    assert client.seen["cache_ttl_seconds"] == 0


def test_check는_갈린_이름을_화면에_찍는다(capsys: pytest.CaptureFixture[str]) -> None:
    """종료 코드만 1이면 어느 프롬프트를 올려야 하는지 모릅니다."""
    client = _Client({"chat/meeting": "옛-내용"})

    reg._check(client, {"chat/meeting": "새-내용"})

    assert capsys.readouterr().out == "갈림  chat/meeting\n"


def test_키가_없으면_check도_아무것도_안_하고_0으로_끝난다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """키 없는 환경에서 죽으면 `--check`를 CI에 걸 수 없습니다."""
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)

    assert reg.main(["--check"]) == 0
