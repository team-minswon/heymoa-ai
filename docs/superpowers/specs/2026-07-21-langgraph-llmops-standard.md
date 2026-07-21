# LangGraph 구현 표준 · LLMOps

- 날짜: 2026-07-21 · 상태: 승인됨 · 범위: 그래프 런타임, 관측, 평가
- 상위: [기반 설계](2026-07-21-heymoa-agent-foundation-design.md) — 레이어·툴체인·작업 규약은 그쪽

검증 기준: langgraph 1.2.9 / langgraph-checkpoint 4.1.1 / langgraph-prebuilt 1.1.0 / langchain-core 1.5.0.
아래 🔬 표시는 **설치본 소스를 읽고 런타임으로 재현한 것**이다. 문서만 보고 적은 것과 구분한다.

---

## 1. 🔴 시크릿은 `context=`로만 — 계약 문서가 틀렸다

`CLAUDE.md`와 `contracts/agent-chat-flow.md`는 "`toolCredentials`는 config(`configurable`)로 주입하면 안전하다"고 말한다.
**절반만 맞다.**

🔬 재현:

```python
cfg = {"configurable": {"thread_id": "t1", "linear_token": "lin_api_CANARY_SCALAR"}}
await graph.ainvoke({"n": []}, cfg)
(await graph.aget_state(cfg)).metadata
# {'source':'loop','step':1,'parents':{},'linear_token':'lin_api_CANARY_SCALAR'}
#                                        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ DB에 남는다
```

원인은 `langgraph/checkpoint/base/__init__.py`의 `get_checkpoint_metadata` — `config["configurable"]`과
`config["metadata"]`의 **str·int·bool·float를 전부 checkpoint metadata로 복사**한다.
제외되는 건 `EXCLUDED_METADATA_KEYS`(thread_id·checkpoint_* 등)와 `__` 접두 키뿐이다.
Postgres saver는 그 metadata를 `checkpoints.metadata` JSONB에 그대로 INSERT한다.

dict로 감싸면 복사되지 않지만 **그건 문서화되지 않은 구현 세부다. 의존하지 마라.**

### 올바른 통로: `context_schema=` + `context=`

Runtime은 `configurable["__pregel_runtime"]`에 담긴다 — `__` 접두라 metadata 복사에서 빠지고 state 채널도 아니다.

🔬 재현: 같은 토큰을 `context=`로 넣으면 metadata·state·checkpoint 전체 덤프 어디에도 없고, 노드에서는 읽힌다.

```python
@dataclass(frozen=True)
class ToolCredentials:
    github_token: str | None = None
    linear_token: str | None = None
    def __repr__(self) -> str:          # 로그 유출 방지
        return "ToolCredentials(<redacted>)"

graph = StateGraph(S, context_schema=ToolCredentials).compile(checkpointer=saver)
await graph.ainvoke(inp, cfg, context=ToolCredentials(linear_token=...))

def node(state, runtime: Runtime[ToolCredentials]):
    token = runtime.context.linear_token
```

툴 안에서는 `runtime: ToolRuntime` 주입 파라미터를 쓴다.

> **상위 계약 수정 필요.** `../docs/contracts/agent-chat-flow.md`의 "toolCredentials는 LangGraph config로 주입
> (state 금지 — checkpoint에 영속화되면 안 됨)"은 `configurable`이 안전하다는 오해를 준다.
> `contracts/`는 미러라 이 리포에서 못 고친다 — 계약 리포에 별도 이슈로 올려야 한다.

**방어선은 하나로 두지 않는다:** `context=` 사용 + `__repr__` 마스킹 + 로깅 필터 + **checkpoint 덤프에
토큰 문자열이 없음을 단언하는 통합 테스트**.

---

## 2. 멱등성 — LangGraph에 기능이 없다. 직접 만든다

🔬 `thread_id` 재사용은 "이어쓰기"이지 재실행 방지가 아니다:

| 호출 | 결과 |
|---|---|
| `ainvoke(input, cfg)` 2회차 | **노드 전부 재실행** ❌ |
| `ainvoke(None, cfg)` (완료 상태) | 상태 반환, **노드 0회** ✅ |
| `ainvoke(None, cfg)` (중단 상태) | 실패 노드부터 재개, 완료 노드 재실행 없음 ✅ |
| `aget_state(cfg).next` | 완료면 `()` ← **완료 판정 근거** |

```python
cfg = {"configurable": {"thread_id": f"analysis:{analysis_id}"}}
snap = await graph.aget_state(cfg)

if snap.created_at is None:      # 최초
    result = await graph.ainvoke(to_state(payload), cfg, context=ctx, durability="sync")
elif snap.next == ():            # 완료 → 재실행 금지, callback만 재발송
    result = snap.values
else:                            # 중단 → 이어받기
    result = await graph.ainvoke(None, cfg, context=ctx, durability="sync")
```

