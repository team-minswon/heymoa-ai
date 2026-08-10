# 도구 왕복 축소 — 느린 턴의 진짜 축

APP-365를 어떻게 할 것인가. 무엇을 왜 하는지는 이슈 본문과
[APP-319 findings](../APP-319-latency-breakdown/findings.md)에 있다.

아래에서 접두사 없이 적은 코드 경로는 전부 `src/heymoa/` 기준이다
(`infrastructure/agent/branches/direct_tools.py` = `src/heymoa/infrastructure/agent/branches/direct_tools.py`).

## 전제가 이동했다

이슈는 "계측이 배포돼야 실측이 된다"고 적었다. **틀렸다.** Langfuse는
`TOOL`·`GENERATION` observation을 이미 갖고 있고 각각 `latency`가 실려 있다.
설계 중에 읽기 전용 API로 확인했다 (`/api/public/observations?traceId=...`).

지금 코드를 안 고치고 뽑은 값이다. `tool_roundtrips>=3`인 채팅 trace 6건이다.

| total_s | tools | 모델 호출 합(회) | 도구 실행 합(회) | 최대 공백 | 반복 호출 |
|---|---|---|---|---|---|
| 536.1 | 7 | 121.3 (12) | 2.5 (5) | **300.0** | 2 |
| 115.7 | 4 | 87.5 (6) | 1.2 (4) | 20.8 | 0 |
| 109.4 | 3 | 87.9 (5) | 1.1 (3) | 16.0 | 0 |
| 99.8 | 3 | 98.6 (6) | 0.6 (3) | 0.0 | 0 |
| 86.7 | 4 | 72.7 (6) | 2.7 (4) | 8.0 | 0 |
| 78.7 | 3 | 70.2 (6) | 1.7 (3) | 6.1 | 0 |

읽히는 것이 넷이다.

1. **도구 실행은 총 소요의 1~3%다.** 0.6~2.7초. 도구가 느린 게 아니다
2. **모델 호출 합이 72~99%다.** 그리고 호출 수가 도구 수보다 **1~2 많다**
3. **536초 턴의 300초는 승인 대기다.** 도구 루프가 아니라 사람을 기다린 시간이고,
   지금 `total_seconds`가 그것을 그대로 삼키고 있다. APP-319 표의 최댓값이 이것이다
4. **반복 호출은 6건 중 1건, 2회뿐이다.** "같은 검색을 반복"은 주 원인이 아니다

같은 조회를 날짜로 가르면 하나가 더 보인다. 07-31 (gpt-5 · ChatLiteLLM) 턴은
`tools=4`에 115.7초인데, 08-04 (gpt-5.6-luna · ChatOpenAI) 턴은 `tools=4`에 **15.2초**,
`tools=5`에 **18.5초**다. 한 호출의 output 토큰이 2352 → 229로 떨어졌다.
**APP-367의 luna 이관이 이 대역의 상당 부분을 이미 먹었을 수 있다.**

그래서 이 이슈의 축을 다시 세운다. 줄일 것은 **왕복 횟수 그 자체가 아니라 왕복마다
붙는 모델 호출의 수**이고, 그 전에 **지금 코드 기준으로 분포를 다시 떠야 한다.**

## 모델 호출이 어디에 붙나

```mermaid
flowchart TD
    U[사용자 질문] --> O1[오케스트레이터 모델 호출 ①]
    O1 -->|직결 도구| D[검색·노트읽기 실행<br/>0.3~1.3초]
    D --> O1
    O1 -->|핸드오프| P1[provider 모델 호출]
    P1 --> T[provider 도구 실행]
    T --> P1
    P1 --> S[요약 한 줄<br/>모델 안 부름]
    S --> O2[오케스트레이터 모델 호출 ②<br/>최종 답]
    O2 --> A[답]

    subgraph 값비싼 곳
        O1
        P1
        O2
    end
```

`tools=4`짜리 실제 trace를 이 그림에 얹으면 모델 호출이 7번이다. 오케스트레이터가 2번,
provider가 5번(도구 결정 4 + 마지막 정리 1). **도구 하나에 모델 호출 하나가 아니라,
provider를 거치는 도구 하나에 모델 호출이 평균 1.4개 붙는다.**

`orchestrator/model.py`와 `providers/nodes/model.py`가 둘 다
`bind_tools(..., parallel_tool_calls=False)`다. `github_search_issues`를 연속 3번 부른
trace가 실재하고, 그 셋은 병렬이면 왕복 하나였다.

## 순서

```mermaid
flowchart LR
    A[1. 실측 스크립트<br/>분류표] --> B[2. 왕복 계측<br/>로그 한 줄]
    B --> C[3. 손실 없는 둘<br/>승인 대기 분리·반복 차단]
    C --> D{표의 1위가<br/>무엇인가}
    D -->|모델 호출 수| E[4. 직결 도구 병렬 허용]
    D -->|반복 호출| F[4'. 3단계로 충분<br/>4단계 생략]
    D -->|도구 실행| G[4''. 후속 이슈로<br/>4단계 생략]
    E --> H[5. 표와 ADR]
    F --> H
    G --> H
```

무인으로 도는 판이라 4단계의 분기를 사람이 못 고른다. **표의 어느 값이 1위면 무엇을
하는지를 아래에 못박는다.**

### 1. 실측 스크립트와 분류표

`scripts/analyze_tool_loops.py`를 새로 만든다. Langfuse **읽기 전용**이고 모델을 안 부른다
(과금 없음). `scripts/measure_chat_latency.py` 옆자리이고, 그것과 달리 운영 서버가 없어도 돈다.

trace마다 이것을 낸다.

| 열 | 어디서 |
|---|---|
| `total_s` · `tools` | score `total_seconds` · `tool_roundtrips` |
| `gen_s` / `gen_n` | `type=GENERATION` observation의 `latency` 합과 개수 |
| `tool_s` / `tool_n` | `type=TOOL` observation의 `latency` 합과 개수 |
| `gap_s` | 관측 구간 사이의 최대 공백. 승인 대기가 여기 잡힌다 |
| `repeats` | `name` + `input` 지문이 두 번 이상 나온 횟수 |
| `model` | generation의 `model` 값. luna 전후를 가른다 |
| `분류` | 아래 규칙 |

