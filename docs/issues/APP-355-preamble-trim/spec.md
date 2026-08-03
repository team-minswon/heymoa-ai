# provider 프롬프트의 도구 알림 감축과 출력 길이 제어

**종류**: 구현

`providers/linear`·`providers/github`가 **매 도구 호출마다** 한 문장씩 서술하라고 시킨다.
`max_steps: 6`이라 한 handoff에 최대 여섯 번이고, APP-319 측정에서 느린 턴은 전부 도구를 2~7번 돌았다.
그런데 그 출력 토큰이 실제로 얼마인지 **재는 계기가 레포에 없다** — `output_tokens`라는 이름이
`src`·`tests`·`scripts` 어디에도 없다. 줄이는 것과 재는 것을 같이 넣는다.

## 지금 어떻게 생겼나 <!-- surveyor -->

- `src/heymoa/infrastructure/config/prompts.yml` — 9개 키의 평문 yaml 한 벌. `providers/linear`(36줄)와
  `providers/github`(42줄)에 "도구를 부르기 전에 무엇을 할지 한 문장으로 알립니다"가 있다.
  `chat/meeting`·`chat/note`·`chat/workspace`는 "**handoff 전에**"라서 도구 호출당 서술이 아니다.
- `src/heymoa/infrastructure/config/policies.py` — `load_prompts()`(32줄)가 패키지에 담긴 yml을 dict로 읽는다.
  `container.py:229`와 `scripts/register_prompts.py:46`이 같은 함수를 부른다.
- `src/heymoa/infrastructure/llm/prompts.py` — `LangfusePrompts._resolve`가 Langfuse `label="production"`을
  먼저 읽고 yml은 `fallback=` 인자로만 넘긴다. **런타임 원본은 yml이 아니라 Langfuse production이다.**
- `scripts/register_prompts.py` — `_upsert`(16~26줄)가 production과 본문이 같으면 `skipped`,
  다르면 `create_prompt(labels=["production"])`로 **새 버전을 만든다**. 라벨을 되돌리는 기능은 없다.
- `src/heymoa/infrastructure/config/profiles.yml` — `providers.linear`·`github` 둘 다
  `model: gpt-5`, `effort: medium`, `max_steps: 6`(26·37줄).
- `src/heymoa/infrastructure/agent/builder.py` — `ROLES = NodeRoles(answers={orchestrator.MODEL},
  narrates={providers.MODEL})`(34~37줄). 도구가 도는 동안 사용자가 보는 텍스트는 provider 계획 문장뿐이다.
- `src/heymoa/infrastructure/agent/stream/events.py` — `narrates` 노드의 텍스트를 `_narrated`에 버퍼링하고
  (83줄), `_flush`(109~117줄)가 **그 메시지에 `tool_calls`가 있을 때만** `TextDelta`로 흘린다.
  `tool_calls` 없이 끝나면 `pop`이 안 돼서 버퍼가 다음 handoff로 남는다.
- `src/heymoa/infrastructure/agent/providers/nodes/model.py` — 58~62줄이 같은 텍스트를
  `TURN_CONTENT`에 누적한다. 화면 장식이 아니라 저장되는 답의 일부다.
- `src/heymoa/infrastructure/agent/session.py` — 85~88줄의 `mark_output()`은 **비지 않은 `TextDelta`에서만**
  불린다. 119~123줄은 `turn_content`가 비면 `NO_ANSWER`로 턴을 실패시킨다.
- `src/heymoa/infrastructure/agent/providers/nodes/routing.py` — `after_model`(36~41줄)이
  `last.tool_calls` 유무만 본다. **텍스트는 라우팅에 안 쓰인다.**
- `src/heymoa/infrastructure/observability/metrics.py` — `record_usage`(122~136줄)가
  `input_tokens`·`cache_read`·`cache_creation`·`output_token_details.reasoning` 넷만 더한다.
  `_emit`(170~191줄) 포맷과 `_scores`(237~249줄) 어디에도 출력 토큰 자리가 없다.