계약의 "이미 완료된 잡이면 callback을 재발송한다. 새 작업을 만들지 않는다"와 정확히 맞는다.

**경합은 별도로 막는다.** 두 요청이 동시에 "체크포인트 없음"을 보면 둘 다 시작한다.
`analysis_jobs(analysis_id PK, status)` 테이블 + `INSERT ... ON CONFLICT DO NOTHING`의 rowcount로 소유권을 정한다.
이 테이블은 §3의 재시작 복구에도 필요하다. (Postgres advisory lock은 세션 스코프라 커넥션 풀에서 다루기 까다롭다)

---

## 3. durability · 재시작

`durability=`는 **compile이 아니라 호출 시점 인자**다. 기본값은 `"async"`.

| 모드 | 이 프로젝트 |
|---|---|
| `"exit"` | ❌ 크래시 복구 불가 |
| `"async"` | **채팅** — 지연 민감, 재실행 저렴 |
| `"sync"` | **분석** — 재실행이 비싸고(전사 전체 LLM) 202 이후라 지연 무관 |

**백그라운드 실행: 별도 워커를 지금 도입하지 않는다.** checkpointer가 이미 durable 큐의 절반이다.
남은 절반은 "누가 재개를 트리거하는가"이고 `analysis_jobs` + lifespan reconciler로 충분하다.
워커를 넣으면 브로커가 늘고 §1의 credential 경계가 프로세스 하나 더 늘어난다.

- `asyncio.create_task` + **강한 참조 set 유지**(안 잡으면 GC가 수거한다)
- 부팅 시 `status IN ('accepted','running')` 행을 `ainvoke(None, cfg)`로 재개
- **노드는 재실행될 수 있다** → callback 발송을 노드로 만들지 마라. 그래프 밖에 둔다
- SIGTERM에 `RunControl.request_drain()` → `GraphDrained` catch. super-step 경계에서만 멈추는 cooperative 방식

노드 내결함성(langgraph≥1.2): LLM·외부 API 노드에만 `RetryPolicy(max_attempts=3)` +
`TimeoutPolicy(run_timeout=..., idle_timeout=...)`(async 노드만). 기본 `retry_on`은 4xx를 재시도하지 않는다 — 원하는 동작이다.
순수 변환 노드에는 붙이지 마라.

---

## 4. SSE 스트리밍

`astream(stream_mode=["updates","messages","custom"])`를 쓴다.
**`astream_events(version="v3")`는 문서가 권장하지만 소스에 `@beta("experimental")`가 붙어 있다 — 코드를 믿고 보류.**

- 토큰: `mode == "messages"` → `(chunk, meta)`, `meta["langgraph_node"]`로 필터
- **도구 이벤트는 `stream_mode="tasks"`로 못 만든다** — 노드 단위라 `name`이 `"tools"`지 `"linear.create_issue"`가 아니다

계약의 `tool_call_start {toolCallId, tool}`는 **`updates`에서 합성한다**:

```python
# model 노드의 AIMessage.tool_calls  → tool_call_start
# tools 노드의 ToolMessage           → tool_call_result (tool_call_id로 짝이 맞는다)
#   ToolMessage.status == "error"    → 계약의 status: error에 1:1
```

**클라이언트 끊김**: 🔬 제너레이터를 소비하는 task를 cancel하면 취소가 그래프 내부까지 전파되고
(`b:end` 로그 없음), 상태는 `next=('b',)`로 남아 재개하면 완료 노드를 재실행하지 않는다.
Starlette가 disconnect 시 제너레이터를 닫으므로 대개 추가 조치가 필요 없다.
프록시가 낀 환경(server passthrough)에서는 `request.is_disconnected()` 감시 + `request_drain()` 병행.

---

## 5. 🔴 `ToolNode` 기본 에러 처리가 계약을 깬다

🔬 `langgraph-prebuilt 1.1.0`의 기본 `handle_tool_errors`는 `ToolInvocationError`(모델의 인자 오류)만 잡고
**나머지는 re-raise한다.** 0.x의 `True`(전부 catch)와 다르다.

즉 도구가 401을 던지면 **그래프가 죽고 스트림이 끝난다** — 계약은 "도구 401은 `tool_call_result(error)`이고
스트림은 계속된다"를 요구한다.

```python
def _tool_error_message(e: Exception) -> str:
    """사용자 표시용이 아니라 LLM에게 주는 지시문이다.
    ToolMessage(status="error")로 messages에 들어가 다음 모델 턴의 입력이 된다."""
    if isinstance(e, ToolAuthError):        # 401/403
        return "연동이 만료되어 이 도구를 쓸 수 없습니다. 도구 없이 답을 이어가고 재연동을 안내하세요."
    return f"도구 실행 실패: {type(e).__name__}. 다른 방법을 시도하세요."

ToolNode(tools, handle_tool_errors=_tool_error_message)   # 기본값에 맡기지 않는다
```

