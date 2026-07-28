# 전체 코드 분석

`src` 69개 파일을 전부 읽고 정리한 것이다. 판정은 넷이다.

| 판정 | 뜻 |
|---|---|
| **결함** | 설계가 잘못됐다. 확장하면 무너진다 |
| **이관** | 코드는 맞는데 자리가 틀렸다 |
| **분해** | 한 파일·함수가 여러 이유로 바뀐다 |
| **삭제** | 없어도 된다 |

## 0. 구현 방식 — 이게 먼저다

아래 §1~§7은 모듈 경계 이야기다. 그보다 앞에 **코드를 쓰는 방식** 문제가 있다.
폴더를 어떻게 나누든 이 방식이 그대로면 같은 코드가 새 폴더에 다시 생긴다.

### 0.1 타입 시스템이 장식이다

`mypy strict`인데 이렇다.

| | 수 |
|---|---|
| `Any` | 28 (`chat/graph.py`에만 11) |
| `type: ignore` · `noqa` | 44 |
| `dict[str, Any]` | 18 |

`_build() -> Any`, `self._graph: Any`, `model: Any`, `checkpointer: Any`, `approvals: Any`.
**가장 복잡한 곳이 통째로 타입 밖이다.** strict를 켜 두고 정작 필요한 자리에서 끈다.
검사기가 잡아 줄 것을 사람이 주석으로 설명하고 있다.

### 0.2 실패를 문자열로 나른다

`_post`가 `str | dict[str, Any]`를 돌려준다. 성공이면 dict, 실패면 str이다.
그래서 도구마다 이 모양이 반복된다.

```python
if isinstance(body, str):
    return body
data = _linear_data(body)
if isinstance(data, str):
    return data
```

`isinstance(..., str)` 분기가 11곳. 게다가 실패 여부를 `\x00tool-error\x00` 접두
문자열로 표시하고 `strip_error_mark`로 벗긴다.
**타입으로 표현할 수 있는 것을 문자열 프로토콜로 만들었다.**
새 도구를 쓰는 사람이 이 규약을 문서로 배워야 하고, 안 배우면 조용히 틀린다.
실제로 "이슈를 만들지 못했습니다"가 success로 나간 적이 있다.

### 0.3 클로저 팩토리가 객체를 대신한다

`build_*` 함수가 16개다. 도구 여덟이 전부 `build_x(deps) -> BaseTool` 꼴이고
안에 `@tool` 함수를 숨긴다.

- provider 공통 규약을 강제할 자리가 없다. 클래스면 추상 메서드가 강제한다
- 같은 코드가 복붙된다. Linear 도구 넷이 `_post` → `isinstance` → `_linear_data` →
  `isinstance` → 파싱을 각자 반복한다
- 반환 타입이 `BaseTool` 하나로 뭉개져 시그니처가 아무것도 안 알려준다

**GitHub이 Linear의 1/4만 구현된 채 들어온 것이 이것 때문이다. 빠뜨려도 아무도 안 막는다.**

### 0.4 FastAPI의 DI를 안 쓴다

| | 수 |
|---|---|
| `app.state.*` 접근 | 32 |
| `Depends` | **0** |

라우트가 `request: Request`를 받아 `request.app.state.queue`처럼 꺼낸다. 전역 가변 봉투다.

- 라우트 시그니처가 무엇에 의존하는지 안 알려준다
- 타입이 없다. `app.state.send_chat_message`가 무슨 타입인지 코드가 모른다
- 테스트가 갈아끼우려면 `app.state`에 구멍을 심어야 한다

**§3의 override 7개가 전부 여기서 나왔다.** `Depends`를 쓰면 FastAPI의
`dependency_overrides`가 그 일을 대신하고 프로덕션 코드에서 훅이 사라진다.

### 0.5 설정 객체를 통째로 넘긴다

`settings: Settings`가 14곳. `LangGraphChatAgent.__init__`은 인자가 일곱이고
그중 하나가 `Settings`다.

`resolve_prompt(name, fallback, settings)`가 실제로 읽는 값은 `langfuse_public_key`
하나다. 그런데 DB URL과 LLM 모델과 큐 워커 수를 아는 객체를 받는다.
테스트는 그 하나 때문에 `Settings` 전체를 만들어야 한다.
Law of Demeter 위반이고, `test_config.py`가 193줄인 이유의 일부다.

### 0.6 규약을 코드가 아니라 글로 강제한다

주석 33%의 정체가 이것이다. **코드로 막을 수 있는 것을 산문으로 부탁하고 있다.**