분류 규칙은 순수 함수로 두고 이 우선순위로 본다. 겹치면 위가 이긴다.

1. `gap_s >= 30` → **승인 대기**. 도구 루프가 아니다
2. `repeats > 0` → **반복 호출**
3. `tool_s / total_s >= 0.3` → **도구 실행 느림**
4. `gen_s / total_s >= 0.5` → **모델 호출 느림**. `gen_n / max(tool_n,1)`을 같이 적는다
5. 그 밖 → **미분류**

**429가 난다.** 설계 중에 전수 조회를 돌렸더니 중간부터 전부 실패했다. 요청 사이에
0.4초를 쉬고, 실패한 trace는 한 번 재시도한 뒤 표에 `조회 실패`로 남긴다.
**조용히 빼면 분모가 줄어 분류 비율이 거짓말을 한다.**

결과를 `docs/issues/APP-365-tool-roundtrips/findings.md`에 표로 붙이고, 그 위에
분류 집계(무엇이 몇 건)를 세 줄로 적는다. **이것이 성공 기준 1이다.**

| 무엇 | 어디 |
|---|---|
| `scripts/analyze_tool_loops.py` | 계층 밖. `scripts/`는 운영 도구 자리다 |
| 분류·집계 순수 함수 | 같은 파일. 250줄을 넘으면 `scripts/tool_loops/`로 올린다 |
| 테스트 | `tests/unit/llmops/test_tool_loops.py` (`test_register_datasets.py`와 같은 자리) |

판정:

```bash
uv run pytest tests/unit/llmops/test_tool_loops.py -m "not eval"
uv run python scripts/analyze_tool_loops.py --min-tools 2 --since 2026-07-01
```

두 번째가 표를 내고, `조회 실패` 행이 전체의 20%를 넘으면 실패로 본다.

### 2. 왕복 계측 한 줄

Langfuse 조회는 사후 분석이라 상시 관측이 못 된다. 로그 한 줄에 왕복이 안 보인다 —
지금은 `tools=4`라는 개수뿐이고 **무엇을 몇 번 불렀는지가 없다.**

`TurnMetrics`를 고친다.

- `count_tool(name, args)`로 인자를 받는다. 부르는 자리는 `session._counted`의 `ToolStarted`
  하나뿐이라 서명만 넓히면 된다
- 이름과 인자 지문을 순서대로 쌓고 `_emit`에 두 필드를 더한다:
  `tool_seq=transcripts.search>notes.read>notes.read` · `tool_repeats=1`
- 지문은 `providers/exits._fingerprint`와 **같은 규칙**이다. 규칙이 갈리면 루프가 막은 것과
  로그가 센 것이 달라진다. 공용 함수로 올리고 양쪽이 그것을 쓴다

`tool_seq`가 길어지면 로그 한 줄이 폭주하므로 앞에서 12개까지만 적고 나머지는 `+N`으로 접는다.

| 무엇 | 어디 |
|---|---|
| `count_tool` 확장 · 새 두 필드 | `infrastructure/observability/metrics.py` |
| 지문 함수 | `infrastructure/agent/providers/exits.py`에서 공개(`fingerprint`)로 올린다 |

판정: `uv run pytest tests/unit/infrastructure/observability/test_metrics.py -m "not eval"`

### 3. 손실 없는 둘

**(a) 승인 대기를 총 소요에서 뗀다.** 지금 `total_seconds`가 사람이 승인 버튼을 누를 때까지의
시간을 삼킨다. 536초 중 300초가 그것이다. 이 값이 섞인 채로는 "왕복을 줄여 몇 초를 얻었나"를
잴 수가 없다.

`GraphSession`이 `ApprovalRequested`를 낸 시각과 다음 `stream(resume)` 진입 시각의 차를
`TurnMetrics`에 `approval_wait` 누적으로 넣는다. 로그에 `approval_wait_ms`가 붙고
`residual_ms`에서 빠진다. score에 `busy_seconds = total - approval_wait`을 하나 더 남긴다.

**`total_seconds`는 안 건드린다.** 기존 299건과 비교가 끊긴다.

**(b) 오케스트레이터 반복 호출을 막는다.** `exits.repeats`는 provider 서브그래프에만 있고
오케스트레이터 직결 도구에는 없다. 같은 `transcripts.search(query=...)`를 몇 번이든 다시
부를 수 있고, 상한은 `orchestrator_steps: 50`뿐이다. 실측에서 2회가 잡혔다.

`branches/direct_tools.py`의 `awrap_tool_call`에서, 같은 지문이 이 턴에 이미 실행됐으면
도구를 안 돌리고 "같은 조회를 이미 했습니다. 앞의 결과를 보세요"를 `ToolMessage`로 돌린다.
**모델 호출은 그대로 한 번 더 나간다** — 도구 시간만 아끼고 왕복은 못 아낀다. 대신 손실이 0이다.

라우팅에서 막지 않는 이유가 있다. `after_model` 자리에서 `STOP`으로 보내면 답 없는
`tool_call`이 남아 다음 모델 호출이 400으로 죽는다. `history.ABORTED`가 그것을 막고 있는
바로 그 사고다.

| 무엇 | 어디 |
|---|---|
| 승인 대기 시각 | `infrastructure/agent/session.py` + `observability/metrics.py` |
| 반복 차단 | `infrastructure/agent/branches/direct_tools.py` |
| 문구 | 코드에 박지 않고 `builder.REJECTION_PROMPT` 옆의 프롬프트로 둔다 |

판정: `uv run pytest tests/unit/infrastructure -m "not eval"` · `harness/current/bin/checks`

### 4. 직결 도구 병렬 호출 (조건부)

**1단계 표의 1위 분류가 「모델 호출 느림」이고 `gen_n / tool_n`의 중앙값이 1.2 이상일 때만
한다.** 아니면 4단계를 통째로 건너뛰고 그 사실을 `findings.md`에 적는다.

