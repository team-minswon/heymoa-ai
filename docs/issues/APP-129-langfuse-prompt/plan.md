# 프롬프트 Langfuse 이관 · 런타임 로드 구현 계획 (APP-130)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 코드에 박힌 프롬프트 지시문 6개를 Langfuse로 올리고, 런타임에 당겨 쓰되 Langfuse가 없거나 죽으면 코드 상수로 안전하게 되돌아갑니다.

**Architecture:** 새 로더 `resolve_prompt(name, fallback, settings)` 하나가 게이트입니다 — Langfuse 키가 있으면 `get_prompt(..., fallback=<코드상수>)`, 없으면 코드 상수 그대로. 프롬프트 정의(`Section`·`AgentProfile`)에 `prompt_name`을 달고, 호출 2곳(`analysis/graph.py`·`chat/graph.py`)에서 `.instruction` 대신 로더를 부릅니다. 등록 스크립트가 같은 코드 상수를 Langfuse로 밀어 두 곳이 안 갈립니다.

**Tech Stack:** Langfuse Python SDK v4.14.1 (`get_prompt`/`create_prompt`/`get_client`), LangGraph, pydantic-settings.

## Global Constraints

- **의존은 안쪽으로만.** `resolve_prompt`는 `infrastructure`에 둡니다. `langfuse` import는 `domain`·`application`에서 금지(import-linter forbidden 계약). 확인: `uv run lint-imports --cache-dir .cache/import-linter`
- **한국어는 전부 존댓말.** 주석·docstring·커밋 메시지·PR 본문 전부.
- **제목은 명사형.** 커밋 제목 `<type>(scope): 한글 명사형` — PR 번호 없음.
- **검사 넷 다, 두 번씩:** `uv run ruff check .` · `uv run mypy` · `uv run lint-imports --cache-dir .cache/import-linter` · `uv run pytest` (두 번 — 같은 DB 재사용 시 두 번째에 깨지는 게 있습니다).
- **Langfuse SDK 시그니처 (설치본 확인 완료, v4.14.1):**
  - `get_prompt(name, *, version=None, label=None, type="text", cache_ttl_seconds=None, fallback=str|None, ...) -> TextPromptClient`. `.prompt`가 렌더된 문자열, `.is_fallback`이 fallback 여부.
  - `create_prompt(*, name, prompt: str, labels: list[str]=[], type="text", ...)`. 같은 이름 재호출 시 새 버전 자동 생성.
  - `get_client() -> Langfuse` — 전역 싱글턴. `build_tracing_callbacks`가 앱 기동 시 키로 초기화해 둡니다.
- **프롬프트 지시문에는 변수가 없습니다.** 전사·목록은 `CachedPrompt.prefix`로 이미 분리됨. `get_langchain_prompt()` 변환 불필요 — `.prompt` 문자열을 그대로 `instruction` 자리에 넣습니다.

## 무엇을 Langfuse로 올리나 — 6개

| Langfuse 이름 | 코드 상수(fallback) |
|---|---|
| `chat/meeting` | `PROFILES["meeting"].instruction` |
| `chat/note` | `PROFILES["note"].instruction` |
| `chat/workspace` | `PROFILES["workspace"].instruction` |
| `analysis/overview` | `SECTIONS`의 `OVERVIEW.instruction` |
| `analysis/action_items` | `ACTION_ITEMS.instruction` |
| `analysis/insights` | `INSIGHTS.instruction` |

`COMMON`은 chat 3개의 `instruction` 안에 이미 합쳐져 있어 통째로 올라갑니다 — 별도 프롬프트 아님.

## 작업 순서

```mermaid
flowchart LR
    T1["Task 1<br/>`resolve_prompt` 로더 + 테스트"] --> T2["Task 2<br/>`prompt_name` 필드 + 호출부 배선<br/>+ settings 주입"]
    T2 --> T3["Task 3<br/>등록 스크립트(멱등)"]
```

Task 1이 순수 로더라 먼저입니다(다른 것 없이 단독 테스트). Task 2가 그 로더를 정의·호출부에 붙이고, Task 3이 같은 코드 상수를 Langfuse로 올립니다.

---

### Task 1: `resolve_prompt` 로더

**Files:**
- Create: `src/heymoa_ai/infrastructure/prompts.py`
- Test: `tests/unit/test_prompts.py`