| 주석이 말하는 규약 | 코드로 강제하는 방법 |
|---|---|
| "바인딩과 실행이 같은 집합을 봐야 합니다" | 한 함수가 두 곳에 같은 값을 주게 한다 |
| "이 순서로 도구를 부르세요" (docstring) | 그래프 엣지 |
| "`register`를 `wait`보다 먼저 부릅니다" | `register`가 대기 핸들을 반환하게 한다 |
| "실패는 이 마커를 답니다" | Result 타입 |
| "연동 안 된 도구는 안 보입니다" | 권한을 `ToolSpec` 필드로 |

설명이 길어진다는 것은 대개 구조가 그것을 막지 못한다는 뜻이다.

### 0.7 한 줄로

지금 코드는 **레이어 폴더에 나눠 담은 절차형 스크립트**다.
Protocol은 선언돼 있지만 구현이 클로저 팩토리라 다형성이 살지 않고,
타입은 `Any` 28개와 억제 44개로 뚫려 있고, 경계는 dict와 문자열로 넘나든다.
그 위에 지켜야 할 규약을 산문 주석으로 덮었다.

폴더를 `analysis` · `chat` · `platform`으로 나눠도 이 방식이 그대로면
같은 코드가 세 폴더에 생긴다.

### 0.8 무엇으로 바꾸나

| 지금 | 대신 |
|---|---|
| `build_x(deps) -> BaseTool` 16개 | provider 클래스와 추상 메서드. 안 구현하면 import에서 터진다 |
| `str \| dict` 반환, 마커 문자열 | `ToolResult` 타입. 성패가 타입에 있다 |
| `app.state` 32곳, `Depends` 0 | `Depends` 배선. override 7개 삭제 |
| `Settings` 통째 주입 14곳 | 그 모듈이 쓰는 값만 담은 좁은 설정 |
| `Any` 28, 억제 44 | 그래프 반환 타입 명시, tool_call dict를 dataclass로 |
| 규약 주석 | 타입과 구조로 강제하고 주석은 지운다 |

## 1. 도구 계층 — 가장 큰 결함

`ToolSpec`은 필드가 넷(`name` · `kind` · `credential` · `build`)이다. 확장에 필요한 것이 없다.

### 1.1 권한이 불리언 하나

```python
# graph.py _allowed
if not profile.tools or self._deps is None:
    return []
return tools_for(self._deps, turn.credentials)
```

`profile.tools`가 `bool`이라 **전부 붙이거나 전부 뗀다.** "workspace는 노트 도구만,
meeting은 Linear까지"를 표현할 수단이 없다. `tools_for`가 거르는 기준도 자격 유무뿐이라,
Linear를 연동한 순간 모든 profile이 Linear 도구 전부를 본다.

provider가 넷이 되면 도구 30~40개가 매 턴 프롬프트에 실린다. profile로도 못 줄이고
스코프로도 못 줄인다.

### 1.2 provider 규약이 없다

| | Linear | GitHub |
|---|---|---|
| 도구 수 | 4 | **1** |
| 탐색 → 생성 사슬 | `list_teams` → `list_projects` → `create_issue` | **없음** |
| 실패 파싱 | `_linear_data`가 GraphQL `errors`를 풀어 사용자에게 사유 전달 | **없음.** `raise_for_status` → `except` → `"외부 도구 호출에 실패했습니다: HTTPStatusError"` |
| 결과 크기 제한 | 없음 (팀·프로젝트 50개, 검색 10개 고정) | 없음 |

GitHub은 저장소를 찾는 도구가 없어서 모델이 `owner/name`을 지어내야 한다.
실패해도 이유가 안 나온다. **provider를 더할 때 무엇을 구현해야 하는지 정한 것이 없어서
두 번째 provider가 첫 번째의 절반만 구현된 채로 들어왔다.**

### 1.3 확장이 파일 편집

Notion을 붙이려면 269줄짜리 `external.py`에 함수를 더하고, `registry.py`의 import 다섯 줄과
`TOOLS` 튜플을 고친다. 파일을 만드는 게 아니라 파일 둘을 연다.

### 1.4 결과 크기를 아무도 안 막는다

`notes_read`만 `MAX_TRANSCRIPT_CHARS = 8000`을 건다. `transcripts_search`,
`linear_list_teams`, `linear_search_issues`는 제한이 없다. 도구 결과는 `ToolMessage`로
checkpoint에 남고 **그 chat의 모든 후속 턴에 계속 실린다.** 제한이 도구마다 흩어져 있고
`ToolSpec`에 자리가 없다.