`orchestrator/model.py`의 `parallel_tool_calls=False`를 `True`로 바꾼다.
**provider 쪽(`providers/nodes/model.py`)은 안 건드린다** — 승인 게이트가 호출 하나 단위라
병렬이 들어오면 `approval` 노드가 여러 `interrupt`를 어떻게 다룰지가 새 설계다.

위험이 실재한다. `orchestrator/routing.route()`는 **한 갈래가 전부를 맡을 때만** 그리로
보내고 섞이면 통째로 거절 갈래로 간다. 병렬을 켜면 `transcripts.search` + `handoff_linear`가
한 번에 나올 수 있고, 그러면 거절 왕복이 **하나 더** 붙는다. 줄이려던 것을 늘린다.

되돌리는 신호를 미리 적는다.

| 신호 | 무엇을 한다 |
|---|---|
| eval의 `tool_choice`·`tools_finished`가 새로 깨진다 | `False`로 되돌린다 |
| 거절 갈래 진입이 전체 턴의 5%를 넘는다 | 되돌린다. 섞인 호출을 쪼개 보내는 것은 별도 이슈다 |
| `mention_coverage` 중앙값이 떨어진다 | 되돌린다 |

판정 (**과금된다. 전·후 한 번씩, 총 2회만 돈다**):

```bash
uv run pytest -m "eval and not integration and not e2e" tests/evaluation/chatbot/test_quality.py
```

### 5. 표와 ADR

이슈 성공 기준 3이 요구하는 표를 `findings.md`에 쓴다.

| 무엇을 줄이나 | 몇 초를 얻나 | 무엇을 잃나 | 근거 |
|---|---|---|---|

숫자는 1단계 표(전)와 4단계 뒤 재조회(후)에서 채운다. **못 채운 칸은 `미측정`이라고 적는다.**
추정치를 숫자처럼 적지 않는다.

기본값이나 계약을 바꾼 것이 있으면 `docs/decisions/`에 ADR 한 장을 더하고
`docs/README.md`의 결정 표에도 한 줄을 더한다 (안 더하면 `test_docs_index.py`가 빨개진다).

## 리뷰 2회차: 셋이 그대로 돌아왔다

같은 셋이 다시 나왔다. **설계만 커밋되고 코드가 안 바뀌었기 때문이다.** 1회차 뒤에
들어간 커밋은 `9b9e4cc docs(app-365): 리뷰 1회차 지적 셋의 설계 추가` 하나이고,
`src/` 는 한 줄도 안 움직였다 (`git log --oneline dev..HEAD`).

HEAD에서 셋을 다시 재현했다. 아래가 이 세션에서 실제로 돌린 것과 나온 값이다.

| # | 명령 | 나온 값 |
|---|---|---|
| 6 | `uv run pytest tests/unit/infrastructure/agent/chatbot/test_direct_parallel.py -m "not eval" -q` | `6 passed, 1 xfailed` (strict xfail이 그 경로가 산다는 뜻) |
| 7 | `_once([("read","n1"),("read","n1")])` 를 `PYTHONPATH=. uv run python` 으로 | `runs= ['n1', 'n1']` |
| 8 | `stage(TOOL)` 100ms 둘을 `asyncio.gather` | `total_ms=100 tool_ms=201 residual_ms=-100` |

**설계는 안 바꾼다.** 아래 6·7·8·9가 그대로 이번 회차에 할 일이다. 다만 지난 회차가
멈춘 자리를 보고 둘을 못박는다.

**(가) 6과 7은 한 함수의 한 흐름이다.** 절을 둘로 나눠 적은 탓에 구현이 두 갈래로
보였다. `direct_tools.wrap` 의 제어 흐름을 하나로 확정한다. `try` 는 하나다.

```mermaid
flowchart TD
    A[호출 하나가 들어온다] --> B{이 턴에 이미<br/>같은 지문인가}
    B -->|예| C[도구를 안 돌리고<br/>중복 안내로 답한다]
    B -->|아니오| D[지문을 먼저 예약한다]
    D --> E[도구 실행<br/>시간 재기 구간 안]
    E -->|성공| F[예약을 남긴다]
    E -->|결과가 실패| G[예약을 거둔다]
    E -->|바깥이 낸 실패| H[예약을 거두고<br/>이 호출에만 실패로 답한다]
    E -->|우리 버그| I[그대로 올린다]
    C --> J[형제 호출은 영향을 안 받는다]
    F --> J
    G --> J
    H --> J
```

지키는 순서가 셋이다. **① 예약은 실행 전에** 한다(7). **② 시간 재기 구간이 예외
경로까지 감싼다** — 안 그러면 터진 호출의 시간이 `tool_ms`에서 통째로 빠진다.
**③ 예외를 잡는 자리와 결과가 실패인 자리가 예약을 똑같이 거둔다.** 셋 중 하나만
빠져도 6이나 7이 반만 고쳐진다.

**(나) 8의 합집합은 이름 안에서만이다.** 서로 다른 이름이 겹치면 `residual_ms`는
여전히 음수가 될 수 있다. 지금 코드에서는 `context_fetch`·`assemble`·`model`·`tool`이
서로 안 겹치지만, 그것은 노드 배치가 지켜주는 것이지 계산식이 지켜주는 것이 아니다.
이름을 가로질러 합집합을 잡지 않는 이유는 그러면 `tool_ms`·`model_ms`가 서로의 몫을
깎아서 층별 분해 자체가 무너지기 때문이다. 대신 **못 지킨다는 것을 「확인 못 한 것」에
남긴다.**

## 리뷰 1회차: 병렬을 켠 자리의 세 구멍

4단계(`parallel_tool_calls=True`)가 들어간 뒤 codex 리뷰가 셋을 냈다. 셋 다 **이 세션에서
재현했다.** 아래 재현 명령과 출력이 근거다.

