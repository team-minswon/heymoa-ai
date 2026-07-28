# 아키텍처 재구조화

관심 영역으로 폴더를 모으고, 확장을 파일 추가로 끝낸다.

> **이 문서는 구조 층만 다룬다.** 그 아래에 구현 방식 문제가 따로 있고 그쪽이 먼저다.
> `Any` 28개와 억제 44개, 실패를 나르는 마커 문자열, `build_*` 클로저 팩토리 16개,
> `Depends` 0개에 `app.state` 32개. 전부 [`analysis.md`](analysis.md) §0에 있다.
> 폴더를 옮겨도 그것들은 그대로 따라온다. 그래서 **폴더 재배치가 마지막이다.**

## 무엇이 잘못됐나

레이어 4개와 의존 방향은 맞다. 틀린 것은 둘이다.

### 1. 레이어를 최상위에 둬서 관심사가 흩어진다

기능 하나가 폴더 여섯에 나뉘어 있다. 채팅을 고치려면 여섯을 오간다.

| 관심 영역 | 지금 흩어진 곳 |
|---|---|
| 분석 | `domain/entities` · `domain/ports` · `application/dto` · `application/use_cases` · `infrastructure/analysis` · `infrastructure/store` · `presentation/api` |
| 채팅 | `domain/entities` · `domain/ports` · `application/use_cases` · `infrastructure/chat` · `infrastructure/heymoa_server` · `presentation/api` · `presentation/mappers` |

레이어는 **읽는 사람이 매일 묻는 질문이 아니다.** "이건 어느 레이어지"는 코드를 쓸 때
한 번 묻고, "채팅이 어디 있지"는 매번 묻는다. 자주 묻는 쪽이 위에 와야 한다.

### 2. 새 것을 더할 때 기존 파일을 연다

| 더하는 것 | 지금 고치는 곳 | OCP |
|---|---|---|
| 외부 연동 (Notion 등) | `external.py` 269줄에 함수 추가 + `registry.py`의 import와 `TOOLS` | **위반** |
| 도구 하나 | `registry.py`의 `TOOLS` + 빌더 파일 | 부분 |
| SSE 이벤트 하나 | `domain/entities/chat.py` + `schemas/chat_events.py` + `mappers/chat_events.py` | **위반** |
| 분석 섹션 | `sections.py`에 한 줄 | 지킴 |
| chat profile | `profiles.py`에 한 줄 | 지킴 |
| 저장소 구현 | `di.py` 한 곳 | 지킴 |

**지켜지는 셋이 이미 답을 보여준다.** 데이터 한 줄을 더하면 끝나고 실행 코드는 안 바뀐다.
나머지를 그 모양으로 맞춘다.

## 목표 구조

```
src/heymoa_ai/
├── analysis/                    회의가 끝나면 요약을 만들어 보낸다
│   ├── domain/                  Transcript · AnalysisResult · 행 판정 · port · 에러
│   ├── application/             RunAnalysis · AnalysisJob · 신뢰 origin 판단
│   ├── adapters/
│   │   ├── graph.py             LangGraphAnalyzer
│   │   ├── sections/            섹션 하나 = 파일 하나
│   │   ├── embedding.py  chunking.py
│   │   ├── store.py  notifier.py  queue.py
│   └── api/                     라우트 · 요청 스키마
├── chat/                        회의 중·후에 대화한다
│   ├── domain/                  ChatTurn · 이벤트 · 승인 대상 · profile 선택 · port
│   ├── application/             SendChatMessage
│   ├── adapters/
│   │   ├── graph.py  runtime.py  approval.py  context.py
│   │   ├── profiles/            profile 하나 = 파일 하나
│   │   └── tools/
│   │       ├── base.py          ToolSpec · HTTP · ToolResult
│   │       └── providers/       연동 하나 = 파일 하나
│   │           ├── linear.py  github.py  notes.py  transcripts.py
│   └── api/                     SSE 라우트 · 이벤트 스키마 · 매퍼
└── platform/                    둘 다 쓰는 것
    ├── config.py  secrets.py  db.py  ids.py
    ├── llm/                     모델 · 프롬프트 해석
    ├── observability/           metrics · tracing
    └── app.py  di.py  health.py  errors.py
```

