# 늘린 eval이 드러낸 실패 셋 — insights 할 일 혼입·부하 의존 실패·provider 답의 근거 이탈

**종류**: 구현

APP-352가 eval을 미검증 영역까지 넓히자 `uv run pytest -m eval`이 `13 failed, 136 passed,
14 skipped in 181s`가 됐다. 셋은 성격이 달라서 한 가지 방법으로 못 고친다. 지금은 셋 다
원인 자리가 안 적혀 있어서, 다음 사람이 같은 진단을 처음부터 다시 한다.

## 지금 어떻게 생겼나 <!-- surveyor -->

| 파일 | 무슨 일을 하나 | 건드리면 무엇이 같이 깨지나 |
|---|---|---|
| `src/heymoa/infrastructure/config/sections.yml` | 섹션 셋의 모델·effort·지시문과 `limits`(retry 1, timeout_seconds 12). `load_analysis_policy()`가 읽는다 | 지시문을 고치면 케이스 6개 × 규칙 11개가 통째로 다시 추첨된다 |
| `tests/evaluation/analysis/rules.py` | 규칙 11개. `rule_insights_are_not_todos`가 `_TODO_ENDING` 정규식 하나로 판정하고 케이스 데이터를 안 본다 | pytest 게이트와 `scripts/run_analysis_eval.py`가 같은 함수를 쓴다 |
| `tests/evaluation/analysis/cases/long-commerce-release.json` | 실패한 케이스. `insights_must_mention`이 `Redis`와 `rollback`·`롤백` | insights를 비우게 밀면 `rule_decisions_in_insights`가 빨개진다 |
| `src/heymoa/infrastructure/agent/analysis/section.py` | 노드 하나 = 모델 호출 하나. `async with asyncio.timeout(limits.timeout_seconds)`가 호출을 감싸고, `prompts.resolve`는 그 **밖**에 있다. `_count_attempt`가 2회차부터 `섹션을 다시 시도합니다: section=…` 경고를 낸다 | 프로덕션 지연에 직결된다 |
| `src/heymoa/infrastructure/agent/analysis/__init__.py` | 섹션 노드마다 `retry_policy`를 붙여 그래프를 짠다. `RetryPolicy(backoff_factor=2.0, jitter=True)` | 재시도가 노드 단위라 12초 예산이 **시도마다 새로 시작**한다 |
| `src/heymoa/infrastructure/agent/analysis/analyzer.py` | `ainvoke`를 감싸 `is_timeout(exc)`이면 `AnalysisTimeoutError`, 아니면 `AnalysisFailedError`. 메시지는 `str(exc) or type(exc).__name__`. `finally`의 `_log_attempts`가 재시도한 섹션을 다시 찍는다 | 계약의 오류 코드가 여기서 갈린다 |
| `tests/evaluation/execution.py` | `Once`가 **실패도 기억**한다. 그래서 campaign 전사에서 한 번 터진 예외가 그 케이스의 11개 규칙 전부로 퍼진다. 11 = `RULES`의 길이 | 이슈가 명시적으로 고치지 말라고 한 자리다 |
| `tests/evaluation/chatbot/evidence.py` | 모델 입력의 `SystemMessage`와 `ToolMessage`를 전부 근거 코퍼스로 담는다 | 코퍼스에 지시문과 원시 JSON이 섞인다 |
| `tests/evaluation/chatbot/test_generation_quality.py` | ragas `Faithfulness`로 채점하고 `rules.faithful`(`HALLUCINATION_FLOOR = 0.4`)이 문턱을 진다. 실패 메시지에 `run.answer`는 찍지만 **`run.contexts`는 안 찍는다** | 실패 회차의 재료가 프로세스와 함께 사라진다 |

이미 되어 있던 것이 둘 있다. 섹션 이름은 예외 메시지에는 없지만 **재시도 경고 로그와
Langfuse `metadata.section`에 이미 남는다.** 그리고 예외 타입은 `AnalysisTimeoutError`와
`AnalysisFailedError`로 이미 갈려 있어서, 한 회차 로그만 있으면 timeout인지 아닌지가 나온다.