| # | 무엇 | 재현 | 나온 값 |
|---|---|---|---|
| 6 | 호출 하나의 예외가 그 메시지의 결과 전부를 버린다 | `test_direct_parallel.py`의 strict xfail | `xfailed` (그 경로가 실재한다는 뜻) |
| 7 | 한 메시지에 실린 같은 호출 둘이 **둘 다** 돈다 | `_once([("read","n1"),("read","n1")])` | `runs=['n1','n1']` |
| 8 | 겹친 도구 시간이 두 번 더해져 `residual_ms`가 음수가 된다 | `stage(TOOL)` 100ms 둘을 `asyncio.gather` | `total_ms=101 tool_ms=201 residual_ms=-101` |

```mermaid
flowchart LR
    A[6. 호출별 실패 격리<br/>`direct_tools`] --> B[7. 지문을 실행 전에 예약<br/>`direct_tools`]
    B --> C[8. 겹친 구간을 한 번만 세기<br/>`metrics`]
    C --> D[9. 문서 세 줄<br/>ADR · agent-design]
```

셋 다 병렬을 켜기 전에는 **드러나지 않던** 자리다. 6·7은 한 메시지에 호출이 하나뿐이면
성립하지 않고, 8은 `stage()`가 겹치지 않으면 정확하다.

### 6. 호출 하나의 실패를 그 호출에 가둔다

`ToolNode`의 기본 `handle_tool_errors`는 `_default_handle_tool_errors`이고, 그것은
`ToolInvocationError`(인자 검증 실패)가 아니면 **다시 올린다**
(`langgraph/prebuilt/tool_node.py`). 직결 도구 `notes_read`·`transcripts_search`는
`external_tool` 경계 밖이라 `context.sources`가 낸 `ContextUnavailableError`가 그대로
올라가고, `GraphSession`이 그것을 `TurnFailed`로 바꾼다.

**과장하지 않는다.** 병렬 전에도 이 예외 하나가 턴을 죽였다. 병렬이 바꾼 것은 **같이
성공한 형제 호출의 결과까지 같이 버려진다**는 것이다. 노트 넷을 한 번에 읽는 턴에서
서버가 하나에만 5xx를 내면, 성공한 셋의 본문이 이력에 남지 않고 사용자는 오류 문구만 본다.

`branches/direct_tools.py`의 `wrap`에서 `execute(request)`를 감싸고, 잡은 것은
`refuse(call, UNAVAILABLE, status="error")`로 그 호출에만 답한다.

**잡는 범위는 `DomainError`까지다.** `tools/boundary.py`가 이미 같은 선을 그어 두었다 —
외부가 낸 실패는 문구로 바꾸고 `TypeError` 같은 우리 버그는 안 덮는다. 직결 도구가 밖으로
내는 실패는 `HttpContextSource._get`이 전부 `ContextUnavailableError`로 좁혀 놓았으므로
이 선으로 실제 장애 경로가 덮인다. 문구는 코드 상수로 둔다(`UNAVAILABLE`). 프롬프트로
빼지 않는 이유는 이것이 모델의 행동을 바꾸려는 지시가 아니라 실패 사실 통보이기 때문이다.
잡을 때 `logger.warning`으로 도구 이름과 예외 타입을 남긴다. 본문은 안 남긴다 —
전사가 로그에 섞인다.

`GraphBubbleUp`(승인 `interrupt`)은 `ToolNode`가 우리 wrap 밖에서 먼저 다루고, 직결
갈래에는 승인이 없다. 건드리지 않는다.

판정:

```bash
uv run pytest tests/unit/infrastructure/agent/chatbot/test_direct_parallel.py -m "not eval"
```

`xfail(strict=True)` 마커를 지운다. 안 지우면 고친 순간 XPASS로 빨개진다.

### 7. 지문을 실행 **전에** 예약한다

지금은 `mark in executed_tools`를 보고 `await execute(...)` 뒤에 `add`한다. `_arun_one`이
`asyncio.gather`로 도는 자리라 같은 메시지의 두 호출이 둘 다 검사를 통과한다. 위 표의
`runs=['n1','n1']`이 그것이다.

검사 직후 `add`하고, 실패했으면 `discard`한다. 검사와 예약 사이에 `await`가 없으므로
이벤트 루프가 끼어들 자리가 없다.

```
mark = fingerprint(...)
if mark in executed: return refuse(..., duplicate)
executed.add(mark)                          # 예약. 여기까지 await가 없다
with stage(TOOL):                           # 예외 경로도 이 안에서 끝난다
    try:    output = await execute(...)
    except DomainError: executed.discard(mark); log; return refuse(..., UNAVAILABLE, error)
result = normalize(output)
if 실패: executed.discard(mark)
```

6과 7이 이 여덟 줄 하나다. 절이 둘인 것은 근거가 둘이어서이고 커밋은 하나로 간다.

**받아들이는 손실이 하나 있다.** 같은 메시지에 같은 호출이 둘 있고 첫째가 실패하면,
둘째는 이미 「중복」으로 답한 뒤라 재시도가 그 왕복에서는 안 된다. 다음 왕복에서는
`discard` 덕에 돈다. 반대로 예약을 안 하면 매번 두 번 부르게 되고, 그것이 이 이슈가
줄이려던 것 자체다.

**계약이 하나 바뀐다.** `test_direct_parallel.py`의
`test_실패한_호출은_지문에_안_남아_다시_돌_수_있다`가 지금 `runs == ["n1","n1"]`을 기대한다.
같은 메시지 안의 이야기라 이제 한 번만 돈다. 그 테스트는 **왕복을 넘긴 재시도**로 다시
쓴다(첫 메시지에서 실패 → 둘째 메시지에서 같은 인자로 재시도 → 돈다). 실패 뒤 재시도가
살아 있다는 것은 `test_direct_repeats.py`가 이미 순차로 지킨다.

판정:

```bash
uv run pytest tests/unit/infrastructure/agent/chatbot -m "not eval"
```

### 8. 겹친 구간을 한 번만 센다