- `src/heymoa/infrastructure/llm/models.py` — `_openai()`(46줄)의 `ChatOpenAI`.
  설치된 langchain-openai 1.4.0은 `verbosity` 필드를 받아 payload의 `text.verbosity`로 옮긴다
  (`.venv/.../langchain_openai/chat_models/base.py:812, 4378`).
  `src/heymoa/application/policies/nodes.py`의 `NodeSpec`은 model/effort/prompt 세 필드뿐이다.
- `tests/unit/infrastructure/config/test_policies.py` — 프롬프트 **이름**만 대조한다(73~84줄).
  본문을 단언하는 테스트는 레포에 없다.

```mermaid
flowchart LR
    Y["`prompts.yml`<br/>매 도구 호출마다 서술"] -->|fallback 인자| P["`LangfusePrompts._resolve`"]
    LF[("Langfuse<br/>production")] -->|먼저 읽힘| P
    P --> M["provider 모델 노드"]
    M -->|텍스트 버퍼| F["`_flush`<br/>tool_calls 있을 때만"]
    M -->|같은 텍스트| TC["`TURN_CONTENT`<br/>저장되는 답"]
    F --> D["`TextDelta`"] --> MO["`mark_output()`<br/>= first_token_ms"]
    M -.->|출력 토큰| X["재는 자리 없음"]
    Y -.->|손으로| RG["`register_prompts`"] -.-> LF
```

## 확인 못 한 것 <!-- surveyor -->

- **Langfuse production에 지금 올라가 있는 `providers/*` 본문.** 키가 없어서 조회를 안 했다.
  yml과 이미 갈라져 있으면 절감 폭의 기준선이 다르다. 착수 첫 태스크가 이것을 확인한다.
- **APP-319의 "86~99%가 첫 토큰 뒤"가 provider를 태운 턴에서 나온 것인지.** 원자료를 안 봤다.
- **gpt-5가 프롬프트 문구만으로 프리앰블을 실제로 얼마나 억제하는지.** 확률적이라 상한을 못 댄다.
  그래서 성공 기준을 "얼마나 줄었다"가 아니라 "잴 수 있게 됐다 + 방향이 맞다"로 잡았다.
- **`chat/*`의 오케스트레이터가 직결 도구(`notes.read`·`transcripts.search`)를 부를 때
  실제로 몇 문장을 쓰는지.** 프롬프트에 그런 지시가 없으니 모델 재량이고, 관측을 안 했다.

## 하려는 것과 하지 않는 것 <!-- designer -->

**한다**

1. `providers/linear`·`providers/github`의 서술 규칙을 **호출 횟수 기준에서 도구 성격 기준으로** 바꾼다.
   첫 도구 호출 앞 한 문장은 남기고, 승인이 걸리는 쓰기 도구 앞에도 남긴다.
   같은 조회를 반복하는 중간 왕복만 서술을 뺀다.
2. `TurnMetrics`에 `output_tokens`를 더한다. 로그 필드 하나와 Langfuse 점수 하나까지.
   **이게 없으면 이 이슈의 목표가 판정 불가다.**
3. `prompts.yml` 본문을 지키는 단위 단언을 `test_policies.py`에 넣는다.
   지금은 아무 검사도 이 변경의 회귀를 못 잡는다.
4. `scripts/register_prompts.py`를 돌려 Langfuse production에 올린다. 이것이 산출물의 일부다.

**안 한다**

- **`text.verbosity`는 이번에 안 넣는다.** 프롬프트(확률적, 작은 효과)와 verbosity(결정론적, 큰 효과)를
  한 배포에 넣으면 어느 쪽이 들었는지 못 가린다. `NodeSpec`(frozen) + `profiles.yml` 스키마 +
  `_openai`/`_bedrock` 분기로 번지는 무게이기도 하다. 이슈 「할 일」의 "볼지 봅니다"에 대한 답은 **안 넣는다**이다.
- **`chat/*` 셋은 안 고친다.** "handoff 전에"는 이미 handoff당 한 번이라 이 이슈가 지우려는
  호출당 서술이 아니다. 오케스트레이터 노드는 `answers`라 그 텍스트가 곧 사용자에게 가는 답이다.