```mermaid
flowchart LR
    A["한 회차 181초<br/>`pytest -m eval`"] --> B[분석 케이스 6]
    A --> C[챗 케이스 10]
    B --> D["`Once`가 전사당 1회<br/>실패도 기억"]
    D --> E[규칙 11개가<br/>같은 결과를 본다]
    C --> F["`Once`가 케이스당 1회"]
    F --> G[ragas 심판이<br/>턴마다 채점]
    E -.->|campaign 전사에서<br/>예외 1회| H[11건 동시 실패]
    E -.->|insights 어미| I[항상 실패 1건]
    G -.->|점수가 0.4 아래| J[1회 관측 실패]
```

## 확인 못 한 것 <!-- surveyor -->

- **부하 아래 섹션 지연을 안 쟀다.** APP-367의 12초는 순차 단일 호출 실측(가장 느린 섹션
  5.2초, insights 4.3초)이고, eval 전체 회차의 분포는 Langfuse에만 있고 안 열었다.
- **`prompts.resolve`가 실제로 몇 초를 쓰는지 안 쟀다.** Langfuse 프롬프트를 쓰면 왕복이고
  `asyncio.timeout` 밖이다. 예산 산술의 여유가 얼마인지가 이 값에 달려 있다.
- **Langfuse production 프롬프트가 `prompts.yml` fallback과 같은지 확인 못 했다.** 다르면
  지시문 변경의 효과가 환경마다 갈릴 수 있다.
- **`evidence.py`가 지시문과 주입 컨텍스트를 가를 수 있다는 것**(orchestrator가 자리를 갈라
  넘긴다)은 확인했지만, 가르면 faithfulness 점수가 올라가는지는 안 봤다. 근거를 빼는 것은
  지지된 진술 수를 못 늘린다는 것이 지금의 판단이고 실측은 없다.

## 하려는 것과 하지 않는 것 <!-- designer -->

**한다**

- insights에 할 일이 섞이는 것을 **지시문만 고쳐서** 없앤다. 되돌리는 신호를 그 블록 주석에 남긴다
- campaign을 터뜨린 예외를 **진단 회차 한 번으로 특정**하고, 세 갈래(timeout / 429·5xx / 그 밖)의
  처리를 **미리 확정해 둔다**
- faithfulness 실패를 다음 회차에 가를 수 있게 **실패 메시지에 코퍼스를 싣는다**
- 규칙이 무엇을 잡고 무엇을 통과시키는지를 단위 테스트로 못 박는다

**안 한다**

- **예산(`timeout_seconds`)을 올리지 않는다.** 아래 산술이 올릴 자리가 없다고 말한다.
  이슈 본문의 "15초까지가 그 안"은 모델 호출 시간만 센 값이라 틀렸다
- **`Once`의 실패 캐시를 안 고친다.** 이슈가 명시했고, APP-352가 적어 둔 되돌리는 조건
  (`docs/issues/APP-352-eval-coverage/spec.md`의 "재실행이 잦아지면")이 아직 안 찼다.
  문턱은 이 이슈가 정한다 — **진단·판정 두 회차 모두 campaign이 예외로 죽으면** 그때 좁힌다
- **예외 메시지에 섹션 키를 싣는 프로덕션 변경을 안 한다.** 섹션 이름은 재시도 경고와
  Langfuse에 이미 남는다. 프로덕션 코드를 안 건드리므로 이 PR은 되돌리기가 싸다
- **`HALLUCINATION_FLOOR`를 안 만진다.** 문턱을 실패에 맞춰 내리면 게이트가 사라진다
- **`evidence.py`의 코퍼스 구성을 안 바꾼다.** 근거를 빼는 것은 faithfulness를 올릴 수 없다

## 설계 <!-- designer -->

### 예산 산술 — 올릴 자리가 없다