`TurnMetrics.stage()`는 구간마다 지속 시간을 더한다. 순차일 때는 그것이 벽시계 분해와
같지만 병렬에서는 아니다. 위 표의 `tool_ms=201 / total_ms=101 / residual_ms=-101`이다.
`agent-design.md`가 `residual_ms`를 「잰 층의 합과 총소요의 차이」로 정의해 뒀으니
이 값은 정의를 어긴다. 대시보드에서 음수 잔차는 「계측 못 한 구간」으로도 안 읽힌다.

이름마다 **동시에 열려 있는 수**를 세고, 0 → 1에서 시각을 잡고 1 → 0에서만 더한다.
겹친 구간의 합집합이라 벽시계와 같아진다.

| 무엇 | 어디 |
|---|---|
| `stage_depth: dict[str, int]` · `stage_started: dict[str, float]` | `infrastructure/observability/metrics.py` |
| `stage()` 진입·이탈 계산 | 같은 파일. `stages`·`ttft_stages`·`residual` 계산식은 안 바꾼다 |

`entry`(첫 단계 전 시간)는 지금처럼 **가장 먼저 열린 단계**에서 정한다. `ttft_stages`는
첫 산출물 시점에 닫혀 있는 구간까지만 갖는다 — 지금도 그렇다.

판정:

```bash
uv run pytest tests/unit/infrastructure/observability/test_metrics.py -m "not eval"
harness/current/bin/checks
```

### 9. 문서 세 줄

| 어디 | 무엇 |
|---|---|
| `docs/decisions/2026-08-06-parallel-direct-tool-calls.md` | 「무엇을 잃을 수 있나」에 한 줄. **병렬은 호출별 실패 격리를 전제로 한다**. 격리가 빠지면 이득이 아니라 손실이다 |
| `docs/issues/APP-298-layer-restructure/agent-design.md` | 계측 문단에 한 줄. 겹친 구간은 한 번만 센다(합집합) |
| `findings.md` | 5단계 표의 「무엇을 잃나」 칸에 7단계의 손실(같은 메시지 안 실패 재시도 1회 유예)을 적는다 |

새 ADR은 안 만든다. 셋 다 이미 있는 결정(병렬 허용)을 성립시키는 조건이라 그 ADR 안에
있어야 같이 읽힌다. `docs/README.md`의 결정 표는 안 건드린다.

## 리뷰 1회차 테스트 케이스

### 실패 격리 (`test_direct_parallel.py`)

| 무엇 | 기대 |
|---|---|
| 병렬 둘 중 하나가 `ContextUnavailableError`를 올림 | 답이 둘. 실패한 쪽만 `status="error"` |
| 같은 상황에서 성공한 쪽 | 본문이 그대로 남는다. **버려지지 않는다** |
| 병렬 둘 중 하나가 `RuntimeError`를 올림 | **그대로 올라간다.** 우리 버그를 문구로 덮지 않는다 |
| 격리된 실패의 지문 | 안 남는다. 다음 왕복에 같은 인자로 다시 돈다 |
| 격리된 실패에 쓴 시간 | `tool_ms`에 남는다. 터진 호출이 시간에서 사라지면 도구 비율이 거짓이 된다 |

### 예약 (`test_direct_parallel.py`)

| 무엇 | 기대 |
|---|---|
| 한 메시지에 같은 인자 호출 둘 | 도구는 **한 번** 돈다. 답은 둘이고 둘째는 중복 안내 |
| 한 메시지에 다른 인자 호출 둘 | 둘 다 돈다 |
| 한 메시지의 첫째가 실패 · 둘째가 같은 인자 | 둘째는 중복 안내(그 왕복에서는 재시도 없음). **다음 메시지에서는 돈다** |

### 겹친 계측 (`test_metrics.py`)

| 무엇 | 기대 |
|---|---|
| 같은 이름 stage 둘을 겹쳐서 (각 100ms, 총 벽시계 100ms) | `tool_ms`가 약 100. 200이 아니다 |
| 같은 상황의 `residual_ms` | **0 이상.** 음수면 정의를 어긴 것이다 |
| 순차로 두 번 (각 50ms) | 약 100. 겹치지 않으면 지금과 같다 |
| 서로 다른 이름 둘을 겹쳐서 | 각자 자기 벽시계. 이름끼리는 안 섞인다 |
| 안쪽에 같은 이름을 한 번 더 (중첩) | 바깥 구간만큼만. 두 번 안 센다 |
| 겹친 구간 하나가 예외로 끝남 | 그 몫도 더해진다. `stage()`는 실패한 구간도 센다 |

## 리뷰 1회차에서 검토했고 안 고른 것

| 대안 | 왜 안 골랐나 |
|---|---|
| 6단계를 `ToolNode(handle_tool_errors=...)`로 | 한 줄로 끝나고 wrap이 낸 예외까지 덮는다. 하지만 그 경로는 `normalize()`를 안 거쳐서 상한·`artifact` 규약이 실패 답에만 갈린다. 잡는 범위도 「전부 아니면 타입 목록」이라 `boundary.py`가 그은 선과 다른 선이 하나 더 생긴다 |
| 6단계에서 `Exception`을 통째로 잡기 | 장애는 다 덮이지만 우리 버그가 「도구를 지금 쓸 수 없습니다」로 조용히 나간다. `boundary.py`가 같은 이유로 좁게 잡고 있다. 실제 장애 경로(`ContextUnavailableError`)가 `DomainError` 안에 있어서 넓힐 이유가 없다 |
| 7단계를 `asyncio.Lock`으로 | 검사와 예약 사이에 `await`가 없으면 락이 지키는 것이 없다. 없는 함정을 피하는 구조만 남는다 |
| 7단계를 라우팅에서 중복 제거로 (같은 지문 호출을 모델 응답에서 미리 지운다) | 답 없는 `tool_call`이 남아 다음 모델 호출이 400으로 죽는다. 3-b가 라우팅을 안 쓴 이유와 같다 |
| 8단계를 「병렬일 때 `tool_ms`를 안 잰다」로 | 도구가 총 소요의 몇 %인지가 이 이슈의 1단계 결론 자체다. 그 값을 버릴 수 없다 |
| 8단계를 구간 목록(시작·끝 쌍)을 다 모아 마지막에 합집합 계산으로 | 정확도가 같은데 턴마다 리스트가 자란다. 깊이 세기로 같은 답이 나온다 |