**Interfaces:**
- Produces: `resolve_prompt(name: str, fallback: str, settings: Settings | None) -> str` — Langfuse 키가 있으면 그 프롬프트의 `.prompt`, 없으면(`settings is None` 포함) `fallback`.

- [ ] **Step 1: 실패하는 테스트를 씁니다**

`tests/unit/test_prompts.py`:

```python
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
```

- [ ] **Step 2: 실패를 확인합니다**

Run: `uv run pytest tests/unit/test_prompts.py -v`
Expected: FAIL — `ModuleNotFoundError: heymoa_ai.infrastructure.prompts`

- [ ] **Step 3: 최소 구현을 씁니다**

`src/heymoa_ai/infrastructure/prompts.py`:

```python
"""프롬프트를 런타임에 정합니다.

**키가 곧 스위치입니다** (`tracing.py`와 같은 규칙). Langfuse 키가 없으면 코드 상수를
그대로 씁니다. 키가 있으면 Langfuse에서 당기되, **fallback으로 코드 상수를 함께 넘겨**
Langfuse가 죽어도 챗봇·분석이 살아 있게 합니다 — SDK가 fetch 실패 시 fallback을 돌려줍니다.
"""

from langfuse import get_client

from heymoa_ai.infrastructure.config import Settings

__all__ = ["resolve_prompt"]


def resolve_prompt(name: str, fallback: str, settings: Settings | None) -> str:
    """`name`의 production 프롬프트를 돌려줍니다. 키가 없으면 `fallback` 그대로.

    `label="production"`으로 고정합니다 — 배포에 쓰는 버전만 봅니다. `type="text"`는
    우리 지시문에 변수가 없어서입니다(변수가 있으면 `get_langchain_prompt()`가 필요합니다).
    """
    if settings is None or not settings.langfuse_public_key.get_secret_value():
        return fallback
    return get_client().get_prompt(
        name, label="production", type="text", fallback=fallback
    ).prompt
```

- [ ] **Step 4: 통과를 확인합니다**

Run: `uv run pytest tests/unit/test_prompts.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: 커밋합니다**

```bash
git add src/heymoa_ai/infrastructure/prompts.py tests/unit/test_prompts.py
git commit -m "feat(prompts): Langfuse 런타임 로더 resolve_prompt 추가"
```

---

### Task 2: `prompt_name` 필드 + 호출부 배선

**Files:**
- Modify: `src/heymoa_ai/infrastructure/analysis/sections.py` (Section에 필드 + 이름)
- Modify: `src/heymoa_ai/infrastructure/chat/profiles.py` (AgentProfile에 필드 + 이름)
- Modify: `src/heymoa_ai/infrastructure/analysis/graph.py` (`__init__`에 settings, `_make_node`에서 로더)
- Modify: `src/heymoa_ai/infrastructure/chat/graph.py` (`__init__`에 settings, `_agent`에서 로더)
- Modify: `src/heymoa_ai/presentation/app.py:62` (analyzer에 settings 전달)
- Modify: `src/heymoa_ai/presentation/di.py:73` (chat agent에 settings 전달)
- Test: `tests/unit/test_prompts.py` (섹션·프로필 이름이 다 채워졌는지)

**Interfaces:**
- Consumes: `resolve_prompt(name, fallback, settings)` (Task 1)
- Produces:
  - `Section(key, instruction, prompt_name)` — `prompt_name: str` 필수 3번째 필드
  - `AgentProfile(key, instruction, prompt_name, context, ...)` — `prompt_name: str` 필드
  - `LangGraphAnalyzer(model, callbacks=None, embedder=None, settings=None)` — `settings: Settings | None`
  - `LangGraphChatAgent(model, context_client, checkpointer=None, callbacks=None, deps=None, approvals=None, settings=None)`

- [ ] **Step 1: 이름이 다 채워졌는지 검사하는 테스트를 씁니다**

`tests/unit/test_prompts.py` 끝에 추가:

```python
def test_섹션과_프로필에_prompt_name이_다_있다() -> None:
    from heymoa_ai.infrastructure.analysis.sections import SECTIONS
    from heymoa_ai.infrastructure.chat.profiles import PROFILES

    section_names = {s.prompt_name for s in SECTIONS}
    profile_names = {p.prompt_name for p in PROFILES.values()}

    assert section_names == {"analysis/overview", "analysis/action_items", "analysis/insights"}
    assert profile_names == {"chat/meeting", "chat/note", "chat/workspace"}