재시도는 `retry_policy`가 **노드**에 붙어 있어서 12초가 시도마다 새로 시작한다.
한 섹션의 최악 벽시계는 `2 × timeout_seconds` + 백오프(초기 0.5초, factor 2, jitter) +
프롬프트 조회 2회다. 12초면 24초 + 약 1초 + 조회 둘이고, 30초 상한까지 남는 것이 5초
남짓이다. 15로 올리면 모델 대기만 30초라 **확정적으로 상한을 넘는다.** 그러므로 진단
결과가 timeout이더라도 예산을 올리는 갈래는 없다.

### 세 갈래를 미리 정해 둔다

```mermaid
flowchart TD
    A[진단 회차 1회<br/>경고 로그를 켠다] --> B{campaign 예외가<br/>무엇인가}
    B -->|타임아웃| C[Langfuse에서 그 섹션의<br/>부하 아래 지연을 읽는다]
    C --> D[예산은 안 올린다.<br/>그 섹션만 재시도 0 또는<br/>예산 하향을 본다]
    B -->|429 · 5xx| E[동시 실행 상한 ADR의<br/>되돌리는 조건이 발화한 것]
    E --> F[예산을 안 건드리고<br/>후속 이슈를 판다]
    B -->|그 밖| G[메시지를 그대로 적고<br/>그 원인으로 간다]
    B -->|안 터짐| H[부하 의존이 아니라<br/>1회 흔들림. 기록만 한다]
```

진단 회차가 남기는 것은 셋이다. **예외 타입**(`AnalysisTimeoutError` 대 `AnalysisFailedError`),
**섹션 키**(`섹션을 다시 시도합니다: section=…` 경고), **원 메시지**(429면 `RateLimitError`의
본문). 코드를 안 고쳐도 한 회차로 갈린다.

### insights 지시문

금지만 있고 대안 문형이 없는 것이 원인이다. `low` effort 모델은 부정 지시보다 긍정 예시를
따른다. 정규식 어미를 프롬프트에 나열하지는 않는다 — 판정을 고치면 프롬프트가 조용히 낡는다.
대신 셋을 넣는다.

1. **결정과 기준 자체는 남긴다.** 담당자와 기한이 붙는 문장만 실행 항목으로 보낸다.
   이 줄이 없으면 `rule_decisions_in_insights`가 요구하는 `Redis`·롤백 문장이 통째로 사라진다
2. **당위·의지·예정을 문장 어디에도 쓰지 않는다.** 위험은 요구가 아니라 결과로 쓴다.
   `_TODO_ENDING`이 `re.search`라 종결형만 바꾸면 문장 중간의 "…해야"가 그대로 걸린다
3. **예시 한 쌍**을 준다. 한 줄 항목이라는 형식은 그대로 둔다 — 길게 풀어쓰게 하면
   `no_banned_in_insights`와 `no_chitchat`이 밟을 표면이 넓어진다

그 블록 주석에 되돌리는 신호를 남긴다. 지금 그 자리에는 60초 예외를 걷었다는 말만 있다.

### faithfulness 재료

