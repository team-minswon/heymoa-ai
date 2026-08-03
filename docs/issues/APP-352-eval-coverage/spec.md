# eval 미검증 영역 전면 커버와 판정 모듈화

**종류**: 구현

프롬프트를 고쳤을 때 무엇이 나빠졌는지 알려주는 층이 eval인데, 지금 그 층은 여섯 자리 중
셋을 안 덮는다. `chat/meeting`은 하네스가 `chat_kind`를 안 넘겨서 한 번도 안 돌고,
`providers/linear`·`providers/github`는 케이스가 0건이다. 게다가 케이스 하나가 실패하면
규칙 수만큼 재과금돼서, 케이스를 늘리기 전에 비용 구조부터 막아야 한다.

## 지금 어떻게 생겼나 <!-- surveyor -->

**챗봇 eval 경로**

| 파일 | 무슨 일을 하나 | 이 이슈가 무는 자리 |
|---|---|---|
| `tests/evaluation/chatbot/harness.py` | 케이스 하나를 실제 모델로 멀티턴 실행해 `TurnRun` 목록을 만든다. pytest와 `scripts/run_chatbot_eval.py`가 같이 쓴다 | `_run_turn`이 `ChatTurn`을 만들 때 `chat_kind`를 안 넘겨 항상 `PERSONAL`. `meeting` 프로필이 절대 안 걸린다. 이벤트 루프가 `ApprovalRequested`를 안 본다. `ToolDeps(search=...)`만 주고 `external`은 기본값이라 크리덴셜을 주면 진짜 Linear/GitHub로 나간다 |
| `tests/evaluation/conftest.py` | `run_chat`·`analyze` fixture가 케이스당 한 번만 모델을 부르고 캐시한다 | `cache[key] = await ...` 한 줄이라 **예외면 캐시가 안 남는다**. `run_chat` 소비자가 9개(`test_quality.py` 8 + `test_generation_quality.py` 1)라 실패 케이스가 최대 9번 과금된다. 분석은 규칙 11개라 11번 |
| `tests/evaluation/chatbot/rules.py` | 판정 7개가 이미 순수 함수이고 `RULES` 목록이 pytest와 Langfuse 평가자를 잇는다 | 이슈의 「판정을 순수 함수로 뽑는다」는 **이미 되어 있다**. 새 규칙을 이 목록에 더하기만 하면 된다 |
| `tests/evaluation/chatbot/loading.py` | 케이스 JSON을 `ChatCase`로 읽는다. `build_case`를 Langfuse 아이템도 같이 쓴다 | `ChatCase.profile`이 이름과 달리 **scope로 쓰인다**(`scope=case.profile`). 필드 이름을 갈면 이미 올라간 Langfuse 데이터셋 아이템이 안 읽힌다 |
| `tests/evaluation/chatbot/test_quality.py` | 규칙 7개를 테스트 8개로 감싼다 | 테스트마다 `await run_chat(case)`를 부른다. 캐시가 뚫리면 여기서 곱해진다 |

**런타임 쪽 (읽기만 하고 안 고친다)**

| 파일 | 무슨 일을 하나 |
|---|---|
| `src/heymoa/infrastructure/observability/metrics.py` | `TurnMetrics`가 첫 비공백 `TextDelta`에서 `mark_output()`으로 TTFT를 얼리고, 실행 끝에 `first_token_ms`·`reasoning_tokens`·`tools`가 담긴 로그 한 줄을 낸다 |
| `src/heymoa/infrastructure/agent/session.py` | `_counted`가 이벤트를 흘리며 센다. `_conclude`가 interrupt를 보면 `ApprovalRequested`를 내고 **`TurnFinished` 없이 return**한다. `stream(ApprovalDecision.APPROVED)`로 재개한다 |
| `src/heymoa/infrastructure/agent/builder.py` | `ROLES`가 orchestrator를 `answers`(즉시 스트리밍), provider를 `narrates`(버퍼 후 도구 확정 시 flush)로 정한다 |
| `src/heymoa/infrastructure/agent/stream/events.py` | `_flush` → `_started_events` 순서가 코드로 고정돼 있다. 핸드오프 도구는 사건으로 안 나간다 |
| `src/heymoa/infrastructure/config/prompts.yml` | 프리앰블 지시가 네 군데다. `chat/meeting`·`chat/note`의 "handoff 전에 … 먼저 알립니다"와 `providers/linear`·`providers/github`의 "첫 도구 호출 앞에서만 …" |
| `src/heymoa/infrastructure/config/profiles.yml` | provider effort가 `medium`, `max_steps: 6`, `max_failures: 2`. 프로필 셋 전부 `gpt-5.6-luna` |
| `src/heymoa/infrastructure/tools/linear/__init__.py` · `src/heymoa/infrastructure/tools/github.py` | 크리덴셜 키가 `"linear"`·`"github"`. 두 묶음 다 `kind="write"` 도구를 품고 있어 승인 게이트가 걸린다 |

