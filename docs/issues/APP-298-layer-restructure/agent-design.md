# agent 구조

`spec.md`가 레이어를 정하고 이 문서가 agent 안을 정한다. agent가 이 서비스의 본체이고
앞으로 복잡해지는 곳도 여기다.

## 왜 지금 정하나

세 가지가 한 문제다.

- 도구가 30~40개고 agent 하나가 전부 본다. 역할이 없다
- 지표가 TTFT(첫 텍스트 토큰)인데 그 도구 스키마가 매 턴 프리필에 실린다
- 서브그래프로 쪼갤 예정인데 지금 그래프 한 클래스가 여섯 가지를 한다

도구를 좁히면 역할도 좁아지고 프리필도 준다. 하나를 고치면 셋이 풀린다.

## 계층 넷

```mermaid
flowchart TD
    A["대화 한 턴"] --> B{"어떤 역할로 답하나<br/>scope · kind"}
    B --> C["profile<br/>`profiles.yml`"]
    C --> D["최상위 agent<br/>허용된 lane만 본다"]
    D --> E1["하위 agent<br/>이슈"]
    D --> E2["하위 agent<br/>노트 검색"]
    D --> E3["하위 agent<br/>PR"]
    E1 --> F1["도구 3~6개"]
    E2 --> F2["도구 1~2개"]
    E3 --> F3["도구 3~6개"]
```

| 층 | 무엇이 정하나 | 무엇을 보나 |
|---|---|---|
| profile | `scope` + `chat_kind`. `when:`으로 데이터가 판정한다 | 어떤 역할로 답하나 |
| 최상위 agent | profile의 `orchestrator:` | 허용된 lane 목록만 |
| 하위 agent (lane) | profile의 `lanes:` | 자기 도구 3~6개만 |
| 도구 | lane의 `tools:` | 자기 인자만 |

lane을 provider가 아니라 **일의 단위**로 자른다. Linear 하나가 이슈와 프로젝트로 갈리는 것이
그 예다. 한 provider의 도구를 통째로 묶으면 lane 안에서 다시 넓어진다.

## 한 턴

```mermaid
sequenceDiagram
    participant 사용자
    participant 최상위 as 최상위 agent
    participant 프리앰블
    participant 하위 as 하위 agent

    사용자->>최상위: 질문
    par 동시에 출발한다
        최상위->>프리앰블: 도구를 안 본다
        프리앰블-->>사용자: 첫 텍스트 토큰
    and
        최상위->>최상위: 어느 lane인지 정한다
    end
    최상위->>하위: 넘긴다
    loop 탈출까지
        하위->>하위: 도구 호출
        하위-->>사용자: 도구 사건
    end
    하위-->>최상위: 결과 요약
    최상위-->>사용자: 최종 답
```

프리앰블 노드는 도구 스키마를 하나도 안 본다. 프리필이 질문과 짧은 지시뿐이라 여기서
첫 토큰이 난다. 최상위가 핸드오프 스키마를 읽는 동안 이미 흐르고 있다.
**호출은 하나 늘지만 병렬이라 벽시계로는 거의 안 는다.**

START에서만 갈라지므로 lane이 도구를 네 번 불러도 프리앰블은 한 번이다.

## TTFT를 무엇으로 버나

| 무엇 | 어떻게 | 크기 |
|---|---|---|
| 프리필 축소 | 최상위가 도구 대신 lane 핸드오프만 본다 | 30~40개 → 2~5개 |
| profile별 축소 | `note`는 lane이 둘뿐이다 | profile마다 다르다 |
| 프리앰블 병렬 | 도구를 안 보는 노드가 첫 토큰을 낸다 | 호출 +1, 벽시계 ~0 |
| 프롬프트 캐시 | 노드별로 도구를 **고정**한다 | 도구를 동적으로 고르면 캐시가 통째로 깨진다 |

캐시는 앞에서부터 일치하는 구간만 먹는다. 그래서 순서가 곧 TTFT다.

```
[system + 도구 스키마]   고정. 흔들리면 뒤가 전부 미스
[전사]                   회의 중에는 뒤에만 붙는다. 앞부분은 산다
[대화 이력]
[이번 질문]
```

LLM 라우터를 첫 응답 경로에 두지 않는다. 왕복 하나가 통째로 첫 토큰 앞에 붙는다.
최상위가 라우터이면서 최종 답을 쓰는 쪽인 것이 이 구조의 조건이다.

## 코드와 데이터의 경계

