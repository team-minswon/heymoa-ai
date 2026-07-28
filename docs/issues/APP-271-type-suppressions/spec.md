# APP-271 `Any`와 타입 억제 제거

## 착수 시점의 실제 수치

이슈 본문은 APP-266~272 이전에 센 것이다. 다시 셌다.

| | 이슈 본문 | 지금 | 왜 줄었나 |
|---|---|---|---|
| `type: ignore` (src) | 15 | **1** | APP-272가 mypy pydantic 플러그인을 켜면서 8개가 필요 없어졌다 |
| `noqa` (src) | 29 | 41 | 늘어난 게 아니라 처음부터 이 수였다. 대부분 `N815`(계약이 정한 mixedCase 필드명)라 지울 수 없다 |
| `-> Any` | 4 | 3 | `_build` 둘과 `_make_node` 하나 |
| `model: Any` | 2 | **0** | APP-272의 `GraphRuntime`이 `ChatModel`·`ToolCallingModel`로 좁혔다 |
| `checkpointer: Any` | 2 | **0** | APP-272가 `BaseCheckpointSaver`로 좁혔다 |
| `approvals: Any` | 1 | **0** | APP-272가 `ApprovalRegistry`로 좁혔다 |

**남은 것이 이슈가 말한 것과 다르다.** 진짜 남은 것은 경계의 `dict[str, Any]`다.

## 남은 다섯

```mermaid
flowchart TD
    A["`interrupt()` payload<br/>문자열 키 dict"] --> D["dataclass `ApprovalRequest`"]
    B["tool_call<br/>`call['name']` · `getattr`"] --> E["LangChain `ToolCall` TypedDict"]
    C["`config: dict[str, Any]`"] --> F["`RunnableConfig`"]
    G["`_build() -> Any`"] --> H["`CompiledStateGraph[...]`"]
    I["`ContextStrategy`가<br/>`HttpContextClient` 구체 클래스"] --> J["좁은 Protocol"]
```

타입은 기억이 아니라 설치된 라이브러리에서 확인했다 (context7은 API 키가 만료됐다).

| 무엇 | 실제 |
|---|---|
| `CompiledStateGraph` | `[StateT, ContextT, InputT, OutputT]` 4개 |
| `ToolCall` | `{name: str, args: dict, id: str \| None, type: NotRequired[...]}` |
| `RunnableConfig` | `tags` · `metadata` · `callbacks` · `run_name` · `recursion_limit` · `configurable` … |

## `interrupt()` payload의 함정

이슈가 짚은 대로 payload는 **checkpoint에 영속화된다.** dataclass로 바꿔서 직렬화 모양이
달라지면, 배포 순간 대기 중이던 승인이 재개될 때 깨진다.

**그래서 wire 모양은 dict 그대로 두고, 만들고 읽는 쪽만 타입을 씌운다.** dataclass는
`interrupt()`에 넣기 직전 `asdict()`로 풀고, 읽을 때는 dict에서 dataclass로 파싱한다.
기존 checkpoint의 payload도 같은 키라 그대로 읽힌다.

## APP-180을 여기서 닫는다

APP-180은 "둘 중 싼 것 하나"만 적고 결론이 없다(Backlog). 여기서 정한다.

**`isinstance(model, Runnable)` 가드로 degrade한다.** 이유는 셋이다.

- `cast` 둘이 사라진다. 타입으로 못 좁히는 것을 cast로 가리는 것이 APP-271이 지우려는 것이다
- 비-Runnable 어댑터 + Langfuse 켜짐에서 불투명한 `TypeError` 대신 정의된 동작이 난다
- 두 그래프가 같은 방식이 된다 (APP-180 성공 기준)

파이프를 요구하는 Protocol을 만드는 쪽은 안 고른다. `Runnable.__or__`의 오버로드가
넓어서 Protocol로 옮기면 그 자체가 새로운 `Any` 덩어리가 된다.

## 안 건드리는 것

- **`noqa: N815` 30개.** 계약이 `actionItems`처럼 mixedCase로 정했다. 이름을 바꾸면 계약이 깨진다
- **`noqa: BLE001` 5개.** 넓은 `except`가 필요한 자리인지는 APP-273이 판정한다
- **`errors.py`의 `type: ignore[method-assign]` 1개.** FastAPI의 `app.openapi`를 갈아끼우는
  자리라 다른 방법이 없다. 이유를 한 줄 단다
- **제네릭 인자로 쓰인 `Any`.** `BaseCheckpointSaver[Any]`·`AsyncConnectionPool[Any]`는
  라이브러리가 요구하는 모양이다

## 성공 기준

- 그래프 파일에 `-> Any`가 없다
- 이유가 안 적힌 `type: ignore`가 없다
- `ContextStrategy`가 구체 클래스를 참조하지 않는다
- 승인 payload를 문자열 키로 꺼내는 곳이 없다
- 네 검사 통과, pytest 2회