## 검토했고 안 고른 것

| 대안 | 왜 안 골랐나 |
|---|---|
| `orchestrator_steps: 50`을 낮춘다 | 이것은 LangGraph `recursion_limit`이라 **노드 방문 수**다. 도구 왕복 하나가 2~3을 먹어서 실제 상한은 왕복 16회쯤이고, 실측 최대가 7이다. 지금 아무것도 안 막고 있다. 낮추면 긴 정당한 작업만 `TOO_LONG`으로 죽는다 |
| `max_steps: 6`을 낮춘다 | 같은 이유다. 실측에서 provider 한 번에 도구 4가 최대였고 6에 안 닿았다 |
| `demote_after: 4`를 낮춘다 | 프리필을 줄이지만 **캐시 접두사를 깬다.** `_demote`가 접는 것은 이력의 앞쪽이라, 왕복이 하나 늘 때마다 프롬프트 접두사가 바뀌어 그 뒤가 전부 캐시 미스가 된다. `cache_hit_ratio` 중앙값 0.5는 [Responses API ADR](../../decisions/2026-08-03-responses-api-without-server-state.md)의 되돌리는 조건이다. 건드리려면 그 ADR과 같이 봐야 하고 이 이슈보다 크다 |
| provider의 마지막 정리 호출을 없앤다 | 핸드오프당 모델 호출 하나가 빠져서 이득이 가장 크다. 하지만 도구 결과 원문이 그대로 오케스트레이터 프리필로 들어가서, 아낀 호출을 **더 커진 오케스트레이터 호출**이 도로 먹을 수 있다. 이득과 손실이 같은 방향으로 안 움직여서 표 없이 못 정한다. 1·5단계의 표가 나온 뒤 후속 이슈 |
| effort를 `low` → `minimal`로 | APP-350·APP-351이 이미 그 축이고, 07-31 → 08-04 실측이 luna 이관만으로 크게 움직였음을 보여준다. 같은 축을 두 이슈가 동시에 흔들면 어느 쪽이 먹었는지 못 가른다 |
| 턴 전체에 벽시계 예산을 건다 | 폭주 턴을 자르는 안전망이지만, 실측 최댓값이 승인 대기였다. 그것을 먼저 떼어 놓고(3-a) 다시 봐야 진짜 폭주가 있는지 알 수 있다 |
| 아무것도 안 고치고 표만 낸다 | 성공 기준 2가 "총 소요가 줄었다"를 요구한다. 다만 1단계 표가 「이미 충분히 빠르다」로 나오면 이쪽이 정답이 되고, 그때는 4단계를 건너뛰고 그 판단을 `findings.md`에 적는다 |

## 테스트 케이스

정상 경로만 적지 않는다. **무엇이 잘못됐을 때 어떻게 실패해야 하는가**를 같이 적는다.

### 분류 함수 (`tests/unit/llmops/test_tool_loops.py`)

| 무엇 | 기대 |
|---|---|
| 공백 300초 + 반복 2회 | **승인 대기**. 우선순위가 반복보다 위다 |
| 공백 0, 반복 0, `gen_s/total=0.9` | 모델 호출 느림 |
| 공백 0, 반복 0, `tool_s/total=0.5` | 도구 실행 느림. 모델 비율이 높아도 도구가 먼저다 |
| `total_s=0` | 0으로 나누지 않는다. **미분류**를 낸다 |
| observation이 하나도 없는 trace | 예외가 아니라 `조회 실패` 행 |
| 같은 이름 다른 인자 2회 | 반복이 **아니다** |
| 같은 인자 키 순서만 다른 2회 | 반복이다 (`sort_keys`) |
| 429가 두 번 연속 | 재시도 한 번 뒤 `조회 실패`. 프로세스가 안 죽는다 |

### 왕복 계측 (`test_metrics.py`)

| 무엇 | 기대 |
|---|---|
| 도구 셋을 다른 인자로 | `tool_repeats=0`, `tool_seq`에 셋 |
| 같은 인자로 둘 | `tool_repeats=1` |
| 도구 15개 | `tool_seq`가 12개 + `+3` |
| `args=None` | 터지지 않는다. 계측은 본 기능을 못 끊는다 |
| 도구 0개 | 필드가 나오되 `tool_seq=`가 비고 `tool_repeats=0` |

### 승인 대기 (`test_approval_gate.py` 옆)

| 무엇 | 기대 |
|---|---|
| 승인 요청 → 5초 뒤 재개 | `approval_wait_ms`가 약 5000, `residual_ms`에서 빠졌다 |
| 승인 없이 끝난 턴 | `approval_wait_ms=0`. 없음(`없음`)이 아니다 — 실제로 0초다 |
| 승인 요청 뒤 사용자가 안 돌아옴 | 세션이 닫힐 때까지가 대기다. `outcome=aborted`와 같이 남는다 |
| 승인 두 번 | 둘이 더해진다 |

### 반복 차단 (`test_tool_stage.py` 옆)

| 무엇 | 기대 |
|---|---|
| 같은 검색 두 번 | 둘째는 도구를 **안 돌리고** 안내 `ToolMessage`. `tool_call_id`가 살아 있다 |
| 같은 이름 다른 `query` | 둘 다 돈다 |
| 첫 호출이 실패했고 같은 인자로 재시도 | **돈다.** 실패한 것은 반복이 아니라 재시도다 |
| 차단된 호출 뒤 다음 모델 호출 | 400이 안 난다 (답 없는 `tool_call`이 안 남는다) |
| 다른 턴에서 같은 검색 | 돈다. 판정 범위는 이 턴이다 |

### 병렬 호출 (4단계를 할 때만)

