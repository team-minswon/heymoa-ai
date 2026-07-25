# trace ↔ 프롬프트 버전 링크 구현 계획 (APP-132)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Langfuse trace의 generation에 "이 답을 낸 프롬프트가 몇 버전인가"가 보이고, 그 버전을 누르면 프롬프트 관리 화면으로 이어지게 합니다.

**Architecture:** APP-130의 `resolve_prompt`가 텍스트만 돌려줘서 링크가 안 걸립니다. 반환형을 `ResolvedPrompt(text, langfuse_prompt)`로 넓혀 프롬프트 client를 함께 흘립니다. 두 그래프 호출부는 `langfuse_prompt`가 **있을 때만** `ChatPromptTemplate`에 `metadata={"langfuse_prompt": ...}`를 실어 파이프로 돌립니다 — langfuse LangChain 콜백이 `on_chain_start`에서만 프롬프트를 등록하고 LLM run에 링크하기 때문입니다. 없으면(키 없음·fallback) 기존 direct `ainvoke` 그대로라 비-Runnable fake 테스트가 그대로 돕니다.

**Tech Stack:** langfuse v4.14.1 (`get_prompt().is_fallback`, LangChain `CallbackHandler`), LangChain `ChatPromptTemplate`/`MessagesPlaceholder`, LangGraph.

## Global Constraints