- **추론 강도 하향은 APP-351**, **프롬프트/production 갈림 감지는 APP-292**.
- **`_narrated` 버퍼 누수(`events.py:113~115`)는 고치지 않는다.** 이번 변경이 그 조건을 흔하게 만드는
  것은 맞지만 원인이 다르다. 별도 이슈로 판다(아래 「걸쳐 있는 것」).

## 설계 <!-- designer -->

서술 규칙을 **횟수**가 아니라 **도구 성격**으로 다시 긋는다. 그러면 세 가지가 동시에 지켜진다 —
첫 출력이 앞당겨진 채로 남고(`first_token_ms`), 승인 카드 앞에 이유가 남고, `TURN_CONTENT`가 안 빈다.

`providers/linear`·`providers/github`의 둘째 줄을 이 뜻으로 바꾼다.

```
첫 도구를 부르기 전에 무엇을 할지 한 문장으로 알립니다.
그 뒤 같은 조회를 잇는 호출은 서술하지 않고, 하려는 일이 바뀔 때와
승인이 필요한 쓰기 도구를 부르기 전에만 한 문장을 덧붙입니다.
```

`prompts.yml` 두 항목의 **첫 줄과 셋째·넷째 줄은 글자 그대로 둔다**. 바뀌는 것은 둘째 줄 자리뿐이다.

```mermaid
flowchart TD
    S[handoff 시작] --> T1["첫 도구 호출"]
    T1 -->|앞에 한 문장| K1["남긴다<br/>= 그 턴의 첫 출력"]
    T1 --> T2["같은 조회를 잇는 2~5번째"]
    T2 -->|서술| C["뺀다<br/>= 이번에 줄이는 출력 토큰"]
    T2 --> T3["쓰기 도구 · 승인 게이트"]
    T3 -->|앞에 한 문장| K2["남긴다<br/>= 승인 카드의 근거"]
    K1 --> M["`mark_output()`"]
    K1 --> TC["`TURN_CONTENT` 안 빔"]
    K2 --> TC
```