| 무엇 | 기대 |
|---|---|
| 직결 도구 둘이 한 번에 | 한 왕복에 둘 다 실행 |
| 직결 + 핸드오프가 섞여서 | 거절 갈래. 지금 동작 그대로여야 한다 |
| 병렬 둘 중 하나가 실패 | 나머지는 끝까지 간다 |

이 표의 마지막 줄은 「결과가 실패로 오는 것」까지만 지켰다. **예외로 오는 것**은 안 지켰고
그것이 리뷰 1회차의 6단계다. 나머지 케이스는 「리뷰 1회차 테스트 케이스」에 있다.

## 확인 못 한 것

- **8단계는 이름을 가로지르는 겹침을 못 막는다.** `tool`과 `model`이 동시에 열리면
  `residual_ms`는 다시 음수가 된다. 지금 그런 배치가 없다는 것은 읽어서 확인했지만
  (`orchestrator/model.py`가 세 구간을 차례로 열고 도구는 다른 노드다), 계산식이 아니라
  노드 배치가 지키는 것이다. 노드를 병렬로 놓는 변경이 오면 이 값이 조용히 깨진다
- **6단계의 `try`가 `stage(TOOL)` **안**이어야 한다는 것을 실측으로 안 봤다.** 밖에 두면
  터진 호출의 시간이 `tool_ms`에서 빠진다는 것은 코드를 읽고 낸 판단이다. 위 테스트
  표의 「격리된 실패에 쓴 시간」이 그것을 지킨다
- **`gen_n / tool_n`은 위 6건에서만 냈다.** 2.40 · 1.50 · 1.67 · 2.00 · 1.50 · 2.00으로
  중앙값 1.83이라 발동 조건(1.2)을 넉넉히 넘는다. 다만 **6건 중 5건이 luna 이관 전**이고,
  이관 뒤 표본은 2건뿐이다. 4단계를 발동시킬지는 1단계가 지금 코드로 다시 뜬 표가 정한다
- **429의 정확한 한도를 모른다.** 0.4초 간격은 설계 중 경험에서 고른 값이고 근거가 없다.
  실패가 20%를 넘으면 간격을 늘려야 한다
- **eval이 `mention_coverage` 값을 리포트로 남기는지 안 봤다.** `rules.mention_coverage`가
  함수로 있는 것까지 확인했다. 회차 간 비교로 쓰려면 값이 출력에 남아야 하는데, 안 남으면
  4단계의 판정이 성립하지 않는다. **implementer가 첫 eval 회차 전에 이것부터 확인한다**
- **거절 갈래 진입 비율을 지금 잴 방법이 없다.** 되돌리는 조건에 5%를 적었지만 그것을 세는
  계측이 없다. 4단계를 한다면 계측을 같이 넣어야 한다
- **`approval_wait`를 승인 없이 클라이언트가 끊은 경우와 어떻게 가를지** 코드로 확인 못 했다.
  `outcome=aborted`로 갈리기를 기대하지만 검증 안 했다
- **08-04 표본이 얇다.** luna 이관 뒤 `tools>=4` trace가 2건이다. 1단계 표가 "이미 빠르다"로
  나와도 그 결론이 2건에 얹혀 있다는 것을 `findings.md`에 적어야 한다
- **6단계: 실제로 모델이 같은 메시지에 `notes_read`를 여러 개 싣는지 운영에서 확인 못 했다.**
  병렬을 켠 뒤의 trace가 아직 없다. 재현은 전부 단위 테스트로 했다. `tool_seq`가 쌓이면
  보이는데 그것은 배포 뒤다
- **6단계: `ContextUnavailableError` 말고 어떤 것이 직결 도구에서 새어 나오는지 전수로 안 봤다.**
  `HttpContextSource._get`이 좁히는 것까지 읽었고, `rendering.notes`가 무엇을 올릴 수 있는지는
  안 봤다. 좁게 잡는 선택이라 못 잡은 것은 지금처럼 턴을 죽인다 — 나빠지지는 않는다
- **8단계: `ttft_stages`가 병렬 구간과 만나면 무엇이 되는지 실측 안 했다.** 첫 토큰 시점에
  열려 있던 구간이 스냅샷에 안 들어가는 것은 지금과 같지만, 병렬에서는 그 「열려 있는 구간」이
  둘 이상일 수 있다. `ttft_model_ms`가 그만큼 커 보인다. 값의 방향만 알고 크기는 모른다

## 내 설계에서 찾은 구멍

- **3-b(반복 차단)는 왕복을 안 줄인다.** 도구 시간(0.6~2.7초)만 아끼는데 그것은 총 소요의
  1~3%다. 손실이 0이라 넣지만, 이것으로 성공 기준 2를 못 채운다. 채우는 것은 4단계뿐이고
  4단계는 조건부다. **1단계 표가 「모델 호출 느림」이 아니면 이 이슈는 성공 기준 2를 못 채운
  채로 끝난다.** 그때는 못 채웠다고 적고 후속 이슈를 판다. 숫자를 만들어내지 않는다
- **4단계의 이득과 손실이 같은 지표에 안 걸린다.** 왕복은 줄고 거절은 는다. 둘을 합친
  순이득을 재려면 전·후 각각 여러 턴이 필요한데 eval 2회로는 표본이 얇다
- **1단계 표를 만드는 사람과 4단계를 결정하는 사람이 같다.** 발동 조건을 숫자로 못박은 것이
  그 대비이지만, 조건 자체를 내가 실측 6건을 보고 정했다. 자기 손으로 통과하기 쉬운 문턱을
  고를 수 있는 자리다
- **못 찾은 자리:** 왜 luna로 옮긴 뒤에도 `tools=5` 턴이 18.5초인지, 그 18.5초 안에서 모델
  호출 6번이 각각 무엇을 기다리는지를 못 갈랐다. 프리필이 커져서인지, 강도 때문인지,
  네트워크인지 지금 데이터로 안 갈린다. 갈리려면 generation별 `input` 토큰과 latency의
  상관을 봐야 하는데 그것을 1단계 스크립트가 안 낸다. **이것이 다음에 팔 자리다**