계약의 "agent는 실패를 반영해 응답을 이어감"이 이 메커니즘으로 구현된다.
SSE로 나갈 `summary: "연동 만료"`는 `ToolMessage.status`를 보고 별도 매핑한다.

---

## 6. state 스키마와 안티패턴

`TypedDict` + `Annotated` reducer가 기본이다. pydantic BaseModel도 되지만 스텝마다 검증 비용이 붙고
**경계 검증은 `presentation/schemas/`가 이미 한다** — state에서 중복할 이유가 없다.

```python
class AnalysisState(TypedDict):
    segments: list[dict]
    overview: str | None
    action_items: Annotated[list[dict], operator.add]   # 병렬 fan-out → reducer 필수
```

reducer 없는 키에 두 노드가 동시에 쓰면 `InvalidUpdateError`다.

**안티패턴** — 전부 이 프로젝트에서 실제로 밟을 수 있는 것들:
1. 시크릿·거대 payload를 state에 (checkpoint 비대 + 유출)
2. 노드 안에서 side-effect(callback POST) — 재개 시 중복 발화
3. `add_messages` 없이 messages를 list로 — 히스토리가 매 스텝 덮어써진다
4. 완료 판정을 자체 플래그로 — `snapshot.next == ()`가 정답
5. 비멱등 노드에 `RetryPolicy`
6. 서브그래프에 `set_node_defaults`가 상속된다고 가정 — **상속되지 않는다**

**서브그래프는 쓰지 않는다.** 엔드포인트 2개 규모에서 분석 그래프 1 + 채팅 그래프 1로 충분하다.
checkpoint namespace가 중첩되고 스트리밍에 `subgraphs=True`가 필요해지는 비용만 남는다.

---

## 7. 관측 — Langfuse

**Cloud 무료 티어로 시작한다.** 셀프호스팅 v3는 컨테이너 6개(web·worker·Postgres·ClickHouse·Redis·MinIO),
권장 리소스 ~11 CPU / 25 GiB다. ClickHouse·Redis·S3는 **필수이고 대체 불가**다.
로컬 개발 비용으로 과하다. 데이터 주권이 필요해지면 그때 이전하고, 그때도 Postgres는 우리 인스턴스에
`langfuse` DB를 파서 재사용한다.

```python
from langfuse.langchain import CallbackHandler          # v3+ 경로 (구 langfuse.callback)

await graph.astream(inp, config={"callbacks": [handler]}, context=ctx)
```

- **호출별 `config={"callbacks": [...]}`.** 전역 등록은 공식 경로가 아니다
- `session_id = chatId = thread_id` — **자동 연결되지 않는다.** 셋을 같은 키로 수동 정렬한다
- 202+callback 잡은 contextvars가 태스크 경계를 못 넘는다 → **백그라운드 함수 자체를 루트 관측으로 감싼다**
- flush: FastAPI lifespan shutdown에서 `langfuse.shutdown()`. 단명 잡은 `flush()`
- **`@observe`를 SSE 엔드포인트에 직접 붙이지 않는다** — trace 분할·latency 오기록 이슈가 여럿 보고돼 있다.
  제너레이터 내부에서 명시적 컨텍스트 매니저 + `try/finally`
- **마스킹 필수**: v4의 `mask_otel_spans`로 키 이름 + **값 기반** 이중 방어. 키 이름만으로는 토큰이
  프롬프트 본문에 섞인 경우를 못 잡는다
- Langfuse는 **infrastructure다.** `ObservabilityPort` 뒤에 숨긴다 — `application/`에 import되면 import-linter가 잡는다

**빼는 것:** Prompt Management(프롬프트는 코드에 — git 밖으로 나가면 PR 규약을 우회하고 롤백 원자성이 깨진다) ·
Datasets/Experiments(분석 로직 안정화 후) · `should_export_span=lambda: True`(일반 APM은 분리).

---

## 8. 테스트 — 4층

기존 3층(§기반설계 3.5)에 `eval` 마커를 추가한다.

```toml
markers = [
    "unit: 아무것도 띄우지 않는다",
    "integration: 앱 + Postgres 컨테이너",
    "e2e: 실제 포트로 뜬 앱",
    "eval: LLM 판정 — 돈이 든다. PR은 smoke subset, 전체는 nightly",
]
```

### `tests/unit` — LLM 콜 0

- **결정론적 groundedness**: `actionItems[].assignee` ⊆ 전사 화자 집합, 인용 타임스탬프가 범위 내.
  **이건 집합 연산이다. judge를 쓰지 마라**