측정 쪽은 `metrics.py` 세 자리를 손댄다. `record_usage`에 `usage.get("output_tokens")` 누적,
`_emit` 포맷에 `output_tokens=%d`, `_scores`에 `("output_tokens", float(...))`.
로그 필드와 Langfuse 점수가 같은 이름을 쓰는 기존 관례를 따른다.

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| 서술을 **전부** 없앤다 (이슈 원안에 가까움) | 출력 토큰이 가장 많이 준다 | 첫 문장이 그 턴의 첫 출력인 경우가 있어서(`session.py:85~88`) `first_token_ms`가 나빠진다. 승인 카드의 근거도 사라진다. 지연 지표를 개선하며 UX를 나쁘게 만드는 방향이다 |
| `text.verbosity: low`를 같이 넣는다 | 결정론적이고 효과가 크다 | 프롬프트 효과와 섞여 원인을 못 나눈다. 되돌릴 때 둘 다 되돌리게 된다. `NodeSpec`·`profiles.yml`·`models.py` 양쪽 분기로 번진다 |
| `max_steps`를 6에서 낮춘다 | 왕복 수라는 큰 항을 직접 줄인다 | 서술이 아니라 작업 자체를 자른다. 도달 못 하는 handoff가 늘면 품질 문제이지 절감이 아니다 |
| `chat/*`까지 같은 규칙을 적용한다 | 경계가 도구 성격 하나로 통일된다 | `chat/*`은 "handoff 전에"라 호출당 서술이 아니다. 오케스트레이터는 `answers`라 텍스트가 곧 답이고, 줄이면 답이 짧아진다. 지울 대상이 애초에 없다 |
| 계기(`output_tokens`)만 먼저 넣고 프롬프트는 다음 이슈 | 기준선을 확보한 뒤 잰다 | 계기 3줄과 프롬프트 2줄을 두 PR로 나눌 무게가 아니다. 대신 배포는 한 번이고 되돌리는 조건에 방향 악화를 걸어 둔다 |
| Langfuse UI에서 프롬프트를 고치고 yml을 뒤따라 맞춘다 | 런타임이 즉시 바뀐다 | 원본이 코드에서 벗어나 리뷰를 안 탄다. 이 레포는 yml이 원본이고 `register_prompts`가 올리는 방향이다 |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| `infrastructure/config` (프롬프트 본문) | 단위 (`test_policies.py`) | 대역 없음. `load_prompts()`가 실제 패키지 yml을 읽는다. 문구 회귀를 잡는 유일한 자동 검사다 |
| `infrastructure/observability` (`output_tokens`) | 단위 (`test_metrics.py`) | 대역. usage dict를 손으로 넣고 누적·로그 필드를 단언한다. LLM을 안 부른다 |
| `infrastructure/agent/stream`·`session` (첫 출력·`TURN_CONTENT`) | 단위 (`test_stream_events.py`) | 대역. 이미 있는 가짜 청크로 "서술 없는 provider 턴"을 만들어 `NO_ANSWER` 경계를 본다 |
| 통합 (`tests/integration/test_chat_metrics.py`) | 통합 | 대역 모델. `output_tokens`가 로그 한 줄에 실려 나오는지만 본다 |
| 실사용 (절감 폭) | Langfuse 관측 | **실물. 자동 판정 불가.** provider handoff를 태우는 eval 케이스가 `tests/evaluation/chatbot/cases/`에 하나도 없다(전부 `note-*`·`workspace-*`). 배포 후 `providers/*` generation의 `output_tokens` 중앙값을 전후 비교한다 |

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | `load_prompts()["providers/linear"]` | "첫 도구"라는 말이 있고, 호출마다 알리라는 옛 문구(`"도구를 부르기 전에 무엇을 할지"`)가 없다 | 정상 |
| 2 | `load_prompts()["providers/github"]` | 1과 같은 단언이 통과한다. 둘이 같은 규칙을 쓴다 | 정상 |
| 3 | `providers/*` 두 본문의 **첫 줄을 뺀 나머지 규칙 줄 집합** | 두 프롬프트가 공통 규칙을 공유한다(자리별 차이는 첫 줄뿐) | 경계 |
| 4 | `record_usage({"output_tokens": 120, "output_token_details": {"reasoning": 80}})` | `output_tokens == 120`이고 `reasoning_tokens == 80`. 둘이 겹쳐 세지 않는다 | 경계 |
| 5 | `record_usage({"input_tokens": 10})` (출력 키 없음) | `output_tokens == 0`. 예외가 안 난다 | 경계 |
| 6 | `record_usage(None)` 뒤 `done()` | 로그 한 줄에 `output_tokens=0`이 실린다 | 경계 |
| 7 | `record_usage`를 두 번 부른다 (호출 둘) | `output_tokens`가 **누적**된다. 마지막 값으로 덮이지 않는다 | 경계 |
| 8 | provider 노드가 텍스트 없이 `tool_calls`만 낸 뒤 오케스트레이터도 텍스트를 못 낸 턴 | `TurnFailed(NO_ANSWER)`가 난다. 조용히 빈 답을 저장하지 않는다 | 실패 |
| 9 | `_scores()`에서 `create_score`가 예외를 던진다 | 로그만 `debug`로 남고 턴이 안 죽는다 (기존 `_score`의 예외 삼킴이 새 점수에도 걸린다) | 실패 |
| 10 | `providers/*` 프롬프트에서 서술 규칙 줄을 통째로 지운다 (회귀 모사) | 1·2가 실패한다. 즉 이 단언이 실제로 회귀를 잡는다 | 실패 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | 안 바뀐다. SSE 이벤트 종류도 필드도 그대로고, `TextDelta`의 **내용**만 짧아진다 |
| 관측 (Langfuse · 로그) | 로그 포맷에 `output_tokens=%d`가 **추가**된다. 필드 이름으로 파싱하는 쪽은 안 깨지고, 위치로 자르는 쪽이 있으면 깨진다. Langfuse 점수에 `output_tokens`가 하나 는다. `providers/*` production 버전 번호가 +1 된다 |
| 비용 (토큰 · 과금되는 실행) | 줄이는 방향이다. `pytest -m eval`은 **안 돌린다** — provider handoff를 태우는 케이스가 없어서 과금만 하고 판정이 0이다 |
| 시크릿 (`toolCredentials` 경로) | 안 닿는다. 프롬프트와 계측만 고친다 |
| 저장되는 대화 기록 | `TURN_CONTENT`에 쌓이는 본문이 짧아진다. 지난 대화를 다시 열면 중간 조회의 설명이 없다. 첫 문장과 승인 앞 문장은 남으므로 "왜 돌았는지"는 남는다 |
| 후속 이슈 | `events.py:113~115`의 `_narrated` 버퍼 누수 — `tool_calls` 없이 끝난 provider 턴의 버퍼가 `pop` 안 돼서 다음 handoff의 `_flush`에 섞인다. 이번 변경이 그 조건을 흔하게 만든다. 착수 시 `creating-issues`로 판다 |
| 캐시 프리픽스 | **걱정이 안 물린다.** provider 프리필에 대화 이력이 안 실리고(`src/heymoa/infrastructure/agent/branches/handoff/prep.py`가 매번 비운다), 프리필의 대부분은 system 프롬프트가 아니라 도구 스키마다. `github`은 프리필이 원래 1024 미만이라 프롬프트 캐시가 애초에 안 걸린다 |