`platform/`이 다시 잡동사니가 되지 않게 책임을 둘로 못박는다.

1. **두 슬라이스가 다 쓰는 기반**(설정 · DB · LLM · 관측 · id). 한쪽만 쓰면 그 슬라이스로 내린다
2. **조립 지점**(`app.py` · `di.py` · `health.py`). 슬라이스를 엮는 것이라 어느 슬라이스에도 안 속한다

둘 중 어디에도 안 들어가면 `platform/`에 둘 수 없다.

## 확장점

목표는 하나다. **더할 때 파일을 만들고, 기존 파일은 안 연다.**

| 더하는 것 | 뒤에는 |
|---|---|
| 외부 연동 | `chat/adapters/tools/providers/notion.py` 하나 |
| 분석 섹션 | `analysis/adapters/sections/decisions.py` 하나 |
| chat profile | `chat/adapters/profiles/onboarding.py` 하나 |
| SSE 이벤트 | `chat/domain/events.py`에 dataclass 하나. 스키마와 매퍼는 파생 |

### 도구 provider

각 provider 모듈이 `SPECS: tuple[ToolSpec, ...]`를 내놓는다. 레지스트리는 `providers`
패키지를 `pkgutil.iter_modules`로 훑어 모은다. import 목록도 `TOOLS` 튜플도 사라진다.

```mermaid
flowchart LR
    subgraph 지금
        A["external.py 269줄<br/>Linear + GitHub 섞임"] --> B["registry.py<br/>import 5줄 + TOOLS 8개"]
    end
    subgraph 뒤
        C["providers/linear.py<br/>SPECS"] --> D["registry<br/>iter_modules로 수집"]
        E["providers/github.py<br/>SPECS"] --> D
        F["providers/notion.py<br/>새 파일만 추가"] --> D
    end
```

수집이 암묵적이면 오타 하나로 도구가 조용히 사라진다. 그래서 **`providers/`의 모든 모듈이
`SPECS`를 내놓는지 검사하는 테스트를 같이 둔다.** 이 테스트가 없으면 이 설계를 쓰지 않는다.

`_post` · `_token`은 `base.py`로 내린다. `_linear_data`는 Linear GraphQL 응답 규칙이라
`linear.py`에 남는다. **마커 문자열(`tool_error` · `strip_error_mark`)은 옮기지 않는다** —
APP-267이 `ToolResult`로 없애고, 이 작업은 그 뒤다.

### SSE 이벤트

지금은 이벤트 하나를 더하면 domain dataclass, wire 스키마, `to_wire` match 절 셋을 고친다.
매퍼의 `match`가 세 곳을 잇는 유일한 끈이라 하나를 빠뜨리면 런타임까지 안 드러난다.

이벤트 정의에 wire 이름을 붙여 두고 매퍼가 그것으로 변환하면 손댈 곳이 하나가 된다.
다만 계약이 필드 이름을 camelCase로 정해 두었고 일부는 이름이 다르다
(`TurnStarted` → `message_start`). 자동 변환이 계약을 왜곡하면 안 되므로,
**이 항목은 계약 대조 테스트를 먼저 세운 뒤에 손댄다.**

## 경계 강제

지금 계약은 최상위 레이어 이름에 걸려 있어 그대로는 못 쓴다. 셋으로 바꾼다.

| 계약 | 무엇을 막나 |
|---|---|
| `independence`: `analysis` · `chat` | 슬라이스끼리 서로 import하는 것 |
| `layers` (슬라이스마다): `api` → `adapters` → `application` → `domain` | 슬라이스 안의 방향 |
| `forbidden`: 모든 `domain`·`application` → fastapi · langgraph · langchain · sqlalchemy · httpx · psycopg | 안쪽의 프레임워크 오염 |

지금보다 강해진다. `analysis`가 `chat`을 부르는 것이 지금은 안 막힌다.