| | 어디 | 왜 |
|---|---|---|
| 노드가 어떻게 이어지나 (라우팅·병렬·합치기·되돌아가기) | 코드 | 조건과 합치기는 표현식이다. yml로 쓰면 언어를 다시 만든다 |
| 노드가 무엇을 쓰나 (모델·강도·프롬프트·도구) | 데이터 | 늘어나는 축이 여기다. 노드 하나 조정에 코드를 안 연다 |

**흐름은 선형이 아니다.** 1 → 2 → 실패 → 1로 되돌아가고, 1 → 2 → 건너뛰고 3 → 다시 1로
가는 모양으로 늘어난다. 위상을 데이터로 내리지 않는 첫째 이유가 이것이다. 순환과
조건부 되돌아가기는 표에 담기지 않는다.

그래서 lane의 탈출 판정은 "끝낼지"가 아니라 **"끝낼지, 되돌아갈지, 다른 데로 넘길지"**를
낸다. `lanes/loop.py`가 그 자리이고, 되돌아간 횟수는 상태가 들고 `max_steps`가 막는다.
막지 않으면 실패가 무한히 재시도된다.

## profiles.yml

```yaml
lanes:
  linear_issue:
    model: gpt-5
    effort: medium
    prompt: lanes/linear_issue
    tools: [linear.search_issues, linear.create_issue, linear.update_issue]
    max_steps: 4
  notes_search:
    model: gpt-5-mini
    effort: low
    prompt: lanes/notes_search
    tools: [notes.search]
    max_steps: 2

profiles:
  meeting:
    when: { scope: note, kind: shared }
    context: whole_note
    preamble:     { model: gpt-5-mini, effort: low, prompt: chat/preamble }
    orchestrator: { model: gpt-5, effort: medium, prompt: chat/meeting }
    lanes: [linear_issue, linear_project, github_pr, notes_search]
    overrides:
      notes_search: { excludes_current_note: true }

  note:
    when: { scope: note }
    context: whole_note
    preamble:     { model: gpt-5-mini, effort: low, prompt: chat/preamble }
    orchestrator: { model: gpt-5-mini, effort: low, prompt: chat/note }
    lanes: [linear_issue, github_pr]

  workspace:
    when: {}
    context: note_index
    preamble:     { model: gpt-5-mini, effort: low, prompt: chat/preamble }
    orchestrator: { model: gpt-5, effort: medium, prompt: chat/workspace }
    lanes: [notes_search, transcript_search, linear_issue]
```

lane 정의는 한 번 하고 profile이 목록으로 고른다. 같은 lane이 여러 profile에 재사용된다.

`note`가 검색 lane을 안 갖는 이유가 데이터에 보인다. 노트를 이미 통째로 들고 있어서다.
지금은 그 판단이 `profiles.py` 주석에만 있다.

### `when:`의 규칙

비운 축은 안 따진다. 조건을 더 많이 적은 쪽이 이긴다. `when: {}`가 기본값이다.

## 기동 때 전수로 검증한다

판정이 데이터가 되면 오타와 구멍이 런타임까지 간다. `scope` × `kind`가 네 조합뿐이라
전부 돌려본다. 축이 늘어도 방식은 같고 조합 수만 커진다.

| 검증 | 실패하면 |
|---|---|
| 네 조합이 전부 어딘가에 걸린다 | 기동 실패. 조건 없는 profile을 두라고 알린다 |
| 같은 조합에 둘이 동점으로 걸리지 않는다 | 기동 실패. 겹치는 둘을 알린다 |
| `lanes:`가 가리키는 lane이 정의돼 있다 | 기동 실패 |
| `tools:`가 가리키는 도구가 카탈로그에 있다 | 기동 실패 |

`sections.yml`이 이미 같은 방식이고, 그 로드를 CI가 한 번 돌린다.

## 폴더