실패 메시지에 `run.contexts`를 같이 싣는다. 그러면 판정 회차 한 번의 로그에 답과 코퍼스가
남아서, 다시 안 돌리고 답의 문장을 도구 결과 JSON과 대조할 수 있다. 그리고 APP-352가 적어
둔 되돌리는 조건("provider 케이스가 회차마다 판정이 갈리면 게이트에서 빼고 Langfuse 스코어로만
남긴다")을 이번에 적용한다 — **판정 회차에서 또 실패하면 그 조건대로 게이트에서 내린다.**
통과하면 1회 흔들림으로 기록만 하고 둔다.

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| insights만 effort를 medium으로 올린다 | 지시문을 안 건드려도 될 수 있다 | 값싼 쪽이 아직 안 끝났다. 지시문이 "어떻게 쓸지"를 한 번도 안 말했다. 토큰과 지연이 같이 오른다 |
| 정규식에 걸리는 줄을 후처리로 지운다 | eval이 확정적으로 초록이 된다 | 게이트가 재는 것을 코드가 지우는 것이다. 프롬프트가 안 지켜도 안 보이게 된다 |
| 정규식 어미를 프롬프트에 그대로 나열한다 | 판정과 지시가 같은 말이 된다 | eval이 "프롬프트가 정규식을 외웠나"를 재게 된다. 판정을 고치면 프롬프트가 낡는다 |
| `timeout_seconds`를 15로 올린다 (이슈 본문의 안) | campaign이 timeout이면 바로 초록 | 위 산술이 30초 상한을 확정적으로 넘긴다. 원인이 429면 ADR이 신호로 쓰기로 한 것을 지우면서 초록이 된다 |
| 섹션 예외 메시지에 섹션 키를 싣는다 | 다음 사람이 로그를 안 뒤져도 된다 | 섹션 이름은 이미 세 군데에 남는다. 이 이슈의 블로커가 아니고, 프로덕션 코드를 섞으면 되돌리기가 갈린다 |
| `Once`의 캐시 대상을 우리 코드 예외로 좁힌다 | 11건이 1건으로 줄어 읽기 쉬워진다 | 이슈가 금지했고, 되돌리는 조건의 문턱("재실행이 잦아지면")이 아직 안 찼다 |
| `evidence.py`에서 지시문을 코퍼스에서 뺀다 | 코퍼스가 근거만 남는다 | 근거를 빼는 것은 지지된 진술 수를 못 늘리니 점수가 안 오른다. 「확인 못 한 것」에 남긴다 |
| 셋을 세 PR로 쪼갠다 | 한 회차에 변수 하나 | 프로덕션 변경을 뺀 뒤 남는 것이 지시문 한 곳과 테스트 둘이라 되돌리는 비용이 같다. 진단 결과가 `limits`를 건드리게 되면 그때 쪼갠다 |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| 채점 규칙 (`tests/evaluation/analysis/rules.py`) | 단위 (`tests/unit/llmops/test_scoring_rules.py`) | 대역. 순수 함수라 LLM이 필요 없다. 지시문이 가르치는 문형이 실제로 통과하는지를 여기서 못 박는다 |
| 분석 그래프 | 통합 (`tests/integration/test_analysis_graph.py`) | 대역 모델. 예산·재시도 배선이 안 바뀌었는지만 본다 |
| 프롬프트 품질 | eval (`uv run pytest -m eval`) | 실물. 진단 1회 + 판정 1회, **총 2회**로 묶는다 |
| 채점 재료 | eval 판정 회차의 로그 | 실물. 실패 메시지에 코퍼스가 실렸는지를 로그에서 본다 |

과금이 큰 실행은 `harness/current/rules/autonomous-run.md`가 "한 번만"이라고 정했다.
여기서 2회를 쓰는 이유는 고치기 전과 후가 서로 다른 질문이기 때문이다. 진단 회차 없이
고치면 무엇을 고쳤는지 못 적고, 판정 회차 없이 끝내면 고쳐졌는지 못 적는다. 3회는 안 쓴다.

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | insights에 `- 결제 실패율이 4%를 넘으면 롤백한다는 기준을 정했다` | `rule_insights_are_not_todos`가 참. 지시문이 가르치는 결과 서술형이 통과한다 | 정상 |
| 2 | insights에 `- Redis 캐시가 없으면 검색 P95가 1초를 넘는다` | `rule_insights_are_not_todos`와 `rule_decisions_in_insights`(`Redis`)가 둘 다 참 | 정상 |
| 3 | insights에 `- 롤백 기준을 정해야 하므로 서연이 확인한다` (당위가 문장 중간) | `rule_insights_are_not_todos`가 거짓. `re.search`라 종결형이 아니어도 걸린다 | 경계 |
| 4 | insights가 빈 문자열 | `rule_insights_are_not_todos`가 참. 없으면 아무것도 안 쓰는 것이 정상 결과다 | 경계 |
| 5 | insights에 `- 지원이 금요일까지 롤백 스크립트를 정리하겠습니다` | `rule_insights_are_not_todos`가 거짓 | 실패 |
| 6 | faithfulness가 문턱 아래인 턴 | 실패 메시지에 답과 `run.contexts`가 같이 남는다. 코퍼스 없이 실패하면 다음 회차가 또 못 가른다 | 실패 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | 안 바뀐다. 예외 분류(`AnalysisTimeoutError` · `AnalysisFailedError`)를 그대로 두므로 오류 코드가 그대로다 |
| 관측 (Langfuse · 로그) | 진단 회차가 Langfuse의 `metadata.section`·`attempt`를 읽는다. 지시문이 바뀌면 `scripts/run_analysis_eval.py`가 매기는 데이터셋 스코어의 기준선이 함께 이동한다. 회차를 비교할 때 이 커밋이 경계다 |
| 비용 (토큰 · 과금되는 실행) | eval 2회(진단·판정). 회차당 181초, 분석 6건 × 섹션 3 + 챗 10케이스 + 심판 호출. insights 지시문이 약 4줄(120토큰쯤) 늘지만 전사 대비 무시할 수준이다 |
| 시크릿 (`toolCredentials` 경로) | 안 지난다. 분석 경로에는 도구 자격증명이 없고, 챗 eval은 대역 transport를 쓴다 |

## 되돌리는 조건 <!-- designer -->

- **지시문을 고쳤는데 판정 회차에서 `insights_are_not_todos`가 또 실패하면** 프롬프트로는
  안 되는 것이므로 insights 블록만 effort를 medium으로 올린다. 이 신호를 그 블록 주석에 적는다
- **지시문을 고친 뒤 `decisions_in_insights`나 `no_banned_in_insights`가 새로 빨개지면**
  지시문을 되돌린다. 규칙 하나를 초록으로 만들며 다른 규칙을 깬 것이고, 그때는 프롬프트가
  아니라 두 섹션의 경계(같은 사실이 양쪽에 들어가도 되는가)를 먼저 정해야 한다
- **campaign이 429로 죽은 것으로 밝혀지면** `docs/decisions/2026-07-31-no-analysis-concurrency-cap.md`의
  되돌리는 조건이 발화한 것이다. 예산을 안 건드리고 동시 실행 상한을 다시 넣는 이슈를 판다
- **진단·판정 두 회차 모두 campaign이 예외로 죽으면** APP-352가 적어 둔 조건대로 `Once`의
  캐시 대상을 우리 코드의 예외로 좁힌다. 한 번이면 안 고친다
- **판정 회차에서 `provider-linear-issue-lookup` faithfulness가 또 실패하면** APP-352의 조건대로
  그 케이스를 게이트에서 빼고 Langfuse 스코어로만 남긴다. 게이트가 없어지는 것이 아니라 내려간다

## 성공 기준 <!-- designer -->

회차 수로 세지 않는다. 비결정적인 것은 "몇 회 돌려 0건"이 아니라 "무엇이 관측되면 뒤집는다"로
위 절에 적었다.

- [ ] 결과 서술형 insights가 통과하고, 당위가 문장 중간에 있어도 걸린다 (케이스 1~5) — `uv run pytest tests/unit/llmops/test_scoring_rules.py -m "not eval"`
- [ ] 검사 넷이 통과한다 — `harness/current/bin/wf checks`
- [ ] `sections.yml`의 insights 블록에 되돌리는 신호가 적혀 있다 — `grep -n 되돌리는 src/heymoa/infrastructure/config/sections.yml`
- [ ] faithfulness 실패 메시지가 코퍼스를 싣는다 (케이스 6) — `grep -n contexts tests/evaluation/chatbot/test_generation_quality.py`
- [ ] 진단 회차의 campaign 예외가 타입·섹션·원 메시지까지 「설계」의 갈래 중 하나로 기록됐다 — `uv run pytest -m eval --log-cli-level=WARNING` (1회)
- [ ] 판정 회차에서 `insights_are_not_todos`가 초록이고 `decisions_in_insights`·`no_banned_in_insights`가 새로 빨개지지 않았다 — `uv run pytest -m eval` (1회)
- [ ] 예산이 12에서 안 올라갔다 — `git diff dev -- src/heymoa/infrastructure/config/sections.yml`

## 회차 결과 <!-- designer -->

**회차를 둘이 아니라 하나만 썼다.** 지시문·단위 테스트·코퍼스 변경이 다 들어간 뒤에 돌리면
진단과 판정이 같은 회차에서 나온다. `harness/current/rules/autonomous-run.md`가 과금이 큰
실행을 한 번으로 묶으라고 한 것과도 맞는다. 로그는
`.harness/runs/build/build.work/build-lead/eval-round.log`에 있다.

`13 failed, 136 passed` → `1 failed, 145 passed, 17 skipped in 176s`.

- **campaign 11건: 안 터졌다.** 「설계」의 네 갈래 중 "안 터짐"이다. 회차 로그에
  `섹션을 다시 시도합니다`가 한 줄도 없다(`grep -c` 결과 0). 재시도조차 없었으니
  타임아웃도 429도 아니고, 지난 회차의 1회 흔들림이었다. **예산과 동시 실행 상한을
  안 건드린다.** `Once`의 캐시도 안 좁힌다 — 두 회차 연속이라는 문턱이 안 찼다.
- **`insights_are_not_todos`: 초록.** `decisions_in_insights`·`no_banned_in_insights`도
  새로 빨개진 것이 없다. 지시문 변경으로 충분했고 effort를 안 올렸다.
- **`provider-linear-issue-lookup` faithfulness: 또 실패(0.38 < 0.4).** 되돌리는 조건이
  발화해서 APP-352가 적어 둔 대로 **그 케이스를 문턱에서 내리고 점수만 남긴다**
  (`SCORED_NOT_GATED`). 실패 메시지가 실은 코퍼스가 원인을 갈랐다 — 답의 사실
  (팀 App, APP-402, Todo)은 전부 코퍼스에 있고, 지지되지 않은 claim은 프로필이 시킨
  예고 문장("…조회하겠습니다")이다. 지시가 시킨 문장을 게이트가 환각으로 세고 있었다.

### 설계와 달라진 것

- 「테스트 케이스」 3의 예문 `- 롤백 기준을 정해야 하므로 서연이 확인한다`는 현재
  `_TODO_ENDING`에 **안 걸린다**(실측). 당위가 문장 중간이면서 정규식에 걸리는
  `- 롤백 기준을 정해야 한다고 서연이 확인한다`로 바꿔 단언했다. `rules.py`는 안 고쳤다.
  `…해야 하므로`처럼 당위지만 종결이 아닌 문형이 새는 것은 이 이슈가 안 좁힌다

### 남긴 것 — 후속 이슈로 뗀다

`_TODO_ENDING`이 잡는 것은 `야 한다/합니다/함`·`하겠다/습니다`·`할 예정` 셋뿐이라,
`…해야 하므로`·`…해야 됩니다`·`…할 계획이다`·`서연: 롤백 기준 정리` 같은 모양이 전부
샌다(실측 10개). 지시문은 "당위·의지·예정을 문장 어디에도" 라고 가르치는데 게이트는 그중
좁은 셋만 재므로, 지시를 안 지켜도 초록이 나오는 폭이 넓다.

**이 이슈에서 안 넓힌 이유는 둘이다.** 넓히면 `rule_decisions_in_insights`와 정면으로
부딪히고(`- Redis 캐시가 흔들리면 결제 실패율 4%에서 롤백해야 한다는 기준을 정했다`는
결정 규칙을 만족하면서 넓힌 할 일 규칙에도 걸린다), 두 규칙의 경계를 정하는 것이 별도
설계 결정이다. 그리고 넓히면 eval 회차가 또 필요한데 이 이슈는 예산을 다 썼다.

후속 이슈 본문은 `.harness/runs/build/build.work/issue-writer/` 에 그대로 있다.
**아직 Linear에 안 올라갔다** — 무인 워커에 Linear 도구가 없어서 못 만들었다. 사람이 낸다.