## 2. 그래프 — 한 겹뿐

### 2.1 채팅

노드 둘(`agent`, `tools`)에 조건부 엣지 하나. 서브그래프도 라우터도 없다.

profile 선택이 **그래프 밖**에서 일어난다(`_events`가 `select_profile`을 부른다).
그래서 어느 profile로 돌았는지가 그래프 trace에 단계로 안 남고, profile마다 다른 흐름을
주고 싶어도 넣을 자리가 없다.

Linear 이슈 생성은 실제로 3단계 절차(팀 → 프로젝트 → 생성)인데 그 순서를 **모델의 판단에
맡긴다.** 도구 docstring으로 "이 순서로 하라"고 적어 두는 것이 전부다. 결정적이어야 할
흐름에 결정적 구조가 없다.

### 2.2 분석

노드 넷이 START에서 병렬로 갈라진다. 섹션 추가는 `SECTIONS`에 한 줄이라 이 부분은 좋다.
다만 **섹션 간 의존을 표현할 수 없다.** 액션아이템이 개요를 참조하거나, 인사이트가
액션아이템과 겹치지 않게 하려면 순서가 필요한데 지금은 전부 독립 병렬이다.
(`insights` 프롬프트가 "실행 항목과 겹치는 내용은 넣지 않는다"고 적어 두었지만
그 모델은 액션아이템을 못 본다. **지시가 지켜질 수 없다.**)

## 3. 배선 — 테스트 훅이 프로덕션 코드에

`create_app`에 override 필드가 일곱 개다.

```
analyzer_override · embedder_override · embeddings_override
external_transport_override · transport_override
server_transport_override · chat_model_override
```

전부 테스트가 갈아끼우려고 있는 것이고 프로덕션에서는 항상 `None`이다.
`lifespan`이 그 일곱을 매번 확인하며 50줄에 걸쳐 배선한다.

DI가 제대로 되어 있으면 하나도 필요 없다. 조립을 `create_app` 안에 넣어 두고
테스트가 그 안을 들여다봐야 하니 훅이 생겼다. **테스트 편의가 프로덕션 구조를 정한 사례다.**

## 4. 레이어 오배치

| 무엇 | 지금 | 규칙 적용 | 가야 할 곳 |
|---|---|---|---|
| `unusable_reason` 전사 행 판정 | `presentation/schemas/analyses.py` | 프레임워크 없이 참 | `domain` |
| 세그먼트 정렬 | 같은 파일 `to_job` | 전사의 성질 | `domain` |
| `WRITE_TOOLS` | `tools/registry.py` | 승인 정책 | `domain` |
| `select_profile` | `chat/profiles.py` | 순수 규칙 | `domain` |
| `same_origin` | `heymoa_server/origin.py` | `urllib`만 씀 | `application` |
| 프롬프트 본문 | `sections.py` · `profiles.py` | 제품 사양 | Langfuse (이관 예정) |

## 5. 방어 코드가 기능보다 크다

`except`가 33개. 분포가 문제다.

| 파일 | 코드 | except | 비고 |
|---|---|---|---|
| `run_analysis.py` | 100 | **7** | 유스케이스 하나가 거의 예외 처리 |
| `app.py` | 149 | 4 | |
| `chat/graph.py` | 290 | 4 | |

여기에 파일마다 흩어진 방어 장치가 얹혀 있다.

| 장치 | 어디 | 무엇을 막나 |
|---|---|---|
| `_REPEATED_SLASH` 흡수 | `schemas/analyses.py` | 설정 끝 슬래시 |
| `_origin` `ValueError` 좁히기 | `origin.py` | 파싱 불가 포트 |
| `_is_timeout` cause 체인 순회 | `analysis/graph.py` | 감싸인 타임아웃 |
| `TOOL_ERROR_MARK` 마커 프로토콜 | `tools/external.py` | 실패 문구 판별 |
| `_redact_ids` 이중 정규식 | `chat/graph.py` | UUID 노출 |
| `_frames`의 anyio shield + 수동 태스크 | `api/agent_chats.py` | SSE 절단 시 정리 |
| 임베딩 실패를 state로 올려 로그 | `analysis/graph.py` | 부분 실패 격리 |
| advisory lock | `store/embeddings.py` | 동시 재분석 |

**하나씩은 다 근거가 있고 대부분 리뷰 회차에서 나왔다.** 문제는 총량이다. 기능 표면이
작은 상태에서 방어만 층층이 쌓여서, 새 기능을 넣을 때 어느 방어를 통과해야 하는지를
먼저 배워야 한다.

## 6. 테스트