```
infrastructure/agent/
├── runner.py            profile → 컴파일된 그래프. profile마다 하나씩 캐시한다
├── builder.py           ProfileSpec → 그래프. 계층을 아는 유일한 파일
├── orchestrator/
│   ├── graph.py         START fan-out. 프리앰블 ∥ 최상위
│   ├── preamble.py      도구를 안 보는 노드. TTFT를 책임진다
│   ├── handoff.py       허용된 lane만 도구 모양으로 노출
│   └── state.py
├── lanes/
│   ├── registry.py      이름 → lane 빌더
│   ├── loop.py          공통 골격: 바인딩 → 호출 → 승인 → 실행 → 탈출 판정
│   ├── linear_issue.py  탈출 조건과 프롬프트만 다르다
│   ├── linear_project.py
│   ├── github_pr.py
│   ├── notes_search.py
│   └── transcript_search.py
├── nodes/
│   ├── call_model.py
│   ├── run_tools.py     승인 게이트가 여기. 실행 **앞**이다
│   └── approval.py      interrupt 페이로드
├── state.py             lane 결과가 위로 합쳐지는 reducer
├── runtime.py           toolCredentials가 흐르는 유일한 통로
└── events.py            스트림 → TurnEvent. 어느 텍스트를 흘릴지 여기서 가른다

infrastructure/tools/
├── linear/
│   ├── client.py        GraphQL 호출 한 자리
│   ├── issues.py
│   └── projects.py
├── github/
├── notes/
├── transcripts/
├── spec.py
└── result.py            결과 크기 상한. checkpoint에 남는다

infrastructure/llm/
├── registry.py          (model, effort) → 모델. 같은 조합은 재사용한다
├── models.py            provider별 차이가 여기 갇힌다
├── prompts.py
└── caching.py           위의 캐시 순서를 강제한다

application/policies/chat.py   ProfileSpec · LaneSpec · NodeSpec · ChatPolicy
domain/rules/profile.py        ProfileMatch. 조건 하나의 판정과 구체성
```

`lanes/loop.py`가 핵심이다. lane 다섯이 전부 같은 골격이라 여기 모으면 lane 하나 추가가
파일 하나와 yml 블록 하나가 된다.

`builder.py`가 계층을 조립하는 유일한 자리다. `ProfileSpec` 하나를 받아 최상위를 세우고,
허용된 lane만 서브그래프로 붙이고, override를 얹는다. 그래프가 profile 수만큼 컴파일되지만
기동 때 한 번이다.

`events.py`가 중요해진다. 프리앰블과 최상위가 동시에 텍스트를 낼 수 있어서 어느 쪽을
사용자에게 보낼지 한 곳에서 정해야 한다. 최상위는 텍스트를 안 내고 핸드오프만 하게
프롬프트로 묶는 것이 안전하다.

## 늘릴 때 고치는 곳

| 늘리는 것 | 고치는 파일 | 새로 만드는 파일 |
|---|---|---|
| 역할(profile) | `profiles.yml` 블록 하나 | 없음 |
| 역할별 모델·강도 | 같은 블록의 한 줄 | 없음 |
| 역할이 쓸 lane | 같은 블록의 `lanes:` 한 줄 | 없음 |
| 도구 하나 | lane의 `tools:` 한 줄 | `tools/<provider>/` 파일 하나 |
| lane 하나 | `registry.py` 한 줄 + yml 블록 | `lanes/` 파일 하나 |
| 그래프 위상 | `builder.py` | `orchestrator/` 또는 `lanes/` 파일 |

## 확인한 것

- `subgraphs=True`로 서브그래프 안의 토큰과 업데이트가 부모 스트림에 나온다. `ns`에 어느
  서브그래프인지 실린다
- `interrupt`가 서브그래프 안에서 동작하고 `Command(resume=)`로 재개된다
- **재개하면 interrupt가 있던 노드가 처음부터 다시 실행된다.** 그래서 승인은 도구 실행보다
  반드시 앞이어야 한다. 뒤에 두면 재개 때 도구가 두 번 돈다

## 아직 확인 안 한 것

- lane 안에서 승인이 걸렸을 때 재실행 범위. lane 전체가 다시 도는지, lane의 checkpoint가
  완료된 노드를 건너뛰는지. 틀리면 도구가 두 번 돈다
- 프리앰블을 `TurnFinished.content`에 넣을지. 계약을 봐야 정한다
- lane 이름을 SSE 사건에 실을지. 계약에 그 개념이 없으면 `events.py`에서 지운다

셋 다 `../docs`의 `origin/main`과 LangGraph 문서를 봐야 한다.

## 되돌리는 조건

- **프리앰블**: 즉답 턴에서 군더더기로 읽히거나, 호출 하나가 TTFT 이득보다 비싸면 뺀다.
  빼도 나머지 구조는 안 바뀐다
- **lane 분리**: lane 사이를 오가는 핸드오프가 잦아져서 왕복이 늘면, 그 둘은 한 lane이어야
  했던 것이다. 합치기 전에 어떤 요청이 두 lane을 오갔는지 먼저 적는다
- **`when:` 데이터 판정**: 전수 검증이 못 잡는 구멍이 실제로 뚫리면 enum으로 되돌린다