## 되돌리는 조건 <!-- designer -->

**하나라도 관측되면 되돌린다.**

- provider를 태운 턴의 `first_token_ms` 중앙값이 배포 전보다 **오른다**. 이 이슈는 TTFT를 지키는
  전제 위에 서 있고, 그것이 깨지면 총 지연이 줄어도 실패다.
- `TurnFailed`의 `NO_ANSWER` 비율이 오른다. `TURN_CONTENT`가 비는 턴이 생겼다는 뜻이다.
- 승인 카드(`ApprovalRequested`) 앞에 `TextDelta`가 없는 턴이 나온다.
- 배포 후 2주 동안 `providers/*` generation의 `output_tokens` 중앙값이 **안 줄었다**.
  줄지 않으면 프롬프트로는 안 되는 것이고, 다음은 `text.verbosity`(별도 이슈)다.

**되돌리는 절차는 `git revert` 하나로 안 끝난다.** 런타임 원본이 Langfuse production이다.

1. `prompts.yml`을 되돌리는 커밋을 만든다 (`git revert <해시>`)
2. `uv run python -m scripts.register_prompts` 를 **다시 돌린다**. `_upsert`는 라벨을 옮기지 않고
   옛 본문으로 새 버전을 하나 더 만든다. 이 실행 없이는 런타임이 안 돌아온다
3. Langfuse에서 `providers/linear`·`providers/github`의 production 버전 본문이 옛 문구인지 눈으로 확인한다

## 성공 기준 <!-- designer -->

- [ ] `providers/*` 프롬프트에 호출마다 알리라는 문구가 없고 "첫 도구" 규칙이 있다 — `uv run pytest tests/unit/infrastructure/config/test_policies.py -m "not eval"`
- [ ] `output_tokens`가 usage에서 누적되고 로그 한 줄에 실린다 (케이스 4~7, 9) — `uv run pytest tests/unit/infrastructure/observability/test_metrics.py -m "not eval"`
- [ ] 서술이 없는 provider 턴에서 `NO_ANSWER` 경계가 지켜진다 (케이스 8) — `uv run pytest tests/unit/infrastructure/agent/chatbot -m "not eval"`
- [ ] 단위·통합 전체가 통과한다 — `uv run pytest -m "not eval and not e2e"`
- [ ] 네 검사가 통과한다 — `harness/current/bin/wf checks`
- [ ] `register_prompts` 출력에 `providers/linear`·`providers/github` 두 줄이 있고 `created` 또는 `skipped`다. **이어서 한 번 더 돌리면 두 줄 모두 `skipped`다** — `uv run python -m scripts.register_prompts` 를 두 번
- [ ] 실사용 출력 토큰 절감 폭 — **판정 명령 불가.** provider handoff를 태우는 eval 케이스가 없고 사후 Langfuse 관측만 가능하다. 위 「되돌리는 조건」의 2주 관측이 이것을 대신한다