- **리뷰 1회차가 낸 셋을 내가 4단계 설계 때 못 봤다.** 셋 다 「병렬을 켠다」의 직접적인 귀결인데,
  4단계의 테스트 표에 「병렬 둘 중 하나가 실패」를 적으면서 그 실패를 **결과**로만 상상했다.
  예외·경쟁·계측 누적은 전부 「한 번에 하나」를 전제한 코드가 깨지는 자리이고, 그것을 세는
  질문(「지금 이 코드에서 동시성을 전제한 곳이 어디인가」)을 안 던졌다
- **7단계의 손실을 내가 스스로 받아들였다.** 같은 메시지 안 실패 재시도가 한 왕복 늦어지는
  것을 「받아들인다」고 적었지만, 그 빈도를 재는 계측이 없다. `refusals`처럼 세는 값을 넣을
  수도 있었는데 필드를 하나 더 늘리는 값이 그만하다고 판단했다. 틀렸으면 배포 뒤에도 안 보인다
- **못 찾은 자리:** 8단계의 합집합 계산이 `stage()` 밖의 다른 누적(`record_usage`·`ttft_stages`)과
  어긋나는 조합이 있는지 못 찾았다. 찾아본 것은 이름 하나의 겹침·중첩·순차 셋뿐이다
- **1회차 설계가 문서로만 남고 코드로 안 갔다.** 지적이 셋 그대로 돌아온 원인이 설계의
  내용이 아니라 **설계가 끝인 줄 알았다**는 것이다. 6·7을 두 절로 나눠 적은 것이 두 개의
  일처럼 보이게 했고, 어느 절도 「이 커밋이 나오면 끝」이라고 못 적었다. 이번 회차에
  통합 흐름 한 장과 「여덟 줄 하나, 커밋 하나」를 넣은 것이 그 대비다. **다만 계획이 코드로
  갔는지를 계획이 판정할 수는 없다.** 그것은 `checks`와 리뷰가 본다

## 계획과 다르게 간 것

구현하면서 갈린 자리다. 결과는 [`findings.md`](findings.md)에 있다.

| 계획 | 실제 | 왜 |
|---|---|---|
| 지문 함수를 `providers/exits.py`에서 공개로 올린다 | `domain/value_objects/tool_call.py`로 옮겼다 | 계측(`observability`)도 그것을 쓴다. `providers/`에 두면 `observability` → `agent` 순환이 나서 import가 죽는다 |
| 요청 사이 0.4초 | **4초** | Langfuse가 `x-ratelimit-limit: 15`(분당 15회)를 낸다. 0.4초로 돌렸더니 43건 중 29건이 429였다. 4초로 바꾸고 429에는 `retry-after`만큼 기다린다 |
| 점수 조회가 실패하면 받은 데까지 쓴다 | **올리고 종료 코드 1** | 받은 데까지로 표를 내면 분모가 조용히 줄어 "그 기간에 그런 턴이 적었다"로 읽힌다 |
| 승인 대기 테스트를 `test_approval_gate.py` 옆에 | `test_metrics.py`(누적 규칙)와 `test_stream_modes.py`(세션 배선)에 나눠 넣었다 | `test_approval_gate.py`는 실행 노드만 돌린다. 승인 대기는 `GraphSession`이 세는 값이라 그 파일에서 잴 수가 없다 |
| 반복 차단 테스트를 `test_tool_stage.py` 옆에 | `test_direct_repeats.py`를 새로 만들었다 | `test_tool_stage.py`는 도구 시간 계측이 주제다. 파일 하나가 두 이유로 바뀌게 된다 |
| 4단계는 조건이면 한다 | **했다.** 다만 eval을 못 돌렸다 | 1단계 표의 1위가 「모델 호출 느림」 42/43건이고 `gen_n/tool_n` 중앙값이 1.88이라 발동 조건(1.2)을 넘겼다. 판정에 필요한 eval은 과금돼서 구현 세션이 못 돌린다. 병합 전에 사람이 돌린다 |
| — | 거절 갈래 진입 계측(`refusals`)을 같이 넣었다 | 4단계의 되돌리는 조건이 그 비율인데 세는 자리가 없었다 |
| 왕복은 `tools` 하나로 센다 | `tool_batches`를 따로 넣었다 (리뷰 3회차) | 병렬을 켠 뒤 `tools`는 **호출 수**이고 왕복이 아니다. 노트 넷을 한 번에 읽은 턴이 `tools=4`로 남아서, 이 이슈가 줄이려던 것이 줄었는지가 안 보인다 |

## 리뷰 3회차: 왕복을 세는 값과 관측 페이지

둘 다 재현했다. 아래가 이번 회차에 고친 것이다.

| # | 무엇 | 어디 | 어떻게 고쳤나 |
|---|---|---|---|
| 10 | 병렬 호출 넷이 왕복 넷으로 세진다 | `observability/metrics.py` · 두 모델 노드 | 도구를 부른 **모델 응답**의 수를 `tool_batches`로 따로 센다. 세는 자리가 세션(`ToolStarted`)이 아니라 모델 노드다 — 거기서만 한 응답에 호출이 몇 개인지 안다 |
| 11 | trace 관측을 첫 100건만 읽고 성공으로 낸다 | `scripts/analyze_tool_loops.py` | `_scores`와 같은 패턴으로 `meta.totalPages` 끝까지 받는다. 한 쪽이라도 못 받으면 `조회 실패`로 남긴다 |

**10에서 `tool_roundtrips` 점수의 정의는 안 바꿨다.** 이름이 왕복인데 값이 호출 수라
이름이 정직하지 않지만, 정의를 바꾸면 이미 쌓인 299건과 비교가 끊긴다. `total_seconds`를
두고 `busy_seconds`를 새로 낸 것과 같은 처리다. 왕복은 `tool_batches` 점수가 갖는다.

판정:

```bash
uv run pytest tests/unit/infrastructure/observability/test_metrics.py tests/unit/infrastructure/agent/chatbot/test_orchestrator_binding.py tests/unit/llmops -m "not eval"
harness/current/bin/checks
```