- 스키마·필수 필드·경계, SSE 이벤트 순서(계약 준수는 100% 결정론)
- **`agentevals` trajectory match** — LangGraph 공식, 순수 함수, LLM 콜 0.
  `superset` + `tool_args_match_mode="ignore"`가 실무 기본값이다.
  `strict`는 순서가 진짜 계약일 때만 — agent는 정당하게 다른 경로를 택하고 테스트가 깨진다
- 노드 직접 호출 + `GenericFakeChatModel` 주입으로 그래프 흐름·도구 라우팅
- **`toolCredentials` 누출 불변식** — checkpoint 덤프 grep. **보안 단언이지 eval이 아니다**
- error injection: 도구가 429/500/timeout을 던질 때 복구 경로

### `tests/integration` — 배관만 본다

`pytest-recording` 카세트로 LLM 응답 1회 녹화 후 재생.
**`vcr_config()`에서 `Authorization`·`toolCredentials` redact 필수** — 이 리포는 `.harness/`가 GitHub에 push된다.

### `tests/eval` — 돈이 든다

- **PR**: 20~30 골든, faithfulness만, 절대 하한 게이트. `paths` 필터로 프롬프트·그래프가 바뀐 PR에서만
- **nightly**: 100~200 골든, faithfulness + coverage + judge

### 도구 선택

| | 채택 | 이유 |
|---|---|---|
| `agentevals` | **넣는다** | LangGraph 공식, 결정론 모드는 LLM 콜 0 → unit 층에 그냥 들어간다 |
| DeepEval | **eval 층만** | pytest 네이티브. `assert_test()`가 `AssertionError`를 던져 CI가 잡는다. `-c` 캐시 |
| RAGAS `FaithfulnesswithHHEM` | **먼저 시도** | HHEM은 <600MB RAM·CPU 1.5초/2K토큰 → **LLM 콜 없이 도는 유일한 groundedness 지표**. 되면 eval의 절반이 unit으로 내려온다 |
| promptfoo | **뺀다** | Node 런타임 + YAML. `uv run pytest` 단일 진입점을 깬다 |

### 규율 4개

1. **judge를 도입하면 kappa를 같이 도입한다.** 사람 라벨 50개와 Cohen's κ를 재고 **κ < 0.6이면 그 judge는
   게이트가 아니라 노이즈다**. 매월 재샘플링으로 drift를 잡는다
2. **temperature=0은 결정론이 아니다.** 재현성은 카세트·캐시로 확보하고, 게이트는 개별 예제가 아니라
   집계(pass rate)에 건다
3. **평가 대상 모델을 judge로 쓰지 않는다** (self-preference bias). position bias는 순서 랜덤화 또는 양방향 평균
4. **회의 요약에 ROUGE/BERTScore를 게이트로 쓰지 않는다** — 전용 연구가 지표/오류유형 조합의 약 1/3이
   오류를 놓치거나 **보상한다**고 보고했다
5. **retry로 플레이키를 덮지 않는다** — 진짜 불안정을 숨기고 회귀 세트가 영원히 실패하지 않게 만든다

골든 데이터셋: 프로덕션 트레이스에서 시작하고 합성은 커버리지 구멍에만. **검수 안 된 합성 항목은
golden을 golden으로 만드는 신뢰를 희석시킨다.** 규모는 다양성 > 개수. ≲200이면 git에 JSONL.

---

## 9. 회귀 테스트로 고정할 것

```python
async def test_credential이_checkpoint에_남지_않는다():      # §1
async def test_같은_analysisId_재요청은_노드를_재실행하지_않는다():  # §2
async def test_중단된_실행은_완료_노드를_재실행하지_않는다():        # §2
async def test_도구_401은_스트림을_끊지_않는다():               # §5 — message_end로 끝나야 한다
```

## 10. 미확인 (구현 시 검증)

1. `astream_events(version="v3")` — 문서는 권장, 소스는 `@beta`. **문서와 코드가 어긋난다**. 6개월 뒤 재평가
2. `configurable`의 dict 값이 저장되지 않는 것은 구현 세부다. `context=`를 쓰면 이 불확실성이 사라진다
3. Langfuse가 SSE disconnect 시 span을 닫아주는지 — 공식 처방 없음. 통합 테스트로 확인
4. HHEM의 실제 성능 — 2025 연구가 NLI의 캘리브레이션이 LLM judge보다 낫다고 보고했으나 단일 연구 + 벤더 주장 혼재.
   **우리 데이터로 검증**
5. 재배포 시 진행 중 SSE는 drain으로 끊긴다. 부분 응답은 `message_end`가 없어 server가 tee하지 않는다 —
   계약상 정합하나 **재시도 UX를 web과 합의해야 한다**