```

- [ ] **Step 2: 실패를 확인합니다**

Run: `uv run pytest tests/unit/test_prompts.py::test_섹션과_프로필에_prompt_name이_다_있다 -v`
Expected: FAIL — `TypeError: Section.__init__() ... 'prompt_name'` 또는 `AttributeError`

- [ ] **Step 3: `Section`에 `prompt_name`을 답니다**

`sections.py` — dataclass에 필드 추가하고 세 정의에 이름을 넣습니다:

```python
@dataclass(frozen=True, slots=True)
class Section:
    key: str
    instruction: str
    prompt_name: str


OVERVIEW = Section(
    key="overview",
    prompt_name="analysis/overview",
    instruction=(
        "위 회의에서 무엇을 다뤘고 무엇이 정해졌는지 3~5문장으로 요약하라.\n"
        "제목 없이 본문만 markdown으로 쓴다. 전사에 없는 내용을 지어내지 않는다."
    ),
)

ACTION_ITEMS = Section(
    key="action_items",
    prompt_name="analysis/action_items",
    instruction=(
        "위 회의에서 나온 실행 항목을 markdown 목록으로 뽑아라.\n"
        "`- `로 시작하는 한 줄 항목으로 쓴다. 담당자가 분명하면 `- 민수: 배포 스크립트 수정`처럼 앞에 적는다.\n"
        "실제로 누군가 해야 하는 일만 담는다. 논의만 하고 끝난 것은 제외한다.\n"
        "할 일이 없으면 아무것도 쓰지 마라 — 없는 일을 만들지 않는다."
    ),
)

INSIGHTS = Section(
    key="insights",
    prompt_name="analysis/insights",
    instruction=(
        "위 회의에서 나중에 다시 볼 가치가 있는 것을 markdown 목록으로 뽑아라.\n"
        "`- `로 시작하는 한 줄 항목으로 쓴다.\n"
        "드러난 문제, 리스크, 결정을 내린 근거 같은 것이다.\n"
        "실행 항목과 겹치는 내용은 넣지 않는다. 없으면 아무것도 쓰지 마라."
    ),
)
```

- [ ] **Step 4: `AgentProfile`에 `prompt_name`을 답니다**

`profiles.py` — dataclass에 필드 추가(`instruction` 다음, `context` 앞)하고 세 정의에 이름을 넣습니다:

```python
@dataclass(frozen=True, slots=True)
class AgentProfile:
    key: str
    instruction: str
    prompt_name: str
    context: ContextStrategy
    tools: bool = False
    ...  # (기존 docstring·필드 유지)
    excludes_current_note: bool = False
    ...
```

세 정의에 `prompt_name`을 답니다 (기존 `instruction`·`context` 등은 그대로):

```python
    "meeting": AgentProfile(
        key="meeting",
        prompt_name="chat/meeting",
        instruction=( ... 기존 그대로 ... ),
        context=WholeNote(),
        tools=True,
        excludes_current_note=True,
    ),
    "note": AgentProfile(
        key="note",
        prompt_name="chat/note",
        instruction=( ... 기존 그대로 ... ),
        context=WholeNote(),
    ),
    "workspace": AgentProfile(
        key="workspace",
        prompt_name="chat/workspace",
        instruction=( ... 기존 그대로 ... ),
        context=NoteIndex(),
        tools=True,
    ),
```

- [ ] **Step 5: `LangGraphAnalyzer`에 settings를 넣고 `_make_node`에서 로더를 부릅니다**

`analysis/graph.py`:

```python
# import 추가
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.prompts import resolve_prompt