- **의존은 안쪽으로만.** 변경은 전부 `infrastructure`. `langfuse`·`langchain` import는 `domain`·`application`에서 금지. 확인: `uv run lint-imports --cache-dir .cache/import-linter`
- **한국어는 전부 존댓말.** 주석·docstring·커밋 메시지·PR 본문.
- **커밋 제목은 명사형.** `<type>(scope): 한글 명사형` — PR 번호 없음.
- **검사 넷 다, pytest는 두 번:** `uv run ruff check .` · `uv run mypy` · `uv run lint-imports --cache-dir .cache/import-linter` · `uv run pytest` (두 번 — 같은 DB 재사용 시 두 번째에 깨지는 게 있습니다).
- **링크의 물리 (소스·문서·런타임 확인 완료):**
  - langfuse 콜백은 `on_chain_start`에서만 `metadata["langfuse_prompt"]`를 `_prompt_to_parent_run_map[parent_run_id]`에 등록하고, `on_llm_start`가 부모 run을 거슬러 올라가 찾아 generation에 붙입니다. **LLM invoke config metadata에 직접 넣으면 strip만 되고 등록이 안 됩니다.** `template | model` 파이프라야 template(자식 chain)이 등록하고 model이 같은 부모에서 찾습니다.
  - **fallback이 쓰이면 링크를 만들지 않습니다** (langfuse 공식 문서). `get_prompt(..., fallback=...)`이 돌려준 client의 `.is_fallback`이 `True`면 `langfuse_prompt=None`.
  - `ChatPromptTemplate.from_template`은 과거 링크를 깨뜨린 이슈(langfuse#5374)가 있어 쓰지 않습니다. `from_messages`에 **메시지 인스턴스**를 넣으면 content의 `{}`가 변수로 해석되지 않아 전사 중괄호가 안전합니다(런타임 확인 완료).
- **프롬프트 등록 스크립트·eval은 안 건드립니다.** 프롬프트 *내용*이 안 바뀌므로 `pytest -m eval` 미실행.

## 작업 순서

```mermaid
flowchart LR
    T1["Task 1<br/>`resolve_prompt` → `ResolvedPrompt`<br/>+ 호출부는 `.text`만 (링크 없음)"] --> T2["Task 2<br/>chat `_agent` 링크 경로<br/>+ probe 테스트"]
    T1 --> T3["Task 3<br/>analysis `_make_node` 링크 경로<br/>+ probe 테스트"]
```

Task 1이 반환형을 넓히고 두 호출부를 그대로 살립니다(순수 리팩터, 기존 그래프 테스트가 가드). Task 2·3은 서로 독립이라 한쪽만 리뷰에서 반려해도 됩니다 — 같은 `if resolved.langfuse_prompt is not None:` 패턴을 chat과 analysis에 각각 붙이고, 각자 probe 테스트로 metadata가 실렸는지 증명합니다.

---

### Task 1: `resolve_prompt` 반환형을 `ResolvedPrompt`로 확장

**Files:**
- Modify: `src/heymoa_ai/infrastructure/prompts.py`
- Modify: `src/heymoa_ai/infrastructure/chat/graph.py:272-275` (`.text`만 꺼내 쓰기 — 링크는 Task 2)
- Modify: `src/heymoa_ai/infrastructure/analysis/graph.py:211-214` (`.text`만 꺼내 쓰기 — 링크는 Task 3)
- Test: `tests/unit/test_prompts.py`

**Interfaces:**
- Produces:
  - `class ResolvedPrompt(NamedTuple): text: str; langfuse_prompt: Any | None`
  - `resolve_prompt(name: str, fallback: str, settings: Settings | None) -> ResolvedPrompt` — 키 없음/`settings is None`/`.is_fallback`이면 `ResolvedPrompt(fallback, None)`, 정상이면 `ResolvedPrompt(client.prompt, client)`.

- [ ] **Step 1: 기존 3개를 새 반환형으로 고치고 `.is_fallback` 2개를 추가합니다**

`tests/unit/test_prompts.py`의 앞 3개 테스트를 `.text` 단언으로 바꾸고, `_Prompt`에 `is_fallback`을 답니다. `test_섹션과_프로필에_prompt_name이_다_있다`는 그대로 둡니다:

```python
def test_settings가_None이면_fallback을_그대로_돌려준다() -> None:
    resolved = resolve_prompt("chat/meeting", "코드-상수", None)
    assert resolved.text == "코드-상수"
    assert resolved.langfuse_prompt is None


def test_키가_없으면_fallback을_그대로_돌려준다() -> None:
    settings = Settings(langfuse_public_key=SecretStr(""))
    resolved = resolve_prompt("chat/meeting", "코드-상수", settings)
    assert resolved.text == "코드-상수"
    assert resolved.langfuse_prompt is None


def test_키가_있으면_langfuse에서_당기고_client를_링크로_준다(monkeypatch: Any) -> None:
    settings = Settings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )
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

    resolved = resolve_prompt("chat/meeting", "코드-상수", settings)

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
    settings = Settings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )

    class _Prompt:
        prompt = "코드-상수"
        is_fallback = True

    monkeypatch.setattr(prompts_module, "get_client", lambda: type("C", (), {
        "get_prompt": lambda self, name, /, **kw: _Prompt()
    })())

    resolved = resolve_prompt("chat/meeting", "코드-상수", settings)

    assert resolved.text == "코드-상수"
    assert resolved.langfuse_prompt is None
```

- [ ] **Step 2: 실패를 확인합니다**

Run: `uv run pytest tests/unit/test_prompts.py -v`
Expected: FAIL — `AttributeError: 'str' object has no attribute 'text'` (아직 `str`을 돌려줍니다).

- [ ] **Step 3: `prompts.py`의 반환형을 넓힙니다**

`src/heymoa_ai/infrastructure/prompts.py` — `resolve_prompt`를 통째로 교체합니다. import·상수(`FETCH_TIMEOUT_SECONDS`·`MAX_RETRIES`)·docstring은 그대로 두고 `NamedTuple`만 추가합니다:

```python
from typing import Any, NamedTuple

from langfuse import get_client

from heymoa_ai.infrastructure.config import Settings

__all__ = ["ResolvedPrompt", "resolve_prompt"]


class ResolvedPrompt(NamedTuple):
    """`text`는 렌더에 쓰는 지시문, `langfuse_prompt`는 trace 링크용 프롬프트 client입니다.

    `langfuse_prompt`가 `None`이면 링크할 버전이 없다는 뜻입니다 — 키가 없거나(코드 상수),
    Langfuse 조회가 실패해 fallback(코드 상수)으로 답한 경우입니다. 호출부는 이 값이 있을
    때만 `ChatPromptTemplate` metadata에 실어 링크를 겁니다.
    """

    text: str
    langfuse_prompt: Any | None
```

`resolve_prompt` 본문(`FETCH_TIMEOUT_SECONDS`·`MAX_RETRIES` 정의 아래):

```python
def resolve_prompt(name: str, fallback: str, settings: Settings | None) -> ResolvedPrompt:
    """`name`의 production 프롬프트를 돌려줍니다. 키가 없으면 `fallback` 그대로.

    `label="production"`으로 고정합니다 — 배포에 쓰는 버전만 봅니다. `type="text"`는
    우리 지시문에 변수가 없어서입니다(변수가 있으면 `get_langchain_prompt()`가 필요합니다).

    `.is_fallback`이면 링크를 만들지 않습니다. fallback은 코드 상수라 Langfuse에 대응하는
    버전이 없고, 공식 문서도 fallback이 쓰이면 링크하지 말라고 합니다.
    """
    if settings is None or not settings.langfuse_public_key.get_secret_value():
        return ResolvedPrompt(fallback, None)
    client = get_client().get_prompt(
        name,
        label="production",
        type="text",
        fallback=fallback,
        max_retries=MAX_RETRIES,
        fetch_timeout_seconds=FETCH_TIMEOUT_SECONDS,
    )
    return ResolvedPrompt(client.prompt, None if client.is_fallback else client)
```

- [ ] **Step 4: 두 호출부가 `.text`만 꺼내 쓰게 최소 수정합니다** (링크는 Task 2·3)

`chat/graph.py:272-275` — `instruction` 대입을 두 줄로:

```python
        resolved = await asyncio.to_thread(
            resolve_prompt, profile.prompt_name, profile.instruction, self._settings
        )
        system = CachedPrompt(prefix=prefix, instruction=resolved.text).render()
```

`analysis/graph.py:211-214` — 마찬가지로:

```python
            resolved = await asyncio.to_thread(
                resolve_prompt, section.prompt_name, section.instruction, self._settings
            )
            prompt = CachedPrompt(prefix=state["transcript"], instruction=resolved.text).render()
```

- [ ] **Step 5: 통과를 확인합니다**

Run: `uv run pytest tests/unit/test_prompts.py -v`
Expected: PASS (5 passed).

- [ ] **Step 6: 검사 넷을 돌립니다**

Run:
```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```
Expected: 전부 통과. 기존 그래프 테스트(`test_analysis_graph.py`·`test_chat_graph.py`)는 settings 없이 돌아 `langfuse_prompt=None`, direct `ainvoke` 경로 그대로라 안 깨집니다.

- [ ] **Step 7: pytest를 한 번 더 돌립니다**

Run: `uv run pytest`
Expected: 통과.

- [ ] **Step 8: 커밋합니다**

```bash
git add src/heymoa_ai/infrastructure/prompts.py \
        src/heymoa_ai/infrastructure/chat/graph.py \
        src/heymoa_ai/infrastructure/analysis/graph.py \
        tests/unit/test_prompts.py
git commit -m "feat(prompts): resolve_prompt 반환형을 ResolvedPrompt로 확장"
```

---

### Task 2: chat `_agent` 링크 경로

**Files:**
- Modify: `src/heymoa_ai/infrastructure/chat/graph.py` (import + `_agent`)
- Test: `tests/unit/test_chat_graph.py`

**Interfaces:**
- Consumes: `ResolvedPrompt`(Task 1), `resolve_prompt`
- Produces: `_agent`가 `resolved.langfuse_prompt`가 있을 때 `ChatPromptTemplate.from_messages([SystemMessage(system), MessagesPlaceholder("messages")])`에 `metadata={"langfuse_prompt": ...}`를 실어 `(template | model).ainvoke({"messages": state["messages"]})`로 돕니다.

- [ ] **Step 1: probe 콜백으로 metadata가 실리는지 보는 실패 테스트를 씁니다**

`tests/unit/test_chat_graph.py` 끝에 추가합니다. 상단 import에 `from langchain_core.callbacks import BaseCallbackHandler`와 `from heymoa_ai.infrastructure.chat import graph as chat_graph`를 더합니다:

```python
class _Probe(BaseCallbackHandler):
    """`on_chain_start`의 metadata를 모읍니다 — langfuse가 링크를 등록하는 바로 그 자리입니다."""

    def __init__(self) -> None:
        self.metadatas: list[dict[str, Any]] = []

    def on_chain_start(
        self, serialized: Any, inputs: Any, *, metadata: Any = None, **kwargs: Any
    ) -> None:
        if metadata:
            self.metadatas.append(metadata)


async def test_langfuse_prompt가_있으면_노드가_template_metadata로_실어_보낸다(
    monkeypatch: Any,
) -> None:
    from heymoa_ai.infrastructure.prompts import ResolvedPrompt

    sentinel = object()
    monkeypatch.setattr(
        chat_graph, "resolve_prompt", lambda *a: ResolvedPrompt("시스템 지시문", sentinel)
    )
    probe = _Probe()
    agent = LangGraphChatAgent(
        _model("안녕하세요"), _client(_route), callbacks=[probe]
    )

    async for _ in agent.stream(_turn()):
        pass

    linked = [m for m in probe.metadatas if m.get("langfuse_prompt") is sentinel]
    assert linked, "노드가 langfuse_prompt를 metadata로 싣지 않았습니다"


async def test_langfuse_prompt가_없으면_template를_끼우지_않는다(monkeypatch: Any) -> None:
    """비-Runnable fake·fallback 경로가 그대로 돌아야 합니다 — 링크가 없으면 direct ainvoke."""
    from heymoa_ai.infrastructure.prompts import ResolvedPrompt

    monkeypatch.setattr(
        chat_graph, "resolve_prompt", lambda *a: ResolvedPrompt("시스템 지시문", None)
    )
    probe = _Probe()
    agent = LangGraphChatAgent(_model("안녕하세요"), _client(_route), callbacks=[probe])

    async for _ in agent.stream(_turn()):
        pass

    assert not any("langfuse_prompt" in m for m in probe.metadatas)
```

- [ ] **Step 2: 실패를 확인합니다**

Run: `uv run pytest tests/unit/test_chat_graph.py -k langfuse_prompt -v`
Expected: `test_langfuse_prompt가_있으면...` FAIL (링크 분기가 아직 없어 metadata에 `langfuse_prompt`가 안 실림). 없는 쪽은 이미 PASS.

- [ ] **Step 3: import를 더합니다**

`chat/graph.py` 상단 `langchain_core.messages` import 블록 옆에:

```python
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
```

- [ ] **Step 4: `_agent`에 링크 분기를 답니다**

`_agent`의 `reply = await model.ainvoke([SystemMessage(system), *state["messages"]])`를 아래로 교체합니다 (`resolved`는 Task 1에서 이미 있습니다):

```python
        if resolved.langfuse_prompt is not None:
            # 링크는 template의 on_chain_start에서만 등록됩니다 (LLM config metadata는 strip만 됨).
            # `from_template`이 아니라 `from_messages`+메시지 인스턴스를 쓰는 이유:
            #   `from_template`은 과거 링크를 깨뜨린 이슈(langfuse#5374)가 있고,
            #   메시지 인스턴스는 content의 `{}`를 변수로 오해하지 않습니다(전사 중괄호 안전).
            template = ChatPromptTemplate.from_messages(
                [SystemMessage(system), MessagesPlaceholder("messages")]
            )
            template.metadata = {"langfuse_prompt": resolved.langfuse_prompt}
            reply = await (template | model).ainvoke({"messages": state["messages"]})
        else:
            reply = await model.ainvoke([SystemMessage(system), *state["messages"]])
        return {"messages": [reply]}
```

- [ ] **Step 5: 통과를 확인합니다**

Run: `uv run pytest tests/unit/test_chat_graph.py -k langfuse_prompt -v`
Expected: 2 passed.

- [ ] **Step 6: 검사 넷을 돌립니다**

Run:
```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```
Expected: 전부 통과. `model`은 `Any`라 `template | model` 파이프가 mypy에 걸리지 않습니다.

- [ ] **Step 7: pytest를 한 번 더 돌립니다**

Run: `uv run pytest`
Expected: 통과.

- [ ] **Step 8: 커밋합니다**

```bash
git add src/heymoa_ai/infrastructure/chat/graph.py tests/unit/test_chat_graph.py
git commit -m "feat(chat): 프롬프트 링크용 ChatPromptTemplate 배선"
```

---

### Task 3: analysis `_make_node` 링크 경로

**Files:**
- Modify: `src/heymoa_ai/infrastructure/analysis/graph.py` (import + `_make_node`)
- Test: `tests/unit/test_analysis_metadata.py`

**Interfaces:**
- Consumes: `ResolvedPrompt`(Task 1), `resolve_prompt`
- Produces: `_make_node`가 `resolved.langfuse_prompt`가 있을 때 `ChatPromptTemplate.from_messages([HumanMessage(content=prompt)])`에 metadata를 실어 `(template | self._model).ainvoke({})`로 돕니다. 없으면 기존 `self._model.ainvoke(prompt)`.

- [ ] **Step 1: probe 테스트를 씁니다**

`tests/unit/test_analysis_metadata.py` 끝에 추가합니다. 상단에 `from langchain_core.callbacks import BaseCallbackHandler`, `from langchain_core.language_models.fake_chat_models import GenericFakeChatModel`, `from langchain_core.messages import AIMessage`, `from heymoa_ai.infrastructure.analysis import graph as analysis_graph`를 더합니다:

```python
class _Probe(BaseCallbackHandler):
    def __init__(self) -> None:
        self.metadatas: list[dict[str, Any]] = []

    def on_chain_start(
        self, serialized: Any, inputs: Any, *, metadata: Any = None, **kwargs: Any
    ) -> None:
        if metadata:
            self.metadatas.append(metadata)


async def test_langfuse_prompt가_있으면_노드가_template_metadata로_실어_보낸다(
    monkeypatch: Any,
) -> None:
    from heymoa_ai.infrastructure.prompts import ResolvedPrompt

    sentinel = object()
    monkeypatch.setattr(
        analysis_graph, "resolve_prompt", lambda *a: ResolvedPrompt("지시문", sentinel)
    )
    # 링크 경로는 실제 Runnable을 씁니다 — 세 섹션이 세 번 부르니 답도 셋.
    model = GenericFakeChatModel(
        messages=iter([AIMessage("개요"), AIMessage("- 할 일"), AIMessage("- 인사이트")])
    )
    probe = _Probe()

    await LangGraphAnalyzer(model, callbacks=[probe]).analyze(TRANSCRIPT, run_key="t")

    linked = [m for m in probe.metadatas if m.get("langfuse_prompt") is sentinel]
    assert linked, "노드가 langfuse_prompt를 metadata로 싣지 않았습니다"
```

`StubModel`을 쓰던 기존 `test_실행에_feature와_run_key가_실린다`는 그대로 둡니다 — `SpyGraph`가 노드를 우회하니 링크 분기를 안 탑니다.

- [ ] **Step 2: 실패를 확인합니다**

Run: `uv run pytest tests/unit/test_analysis_metadata.py -k langfuse_prompt -v`
Expected: FAIL — metadata에 `langfuse_prompt`가 없습니다.

- [ ] **Step 3: import를 더합니다**

`analysis/graph.py` 상단에:

```python
from typing import Any, Protocol, TypedDict, cast  # 기존 typing import에 cast 추가
...
from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
```

- [ ] **Step 4: `_make_node`에 링크 분기를 답니다**

`_make_node` 안의 `message = await self._model.ainvoke(prompt)`를 교체합니다 (`resolved`·`prompt`는 Task 1에서 이미 있습니다):

```python
            if resolved.langfuse_prompt is not None:
                # 링크는 template의 on_chain_start에서만 등록됩니다 (LLM config metadata는 strip만 됨).
                # `from_template`이 아니라 메시지 인스턴스를 쓰는 이유: content의 `{}`(전사 중괄호)를
                # 변수로 오해하지 않고, `from_template`의 과거 링크 파손(langfuse#5374)을 피합니다.
                template = ChatPromptTemplate.from_messages([HumanMessage(content=prompt)])
                template.metadata = {"langfuse_prompt": resolved.langfuse_prompt}
                # 링크 경로의 model은 항상 실제 Runnable(ChatOpenAI)입니다. Protocol을 좁힙니다.
                message = await (template | cast(Runnable[Any, Any], self._model)).ainvoke({})
            else:
                message = await self._model.ainvoke(prompt)
            return {section.key: str(message.content).strip()}
```

- [ ] **Step 5: 통과를 확인합니다**

Run: `uv run pytest tests/unit/test_analysis_metadata.py -k langfuse_prompt -v`
Expected: PASS.

- [ ] **Step 6: 검사 넷을 돌립니다**

Run:
```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```
Expected: 전부 통과. `FakeModel`을 쓰는 기존 `test_analysis_graph.py`는 settings 없이 돌아 direct 경로 그대로라 안 깨집니다.

- [ ] **Step 7: pytest를 한 번 더 돌립니다**

Run: `uv run pytest`
Expected: 통과.

- [ ] **Step 8: 커밋합니다**

```bash
git add src/heymoa_ai/infrastructure/analysis/graph.py tests/unit/test_analysis_metadata.py
git commit -m "feat(analysis): 프롬프트 링크용 ChatPromptTemplate 배선"
```

---

## 안 하는 것 (이 이슈 밖)

- **프롬프트 등록 스크립트·eval** — 프롬프트 *내용*을 안 바꿉니다. 배선만 바뀌어 `pytest -m eval`이 재검증할 대상이 없습니다.
- **평가 데이터셋·스코어** — APP-131.
- **실제 Langfuse에서 링크 육안 확인** — 자체 호스팅 Langfuse 키가 있는 환경에서 한 번 확인하면 좋지만, 코드로는 probe 테스트가 "metadata에 프롬프트 client가 실린다"까지 증명합니다. 그 이후 등록·링크는 검증된 langfuse 콜백의 몫입니다.

## 성공 기준 (이슈)

- [ ] Langfuse trace의 generation에 프롬프트 버전이 보임 / 버전 클릭 시 프롬프트 관리 화면으로 이어짐 — probe 테스트가 두 그래프 모두 `langfuse_prompt` client를 template metadata로 싣는 것을 증명합니다(등록·링크는 검증된 langfuse 콜백이 수행).
- [ ] fallback·키 없음이면 링크를 안 만듦 — `test_fallback이_쓰이면_링크를_만들지_않는다` + 없는-경로 probe 테스트.
- [ ] `ruff` · `mypy` · `lint-imports` · `pytest` 통과 (두 번).