```
src   4330줄
tests 7935줄   1.8배
```

| 파일 | 줄 | 판정 |
|---|---|---|
| `integration/test_tool_approval.py` | 646 | 승인 흐름 하나에 과하다 |
| `unit/test_config.py` | 193 | 대부분 pydantic 자체 동작 |
| `unit/test_conventions.py` | 178 | 레포 규약을 테스트한다. 제품과 무관 |
| `eval/conftest.py` | 314 | |
| `integration/test_chat_stream_timing.py` | 303 | 타이밍 검증. 불안정해지기 쉽다 |

`test_conventions.py`는 코드가 아니라 규약을 검사하므로 lint 쪽으로 옮기거나 지운다.

## 7. 파일별 조치

### domain (5)

| 파일 | 코드 | 조치 |
|---|---|---|
| `entities/analysis.py` | 24 | 유지. `unusable_reason`·정렬을 여기로 **이관** 받는다 |
| `entities/chat.py` | 121 | **분해.** 턴과 이벤트 8종을 나눈다 |
| `ports/analysis.py` | 20 | 유지 |
| `ports/chat.py` | 13 | 유지 |
| `errors.py` | 4 | **분해.** 분석 에러와 채팅 에러가 섞여 있다 |

### application (5)

| 파일 | 코드 | 조치 |
|---|---|---|
| `dto/analysis.py` | 39 | 유지. 폴더는 편다 |
| `errors.py` | 14 | 유지. 계약 코드 상수 |
| `ports/queue.py` | 5 | 유지. 폴더는 편다 |
| `use_cases/run_analysis.py` | 68 | **분해.** except 7개를 실패 분류기로 뺀다 |
| `use_cases/send_chat_message.py` | 14 | 유지 |

### infrastructure — 분석 (6)

| 파일 | 코드 | 조치 |
|---|---|---|
| `analysis/graph.py` | 156 | **결함.** 섹션 간 의존을 표현할 수 없다 |
| `analysis/sections.py` | 40 | 유지. 확장 모범 사례다 |
| `analysis/chunking.py` | 44 | 유지 |
| `analysis/embedding.py` | 19 | 유지 |
| `store/analysis_result.py` | 40 | 유지 |
| `store/embeddings.py` | 84 | 유지 |

### infrastructure — 채팅 (11)

| 파일 | 코드 | 조치 |
|---|---|---|
| `chat/graph.py` | 290 | **결함 + 분해.** 라우팅 없음, `_events` 70줄 |
| `chat/tools/registry.py` | 76 | **결함.** `ToolSpec`에 권한·크기 제한 필드가 없다 |
| `chat/tools/external.py` | 180 | **결함 + 분해.** provider별 파일로 쪼갠다 |
| `chat/tools/notes.py` | 41 | 유지 |
| `chat/tools/search.py` | 34 | 유지 |
| `chat/tools/types.py` | 20 | 유지 |
| `chat/profiles.py` | 62 | **이관.** `select_profile`을 domain으로 |
| `chat/context.py` | 41 | **결함.** Protocol이 구체 클래스를 인자로 받는다 |
| `chat/approval.py` | 32 | 유지 |
| `chat/runtime.py` | 7 | 유지 |
| `heymoa_server/context_client.py` | 41 | 유지 |

### infrastructure — 공용 (10)

| 파일 | 코드 | 조치 |
|---|---|---|
| `config.py` | 53 | **분해.** LLM·DB·Langfuse·server·큐 설정이 한 클래스에 |
| `db.py` | 30 | 유지. `session_scope`는 **삭제** (쓰는 곳이 없다) |
| `llm.py` | 35 | 유지 |
| `prompts.py` | 21 | 유지 |
| `metrics.py` | 68 | 유지 |
| `tracing.py` | 21 | 유지 |
| `tsid.py` | 14 | 유지 |
| `aws_secrets.py` | 31 | 유지 |
| `queue.py` | 44 | 유지 |
| `heymoa_server/notifier.py` | 26 | 유지 |
| `heymoa_server/schemas.py` | 40 | 유지 |
| `heymoa_server/origin.py` | 14 | **이관.** application으로 |

### presentation (12)