class LangGraphAnalyzer:
    def __init__(
        self,
        model: ChatModel,
        callbacks: list[Any] | None = None,
        embedder: TranscriptEmbedder | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._model = model
        self._callbacks = callbacks or []
        self._embedder = embedder
        self._settings = settings
        self._graph = self._build()
```

`_make_node` 안:

```python
    def _make_node(self, section: Section) -> Any:
        async def node(state: _State) -> dict[str, str]:
            instruction = resolve_prompt(
                section.prompt_name, section.instruction, self._settings
            )
            prompt = CachedPrompt(prefix=state["transcript"], instruction=instruction).render()
            message = await self._model.ainvoke(prompt)
            return {section.key: str(message.content).strip()}

        node.__name__ = section.key
        return node
```

- [ ] **Step 6: `LangGraphChatAgent`에 settings를 넣고 `_agent`에서 로더를 부릅니다**

`chat/graph.py`:

```python
# import 추가
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.prompts import resolve_prompt

class LangGraphChatAgent:
    def __init__(
        self,
        model: Any,
        context_client: HttpContextClient,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        callbacks: list[Any] | None = None,
        deps: ChatDeps | None = None,
        approvals: ApprovalRegistry | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._model = model
        self._context = context_client
        self._callbacks = callbacks or []
        self._deps = deps
        self._approvals = approvals or InProcessApprovalRegistry()
        self._settings = settings
        self._can_interrupt = checkpointer is not None
        self._graph = self._build(checkpointer)
```

`_agent` 안 (line 264 부근):

```python
        profile = PROFILES[state["profile_key"]]
        prefix = await profile.context.assemble(self._context, turn)
        instruction = resolve_prompt(profile.prompt_name, profile.instruction, self._settings)
        system = CachedPrompt(prefix=prefix, instruction=instruction).render()
```

- [ ] **Step 7: 생성 지점 두 곳에서 settings를 넘깁니다**

`app.py:62`:

```python
    analyzer = app.state.analyzer_override or LangGraphAnalyzer(model, callbacks, embedder, settings)
```

`di.py:73` (`build_send_chat_message` 안 — `settings`가 인자로 이미 있습니다):

```python
    agent = LangGraphChatAgent(
        model, context_client, checkpointer, callbacks, deps, approvals, settings
    )
```

- [ ] **Step 8: 검사 넷을 돌립니다**

Run:
```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```
Expected: 전부 통과. 특히 `test_prompts.py`의 새 테스트 PASS, 기존 `test_chat_graph.py`·`test_embedding_isolation.py`가 settings 없이도(default None) 그대로 통과.

- [ ] **Step 9: pytest를 한 번 더 돌립니다** (같은 DB 재사용 시 두 번째에 깨지는 것 확인)

Run: `uv run pytest`
Expected: 통과

- [ ] **Step 10: 커밋합니다**

```bash
git add src/heymoa_ai/infrastructure/analysis/sections.py \
        src/heymoa_ai/infrastructure/chat/profiles.py \
        src/heymoa_ai/infrastructure/analysis/graph.py \
        src/heymoa_ai/infrastructure/chat/graph.py \
        src/heymoa_ai/presentation/app.py \
        src/heymoa_ai/presentation/di.py \
        tests/unit/test_prompts.py
git commit -m "feat(prompts): 프롬프트 정의에 prompt_name 부여 · 호출부를 resolve_prompt로 전환"
```

---

### Task 3: 등록 스크립트 (멱등)

**Files:**
- Create: `scripts/__init__.py` (빈 파일 — `scripts`를 import 가능한 패키지로)
- Create: `scripts/register_prompts.py`
- Modify: `pyproject.toml` (`[tool.pytest.ini_options]`에 `pythonpath = ["."]` 추가)
- Test: `tests/unit/test_register_prompts.py`

**Interfaces:**
- Consumes: `PROFILES`·`SECTIONS`(각 `prompt_name`·`instruction`), `Settings`, Langfuse `create_prompt`/`get_prompt`
- Produces: `_upsert(client, name: str, content: str) -> str` — `"skipped"`(production이 이미 같음) 또는 `"created"`(없거나 다름). `main()` — 전 프롬프트를 순회하며 upsert.

- [ ] **Step 0: `scripts`를 import 가능하게 만듭니다**

`scripts/__init__.py`를 빈 파일로 만들고, `pyproject.toml`의 `[tool.pytest.ini_options]`에 한 줄 추가합니다 — 안 하면 `tests/`에서 `import scripts...`가 repo 루트를 sys.path에서 못 찾습니다:

```toml
[tool.pytest.ini_options]
cache_dir = ".cache/pytest"
pythonpath = ["."]
addopts = "--strict-markers -m 'not eval'"  # eval은 돈이 들어서 명시해야만 돈다
testpaths = ["tests"]
```

- [ ] **Step 1: upsert 로직 테스트를 씁니다**

`tests/unit/test_register_prompts.py`:

```python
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
```

- [ ] **Step 2: 실패를 확인합니다**

Run: `uv run pytest tests/unit/test_register_prompts.py -v`
Expected: FAIL — `ModuleNotFoundError: scripts.register_prompts`

- [ ] **Step 3: 스크립트를 씁니다**

`scripts/register_prompts.py`:

```python
"""코드의 프롬프트 상수를 Langfuse production으로 올립니다 (멱등).

`AgentProfile`·`Section`의 `instruction`이 곧 fallback입니다 — 이 스크립트가 그 상수를
그대로 올려 코드와 Langfuse가 안 갈리게 합니다. production이 이미 같으면 건너뜁니다.

실행: `uv run python -m scripts.register_prompts`
(Langfuse 키가 `.env`에 있어야 합니다. 키가 없으면 아무것도 안 하고 끝냅니다.)
"""

from typing import Any

from heymoa_ai.infrastructure.analysis.sections import SECTIONS
from heymoa_ai.infrastructure.chat.profiles import PROFILES
from heymoa_ai.infrastructure.config import Settings


def _upsert(client: Any, name: str, content: str) -> str:
    """production이 `content`와 같으면 `"skipped"`, 아니면 새 버전을 만들고 `"created"`."""
    try:
        # cache_ttl_seconds=0으로 캐시를 건너뛰고 실제 production을 봅니다.
        current = client.get_prompt(name, label="production", cache_ttl_seconds=0)
    except Exception:
        current = None
    if current is not None and current.prompt == content:
        return "skipped"
    client.create_prompt(name=name, prompt=content, labels=["production"], type="text")
    return "created"


def main() -> None:
    settings = Settings()
    if not settings.langfuse_public_key.get_secret_value():
        print("Langfuse 키가 없습니다. 아무것도 안 합니다.")
        return

    from langfuse import Langfuse

    client = Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
    )

    items = [(s.prompt_name, s.instruction) for s in SECTIONS]
    items += [(p.prompt_name, p.instruction) for p in PROFILES.values()]
    for name, content in items:
        result = _upsert(client, name, content)
        print(f"{result:>7}  {name}")
    client.flush()


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 통과를 확인합니다**

Run: `uv run pytest tests/unit/test_register_prompts.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: 검사 넷을 돌립니다**

Run:
```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```
Expected: 전부 통과. `scripts/`는 `heymoa_ai` 패키지 밖이라 import-linter 계약에 안 걸립니다.

- [ ] **Step 6: pytest를 한 번 더 돌립니다**

Run: `uv run pytest`
Expected: 통과

- [ ] **Step 7: 커밋합니다**

```bash
git add scripts/__init__.py scripts/register_prompts.py pyproject.toml tests/unit/test_register_prompts.py
git commit -m "feat(prompts): 코드 상수를 Langfuse production으로 올리는 멱등 등록 스크립트 추가"
```

---

## 안 하는 것 (이 이슈 밖)

- **trace ↔ prompt 링크** — APP-132. fallback이 쓰이면 링크가 안 걸리기도 해서 프롬프트가 올라간 뒤에 붙입니다.
- **평가 데이터셋·스코어** — APP-131.
- **`pytest -m eval` 실행** — 프롬프트 *내용*을 안 바꿉니다(코드 상수 == 기존 지시문). 배선만 바뀌어서 eval이 재검증할 대상이 없습니다. Langfuse에서 내용을 실제로 고치기 시작하면 그때 돕니다.

## 성공 기준 (이슈)

- [ ] Langfuse에서 프롬프트를 고치면 재배포 없이 다음 요청에 반영됨 (`resolve_prompt`가 매 호출 `get_prompt` — SDK가 TTL 캐시)
- [ ] Langfuse를 꺼도(키 없음) 챗봇·분석이 fallback으로 정상 동작 — `test_키가_없으면_fallback을_그대로_돌려준다` + 기존 그래프 테스트가 settings 없이 통과
- [ ] `ruff` · `mypy` · `lint-imports` · `pytest` 통과 (두 번)