**이미 되어 있어서 안 해도 되는 것**

- `tests/integration/test_chat_stream.py`가 `chatKind=shared`면 `meeting`이 걸리는지, 크리덴셜이 있으면 `handoff_*`가 바인딩되는지를 **가짜 모델로 무료·결정적으로** 이미 본다. 배선 단언을 유료 eval에 옮겨 적을 이유가 없다.
- `scripts/measure_chat_latency.py`가 타이밍을 다시 재지 않고 `TurnMetrics`가 낸 **로그 한 줄을 파싱해서** 모은다. 그 파싱을 `tests/unit/scripts/test_measure_chat_latency.py`가 무료로 검증한다. eval도 같은 길을 쓰면 두 벌 정의가 안 생긴다.
- `tests/unit/llmops/test_chat_rules.py`가 이미 eval 규칙을 과금 없이 검사하는 자리다.

**같이 깨지는 것**

`scripts/run_chatbot_eval.py`가 `TurnRun(**payload)`로 `asdict` 왕복을 하므로 `TurnRun`에
필드를 더하면 그쪽도 같이 바뀐다. `scripts/register_datasets.py`는 `chatbot/cases/`의 JSON만
데이터셋으로 올리므로 새 폴더에 케이스를 두면 등록에서 빠진다.

```mermaid
flowchart TD
    H["`harness.py` 의 `_run_turn`"] -->|chat_kind 를 안 넘긴다| M["`chat/meeting`<br/>0 케이스"]
    H -->|크리덴셜이 비어 있다| P["`providers/*`<br/>0 케이스"]
    C["`conftest.py` 의 캐시"] -->|성공만 담는다| X["한 케이스가<br/>최대 9번 과금"]
    style X fill:#fdd
    style M fill:#fdd
    style P fill:#fdd
```

## 확인 못 한 것 <!-- surveyor -->

- **`gpt-5.6-luna` 단가와 실제 요금.** 레포 어디에도 단가표가 없다. 호출 수로만 셌다
  (지금 42회 → 늘린 뒤 65~75회, 약 1.6~1.8배). Langfuse 조회는 네트워크 차단으로 못 했다.
- **APP-367 이관 뒤의 TTFT 분포.** 갖고 있는 숫자(`first_token_ms` p50 약 6초, 느린 턴
  1.4~11.2초)는 전부 luna 이관 **전** 데이터다.
- **provider effort를 medium→high로 올렸을 때 추론 토큰이 몇 배가 되는지.** 비례한다는
  것만 알고 배수를 안 쟀다. 그래서 상한값을 이 문서에 못 박지 않고 기준 회차에서 뽑는다.
- **LangGraph가 같은 노드의 `messages` 청크를 항상 그 노드의 `updates`보다 먼저 내보내는가.**
  실행 모델에서 추론했고 라이브러리 문서로 대조하지 않았다. 프리앰블 규칙이 여기 얹혀
  있어서 첫 구현 때 실측으로 확인한다.
- **`ApprovalRequested`가 provider 서브그래프에서 올라올 때 그 도구의 `ToolStarted`가 이미
  나갔는지.** `_conclude`의 주석은 최상위 snapshot에 보인다고 하지만 실행으로 확인하지 않았다.

## 하려는 것과 하지 않는 것 <!-- designer -->

**하려는 것**

1. 캐시가 실패도 담는다. 케이스당 실행 횟수를 1회로 고정한다.
2. 하네스가 `chat_kind`를 넘긴다. `chat/meeting` 케이스를 더한다.
3. provider handoff 케이스를 더한다. 승인 요청을 하네스가 다루고, 외부 HTTP는 대역으로 막는다.
4. 도구를 2회 이상 도는 케이스를 더한다.
5. 프리앰블 규칙을 순수 함수로 더한다. 대상은 **오케스트레이터 경로만**이다.
6. TTFT와 추론 토큰을 **런타임이 낸 로그 한 줄에서 읽는다**. eval이 따로 재지 않는다.
7. 프로필마다 케이스가 있는지를 무료로 지키는 검사를 둔다.
8. `-m eval`을 명시했는데 키가 없으면 조용히 건너뛰지 않고 실패한다.

**하지 않는 것**

| 안 하는 것 | 왜 |
|---|---|
| 배선 단언(프로필 해석·핸드오프 바인딩)을 eval에 넣기 | `tests/integration/test_chat_stream.py`가 무료·결정적으로 이미 본다. 유료 계층에 옮기면 값은 그대로고 비용만 는다 |
| TTFT 절대 예산을 게이트로 걸기 | 실측 분포가 1.4~11.2초로 이미 8배 벌어져 있다. 어디에 걸어도 회선으로 빨개지거나 아무것도 못 잡는다. APP-203이 같은 이유로 절대 시간을 상대 단언으로 바꾼 선례가 있다 |
| eval을 자동 게이트로 승격 | `docs/llmops/eval.md`가 CI에 안 넣기로 이미 정했다. Actions 과금이 이유다. 뒤집으려면 별도 결정이 필요하다 |
| `ChatCase.profile`을 `scope`로 이름 고치기 | `scripts/run_chatbot_eval.py`가 Langfuse 데이터셋 아이템을 같은 스키마로 읽는다. 이름을 갈면 이미 올라간 아이템이 안 읽히고 레포 롤백으로 안 돌아온다. `kind`만 optional로 더한다 |
| 응답 재생·N회 다수결 재현 장치 | eval은 정의상 비결정적이다. 재현은 규칙을 명제로 쓰는 것으로 얻고 장치를 만들지 않는다 |
| provider 케이스의 왕복 횟수 판정 | `max_steps: 6` 루프라 실행마다 다르다. 「끝내 목표에 닿았나」만 본다 |

## 설계 <!-- designer -->

```mermaid
flowchart TD
    subgraph 무료 ["무료·결정적 — `uv run pytest` 가 돌린다"]
        U1["단위: 캐시 · 로그 파싱 · 케이스 커버리지 · 규칙"]
        U2["통합: 배선 — `tests/integration/test_chat_stream.py` 에 이미 있다"]
    end
    subgraph 유료 ["유료 — `-m eval` 을 명시할 때만"]
        E1["케이스 JSON: meeting · provider · 도구 2회"]
        E2["규칙: `tests/evaluation/chatbot/rules.py`"]
    end
    R["런타임이 낸 지표 로그 한 줄"] -->|파싱해서 읽는다| E2
    R -->|같은 파싱을 검증한다| U1
    E1 --> H["`harness.py`: chat_kind · 승인 · 외부 대역"]
    H --> E2
    style R fill:#dfd
```

**① 비용 구조부터 막는다.** 캐시 memo를 fixture 밖의 순수 함수로 빼고 `(결과, 예외)`를
담는다. 재호출은 같은 예외를 다시 올린다. `conftest.py`에 두지 않는 이유는 unit에서
import할 때 `LangGraphAnalyzer`와 하네스가 통째로 딸려 오기 때문이다.

**② 하네스가 `chat_kind`를 넘긴다.** `ChatCase`에 `kind`를 optional로 더한다(기본
`personal`). `profile` 필드는 안 건드린다 — Langfuse 아이템 호환이 걸려 있다. `_run_turn`이
그 값을 `ChatTurn(chat_kind=...)`로 넘긴다. **프로필이 맞게 걸렸는지는 eval이 아니라 unit이
본다** — `load_chat_policy().select(turn).key`가 순수 함수라 모델 없이 대조된다.

**③ provider 케이스가 끝까지 돈다.** 셋을 같이 넣어야 성립한다.

| 무엇 | 어떻게 |
|---|---|
| 핸드오프가 모델에게 보이게 | 케이스가 연동 목록을 적으면 하네스가 `ToolCredentials`에 가짜 토큰을 넣는다 |
| 진짜 API로 안 나가게 | `ToolDeps`의 `external`을 대역 transport로 갈아끼운다. **대역이 모르는 요청을 받으면 예외를 낸다.** 조용한 기본 응답을 주면 "빈 결과 성공"과 실패가 안 갈린다 |
| 승인에서 안 멈추게 | 이벤트 루프가 `ApprovalRequested`를 잡고, 케이스가 승인을 허용하면 재개한다. 허용 안 했으면 그 사실을 결과에 남겨 규칙이 본다 |

판정은 `ToolStarted`가 아니라 **`ToolFinished`의 status**로 본다. 시작만 보면 승인 앞에서
멈춘 호출도 "불렀다"로 통과한다.

**④ 시간과 토큰은 런타임이 낸 것을 읽는다.** `scripts/measure_chat_latency.py`가 쓰는 방식
그대로, 로깅 핸들러를 붙여 지표 한 줄을 받는다. `first_token_ms`·`reasoning_tokens`·`tools`가
거기 있다. 정의가 한 벌이고 application 포트를 안 넓힌다.

**⑤ effort 회귀는 추론 토큰으로 잡는다.** 절대 시간은 회선으로 흔들리지만 추론 토큰은 안
흔들린다. provider effort를 `high`로 올리면 이 값이 오른다. 상한은 기준 회차에서 뽑는다.

**⑥ 프리앰블 규칙은 오케스트레이터 경로만 본다.** orchestrator는 `answers`라 텍스트가 즉시
흘러서, 프리앰블을 지우면 첫 텍스트가 도구 뒤 최종 답으로 밀린다. 그래서 인덱스 비교가
실제로 빨개진다. provider는 `_flush`가 순서를 코드로 고정해서 같은 규칙이 공허하다.
**그 사실을 성공 기준에 적고 규칙 대상에서 뺀다.**

**⑦ 영역 선택은 폴더로 한다.** 새 마커를 안 만든다. `tests/conftest.py`가 경로 부품 전체를
보므로 하위 폴더도 `eval` 마커가 자동으로 붙고, `tests/unit/rules/test_markers.py`는
`tests/` 바로 아래만 세서 안 깨진다. 새 마커를 만들면 `-m <새마커>`가 `addopts`의
`not eval`을 통째로 대체해서, 과금을 막는 유일한 방어선을 우회하는 사용법이 생긴다.

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| 하네스가 `perf_counter()`로 TTFT를 직접 잰다 | 런타임을 안 건드린다 | 정의가 두 벌이 된다. 런타임은 첫 **비공백** 델타를 세는데 하네스는 안 그렇고, provider 프리앰블은 버퍼링된 시각이라 모델 지연으로 잘못 읽힌다. `scripts/measure_chat_latency.py`가 같은 이유로 이미 금지해 두었다 |
| `TurnMetrics`를 `AgentSession` 포트로 노출한다 | eval이 값을 직접 읽는다 | application 포트를 테스트 편의로 넓히는 것이다. 로그 한 줄로 같은 값을 얻어서 값이 안 남는다 |
| 영역마다 pytest 마커를 새로 만든다 | 폴더를 가로질러 고를 수 있다 | `-m <새마커>`가 `addopts`의 `not eval`을 대체한다. 과금을 막는 유일한 줄을 우회하는 사용법을 만드는 셈이다. 지금 요구는 영역별이라 폴더로 충분하다 |
| provider 케이스를 `tests/evaluation/` 아래 새 폴더에 판다 | 영역이 폴더로 딱 갈린다 | loading·평가 스크립트·데이터셋 등록이 한 벌씩 더 생긴다. provider 턴은 결국 챗봇 턴이라 같은 케이스 스키마로 읽힌다 |
| provider 케이스를 읽기 전용 작업만으로 짠다 | 승인 처리를 안 만들어도 된다 | 모델이 쓰기 도구를 고르는 것을 막을 방법이 없다. 고르면 턴이 답 없이 끝나는데 지금 하네스는 그걸 초록으로 본다. 승인 처리는 어차피 필요하다 |
| effort 회귀를 응답 지연으로 잡는다 | 사용자 체감과 같다 | 이슈가 절대 시간 문턱을 금지했고 실측 분포가 8배로 벌어져 있다 |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| 캐시 memo (순수 함수) | 단위 | 대역. 호출 카운터를 든 fake로 성공·실패 양쪽에서 호출이 1회인지 본다. 모델을 안 부른다 |
| 지표 로그 파싱 (순수 함수) | 단위 | 대역. 로그 문자열을 손으로 만들어 넣는다. `tests/unit/scripts/test_measure_chat_latency.py`와 같은 모양 |
| 프로필 해석 · 케이스 커버리지 | 단위 | 대역. `load_chat_policy().select(turn)`이 순수 함수라 모델이 필요 없다 |
| 판정 규칙 (순수 함수) | 단위 | 대역. 턴 결과를 손으로 만들어 넣는다. `tests/unit/llmops/test_chat_rules.py`가 선례다 |
| 배선 (프로필·핸드오프 바인딩) | 통합 | 대역 모델. **이미 `tests/integration/test_chat_stream.py`에 있다. 새로 안 짠다** |
| 프롬프트 행동 (프리앰블·도구 선택·근거 인용) | eval | 실물 모델 + 대역 서버·검색·provider API. 가짜 모델로는 못 재는 것만 남긴다 |

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | 성공하는 maker로 memo를 9번 부른다 | maker 호출이 1회다 | 정상 |
| 2 | 예외를 내는 maker로 memo를 9번 부른다 | maker 호출이 **1회**이고 9번 다 같은 예외가 올라온다 | 실패 |
| 3 | 1턴이 성공한 뒤 2턴에서 예외가 나는 케이스를 두 소비자가 부른다 | 두 번째 소비자가 1턴을 다시 안 돈다 | 경계 |
| 4 | `kind`가 shared이고 scope가 note인 케이스로 턴을 만든다 | 해석된 프로필 이름이 `meeting`이다 | 정상 |
| 5 | `kind`를 안 적은 기존 케이스 JSON | 지금과 똑같이 personal로 돌고 프로필이 `note`다 | 경계 |
| 6 | `profiles.yml`의 프로필·provider 여섯 자리 | 자리마다 케이스가 1건 이상이다 | 정상 |
| 7 | `profiles.yml`에 자리를 하나 더하고 케이스를 안 만든다 | 그 이름을 대며 빨개진다 | 실패 |
| 8 | 대역이 모르는 provider 요청이 온다 | 조용한 기본 응답을 주지 않고 그 케이스가 실패한다 | 실패 |
| 9 | 승인 요청이 온 턴 | 케이스가 승인을 허용했으면 재개해 `ToolFinished`까지 가고, 안 했으면 승인 대기로 남아 규칙이 빨개진다 | 경계 |
| 10 | `first_token_ms=없음`이 담긴 지표 로그 줄 | 0으로 안 세고 측정 없음으로 읽는다 | 경계 |
| 11 | 지표 로그가 한 줄도 안 온 턴 | TTFT·추론 토큰 규칙이 해당 없음을 내고 통과로 위조하지 않는다 | 실패 |
| 12 | 도구를 부른 오케스트레이터 턴 | 첫 텍스트의 인덱스가 첫 도구 시작보다 앞이다 | 정상 |
| 13 | 도구를 안 부른 턴 | 프리앰블 규칙이 해당 없음을 낸다 | 경계 |
| 14 | provider 안에서만 도구를 부른 턴 | 프리앰블 규칙이 해당 없음을 낸다 (대상 밖) | 경계 |
| 15 | `LLM_API_KEY`를 비우고 `-m eval`을 명시해 돌린다 | 조용히 건너뛰지 않고 실패한다 | 실패 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | 안 바뀐다. 테스트 계층과 그 하네스만 건드린다. SSE 이벤트 종류도 안 는다 |
| 관측 (Langfuse · 로그) | 턴 결과에 필드가 늘면 `scripts/run_chatbot_eval.py`의 `asdict` 왕복과 Langfuse 데이터셋 아이템이 같이 바뀐다. `kind`를 optional로만 더해서 **기존 아이템은 그대로 읽힌다**. 새 케이스를 더한 뒤 `scripts/register_datasets.py`를 한 번 돌려야 데이터셋이 맞는다 |
| 비용 (토큰 · 과금되는 실행) | 케이스가 5건 늘어 모델 호출이 42회 → 65~75회(약 1.6~1.8배). 대신 실패 케이스의 9배 재과금이 사라져서 한 번이라도 실패하는 회차에서는 지금보다 싸진다. 상한값을 뽑는 기준 회차 1회는 의도적으로 태운다 |
| 시크릿 (`toolCredentials` 경로) | provider 케이스가 가짜 토큰을 `ToolCredentials`로 넣는다. **runtime context로만 흐르는 지금 경로를 그대로 쓴다.** 케이스 JSON에는 토큰을 안 적고 하네스가 상수로 만든다. 외부 HTTP는 대역이 막아서 진짜 API로 안 나간다 |

## 되돌리는 조건 <!-- designer -->

- **추론 토큰 상한이 프롬프트를 안 고쳤는데 두 회차 빨개지면** 그 단언을 내린다. 모델이
  바뀔 때 값이 통째로 이동할 수 있고, 그때는 회귀가 아니라 기준선이 낡은 것이다.
- **프리앰블 규칙이 프리앰블 문장을 지운 회차에서도 초록이면** 이벤트 순서 가정이 틀린
  것이므로 규칙을 지우고 「그 도구 호출을 낸 AIMessage에 본문이 있었나」로 다시 짠다.
  그 확인은 첫 구현에서 실측으로 한다.
- **실패를 캐시한 것이 일시적 네트워크 오류를 세션 전체에 못 박아서** 재실행이 잦아지면
  캐시 대상을 우리 코드의 예외로 좁힌다. 지금은 구분 기준이 없어서 전부 담는다.
- **provider 케이스가 대역을 고쳐도 회차마다 판정이 갈리면** 그 케이스를 게이트에서 빼고
  Langfuse 스코어로만 남긴다. `max_steps` 루프가 원인이면 케이스로는 못 고친다.

## 성공 기준 <!-- designer -->

- [ ] 캐시가 실패도 담아서 성공이든 실패든 케이스당 실행이 1회다 — `uv run pytest tests/unit/llmops -m "not eval"`
- [ ] 여섯 자리 전부에 케이스가 1건 이상이고, 자리를 늘리고 케이스를 안 만들면 그 이름을 대며 빨개진다 — `uv run pytest tests/unit/llmops -m "not eval"`
- [ ] shared 케이스가 `meeting`으로 해석되고, `kind`를 안 적은 기존 케이스는 지금과 같이 돈다 — `uv run pytest tests/unit/llmops -m "not eval"`
- [ ] 지표 로그에서 첫 토큰 시각과 추론 토큰을 읽고, 값이 없거나 줄이 아예 없을 때 통과로 위조하지 않는다 — `uv run pytest tests/unit/llmops -m "not eval"`
- [ ] 규칙이 전부 순수 함수이고 목록에 등록돼 있어 Langfuse 평가자와 pytest가 같은 것을 쓴다 — `uv run pytest tests/unit/llmops -m "not eval"`
- [ ] 한 영역만 골라 돌릴 수 있고 그때 다른 영역이 수집조차 안 된다 — `uv run pytest tests/evaluation/chatbot -m eval --collect-only -q`
- [ ] `-m eval`을 명시했는데 키가 없으면 조용히 초록이 되지 않는다 — `LLM_API_KEY= uv run pytest -m eval`이 0이 아닌 코드로 끝난다
- [ ] 검사 넷이 통과한다 — `harness/current/bin/wf checks`
- [ ] provider 케이스가 승인 게이트를 지나 도구 완료까지 가고 도구를 2회 이상 돈다 — `uv run pytest tests/evaluation/chatbot -m eval -k provider` (과금됨. 기준 회차 1회)
- [ ] provider effort를 `high`로 올리면 추론 토큰 상한에 걸려 빨개진다 — effort를 고친 뒤 `uv run pytest tests/evaluation/chatbot -m eval -k provider` (과금됨)
- [ ] `chat/*` 프롬프트에서 프리앰블 지시 한 줄을 지우면 빨개진다. **`providers/*`의 프리앰블은 이 규칙이 안 잡는다** — `uv run pytest tests/evaluation/chatbot -m eval -k tool` (과금됨)
- [ ] 같은 커밋을 두 번 돌려 같은 판정 — **불가**. eval은 정의상 비결정적이라 명령으로 못 가린다. 대신 「규칙이 문장 표현이 아니라 명제만 본다」를 `uv run pytest tests/unit/llmops -m "not eval"`로 가린다