**채팅이 분석 결과를 읽는 경로가 있다.** `WholeNote`가 heymoa-server에서 노트 컨텍스트를
받아오는데 그 안에 요약이 들어 있다. 이건 우리 `analysis` 슬라이스가 아니라 server 응답이라
`independence`에 안 걸린다. 확인 결과 두 슬라이스가 공유하는 우리 타입은 없다.

## 이행 순서

구현 방식이 먼저고 폴더 이동이 마지막이다. APP-258 아래 살아 있는 이슈 열셋이다
(APP-262는 폐기했다).

```mermaid
flowchart LR
    A["266 Depends 배선"] --> F["271 타입"]
    A --> G["272 Settings"]
    B["267 ToolResult"] --> C["268 provider 분리"]
    C --> D["269 ToolSpec 권한"]
    D --> E["270 그래프 라우팅"]
    E --> F
    A --> H["273 방어·테스트 감량"]
    B --> H
    D --> H
    I["259 주석"] --> Z["263 폴더 재배치"]
    J["261 정책 domain 이관"] --> Z
    K["274 SSE 이벤트 단일화"] --> Z
    F --> Z
    G --> Z
    H --> Z
    Z --> Y["264 문서"]
```

| 순서 | 이슈 | 무엇을 없애나 |
|---|---|---|
| 시작 가능 | APP-266 | 테스트 override 7개, `app.state` 32곳 |
| 시작 가능 | APP-267 | 마커 문자열, `isinstance(str)` 11곳 |
| 시작 가능 | APP-259 | 설명이 코드보다 많은 파일 8개 |
| 시작 가능 | APP-261 | 정책이 바깥 레이어에 사는 것 |
| 시작 가능 | APP-274 | 이벤트 하나 추가에 파일 셋 수정 |
| ← 267 | APP-268 | `build_*` 팩토리, GitHub 반쪽 구현 |
| ← 268 | APP-269 | `profile.tools` 불리언, 무제한 도구 결과 |
| ← 269 | APP-270 | 라우팅 없음, 지켜질 수 없는 `insights` 지시 |
| ← 266·270 | APP-271 | `Any` 28, 억제 44 |
| ← 266 | APP-272 | `Settings` 통째 주입 14곳 |
| ← 266·267·269 | APP-273 | 남은 방어, 테스트 1.8배 |
| ← 259·261·271·272·273·274 | APP-263 | 기능 하나가 폴더 여섯에 흩어진 것 |
| ← 263 | APP-264 | 문서와 코드의 간격 |

각 이슈가 PR 하나다. 이슈마다 네 검사가 통과해야 다음으로 간다.

APP-262(긴 함수 쪼개기)는 폐기했다. 긴 함수는 증상이라 원인 이슈로 흡수했다.
근거는 [`decisions.md`](decisions.md)에 있다.

## 안 하는 것

- **레이어 개수를 줄이지 않는다.** `application`이 얇지만 없애면 use case가 어댑터로 섞인다
- **프롬프트 본문을 옮기지 않는다.** Langfuse로 갈 예정이라 두 번 옮기게 된다
- **구조를 옮기는 이슈는 동작을 안 바꾼다.** APP-263·266·267·268·271·272가 그렇다.
  거기서 테스트를 고쳐야 하면 구조 변경이 아니라 동작 변경이므로 멈추고 되돌린다.
  **APP-269·270·273은 의도적으로 동작을 바꾼다** — 도구 권한, `insights` 의존, 방어 감량이
  그것이다. 셋은 계약(SSE 이벤트 이름과 callback payload)만 그대로 지킨다
- **`InProcessQueue`·`InProcessApprovalRegistry`의 단일 인스턴스 전제를 건드리지 않는다.**
  별개 문제다

## 되돌리는 조건

3단계까지 갔는데 슬라이스 경계가 계속 새면(`platform`에 한쪽만 쓰는 것이 세 개 넘게 쌓이면)
관심 영역을 잘못 그은 것이다. 그때는 4단계로 가지 말고 축을 다시 정한다.