| 파일 | 코드 | 조치 |
|---|---|---|
| `app.py` | 149 | **결함.** override 7개, `lifespan` 50줄 |
| `di.py` | 82 | **결함.** `model`·`checkpointer`·`approvals`가 `Any` |
| `api/analyses.py` | 40 | 유지 |
| `api/agent_chats.py` | 100 | **분해.** `_frames` 25줄에 shield·태스크 관리 |
| `api/health.py` | 8 | 유지 |
| `api/__init__.py` | 12 | 유지 |
| `errors.py` | 32 | 유지 |
| `schemas/analyses.py` | 110 | **이관.** 판정과 정렬을 domain으로 |
| `schemas/agent_chats.py` | 60 | 유지 |
| `schemas/chat_events.py` | 58 | 유지 |
| `schemas/errors.py` | 6 | 유지 |
| `schemas/base.py` | 4 | 유지 |
| `mappers/chat_events.py` | 40 | **결함.** 이벤트 추가 시 세 파일을 고쳐야 한다 |

## 8. 요약

결함 9개, 이관 6개, 분해 7개, 삭제 1개.

**폴더를 옮기는 것으로는 결함 9개가 하나도 안 없어진다.** 도구 권한 모델, provider 규약,
그래프 라우팅, 배선의 테스트 훅이 전부 그대로다. 구조 이동보다 이쪽이 먼저다.

순서를 다시 잡으면 이렇다.

```mermaid
flowchart LR
    A["1 · ToolSpec 확장<br/>권한 · 크기 · provider 규약"] --> B["2 · provider 분리<br/>파일 = 연동"]
    B --> C["3 · 그래프 라우팅<br/>도구 그룹 · 서브그래프"]
    D["4 · 배선 정리<br/>override 7개 제거"]
    A --> E["5 · 방어·테스트 감량"]
    C --> F["6 · 폴더 재배치"]
    D --> F
    E --> F
    F --> G["7 · 문서"]
```

폴더 재배치를 마지막에 두는 이유는 앞의 다섯이 파일을 만들고 지우기 때문이다.
먼저 옮기면 옮긴 것을 다시 옮긴다.

## 9. 커버리지

판정 하나가 이슈 하나에 붙어 있는지 확인한 표다. **빈칸이 없어야 한다.**

| 대상 | 판정 | 이슈 |
|---|---|---|
| `chat/tools/registry.py` `ToolSpec` 필드 부족 | 결함 | APP-269 |
| `chat/profiles.py` `tools` 불리언 | 결함 | APP-269 |
| 도구 결과 크기 제한 흩어짐 | 결함 | APP-269 |
| provider 규약 없음, GitHub 반쪽 | 결함 | APP-268 |
| `chat/tools/external.py` 단일 파일 | 결함 | APP-268 |
| 실패를 문자열로 나르기 | 결함 | APP-267 |
| `chat/graph.py` 라우팅 없음 | 결함 | APP-270 |
| `analysis/graph.py` 섹션 의존 불가 | 결함 | APP-270 |
| `presentation/app.py` override 7개 | 결함 | APP-266 |
| `presentation/di.py` `Any` | 결함 | APP-271 |
| `chat/context.py` Protocol이 구체 클래스 의존 | 결함 | APP-271 |
| `mappers/chat_events.py` 이벤트 3파일 | 결함 | APP-274 |
| `unusable_reason` · 정렬 | 이관 | APP-261 |
| `WRITE_TOOLS` | 이관 | APP-261 |
| `select_profile` | 이관 | APP-261 |
| `same_origin` | 이관 | APP-261 |
| 프롬프트 본문 | 이관 | **제외.** Langfuse 이관 예정 ([`decisions.md`](decisions.md)) |
| `domain/entities/chat.py` 턴·이벤트 | 분해 | APP-263 |
| `domain/errors.py` 슬라이스별 | 분해 | APP-263 |
| `run_analysis.py` except 7개 | 분해 | APP-273 |
| `chat/graph.py:_events` 70줄 | 분해 | APP-270 |
| `app.py:lifespan` 50줄 | 분해 | APP-266 |
| `api/agent_chats.py:_frames` | 분해 | APP-266 |
| `infrastructure/config.py` | 분해 | APP-272 |
| `db.py:session_scope` | 삭제 | APP-273 |
| `Any` 28 · 억제 44 | 관용구 | APP-271 |
| `settings: Settings` 14곳 | 관용구 | APP-272 |
| 설명 33% | 관용구 | APP-259 |
| tests 1.8배 | 관용구 | APP-273 |
| 폴더 배치 | 구조 | APP-263 |
| 문서 드리프트 | 구조 | APP-264 |

**유지 판정이 33개다.** `src` 69개 중 절반이 손댈 이유가 없다. 청킹·저장소·큐·승인
레지스트리·TSID·시크릿·내부 도구·callback 스키마가 그렇다. 이것들은 장애를 겪고
굳은 코드라 건드리면 손해다.
