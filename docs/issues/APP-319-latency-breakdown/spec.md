# 채팅 턴 지연 60~135초의 원인 분리

**종류**: 구현

한 턴이 60~135초 걸리는데 어느 층이 먹는지 안 갈린다. 도구를 안 쓴 턴에서
`first_token_ms=8359 total_ms=9514 tools=0`이 나왔고 전송 버퍼링은 아니라는 것까지만 안다.
지금 계측은 stage 셋(`context_fetch`·`assemble`·`model`)뿐이고 전부 **턴 전체 누적**이라,
"첫 토큰까지 무엇이 얼마나 먹었나"를 뺄셈으로 구하면 미계측 시간이 전부 모델 칸에 앉는다.

## 지금 어떻게 생겼나 <!-- surveyor -->

| 파일 | 지금 무엇을 하나 | 건드리면 같이 깨지는 것 |
|---|---|---|
| `src/heymoa/infrastructure/observability/metrics.py` | `TurnMetrics`. `stage(name)`이 구간을 **누적**하고, `mark_output()`이 첫 텍스트 델타 시각을 한 번만 잡고, `_emit()`이 `first_token_ms total_ms <stage>_ms prefill_tokens cache_read_tokens events tools outcome` 한 줄을 낸다. `_score()`가 Langfuse에 `total_seconds`·`ttft_seconds`·`tool_roundtrips`·`cache_hit_ratio`를 붙인다 | `tests/unit/infrastructure/observability/test_metrics.py`, `tests/integration/test_chat_metrics.py`가 로그 한 줄의 모양을 본다 |
| `src/heymoa/infrastructure/agent/runner.py` | `measure(CHAT, turn.chat_id, callbacks)`가 **세션 수명 전체**를 감싼다. 승인 대기도 이 안에 들어간다 (`session()` docstring). 그 앞뒤의 DB 세션 열기·그래프 컴파일은 어느 stage에도 안 들어간다 | 계측 수명을 바꾸면 승인 턴의 `total_ms` 뜻이 바뀐다 |
| `src/heymoa/infrastructure/agent/orchestrator/model.py` | 오케스트레이터 모델 노드. `stage(CONTEXT_FETCH)`(프롬프트 resolve + retriever.block을 `gather`) → `stage(ASSEMBLE)`(bind_tools + history fold) → `stage(MODEL)`(`call_linked` → `ainvoke`) | stage 이름을 바꾸면 로그 필드 이름이 바뀐다 |
| `src/heymoa/infrastructure/agent/providers/nodes/model.py` | provider 서브그래프의 모델 노드. 같은 세 stage를 **같은 `TurnMetrics`에 이어서 누적**한다 | 도구 턴에서 stage 값이 여러 호출의 합이 된다 |
| `src/heymoa/infrastructure/agent/providers/nodes/tools.py` | `execute_allowed`가 허용 판정 넷을 본 뒤 `execute(request)`로 도구를 돈다. **stage가 없다** | 승인 게이트가 이 함수 안에 있어서 감쌀 자리를 잘못 잡으면 거절 경로가 도구 시간으로 잡힌다 |
| `src/heymoa/infrastructure/agent/branches/direct_tools.py` | 오케스트레이터 직결 도구(`notes.read`·`transcripts.search`)의 실행 자리. 여기도 stage가 없다 | 가장 흔한 도구 턴이 이 경로다. 한 곳만 계측하면 나머지가 0으로 남는다 |
| `src/heymoa/infrastructure/agent/session.py` | `astream(stream_mode=[messages, updates], subgraphs=True)`를 돌리고 `_counted()`에서 첫 델타에 `mark_output()`. `_conclude()`가 `aget_state()`로 DB를 한 번 더 읽는다. `_config()`는 `configurable`에 `thread_id`만 넣는다 | 첫 토큰 시각의 정의가 여기 있다 |
| `src/heymoa/infrastructure/llm/models.py` | `ChatLiteLLM(model_kwargs={"reasoning_effort": ...}, streaming=True, stream_options={"include_usage": True}, request_timeout=120)` | provider가 gpt-5 계열이 아니면 effort 값이 그대로 내려가 깨진다 |
| `src/heymoa/application/policies/nodes.py` | `Effort`는 `low`·`medium`·`high` **셋뿐**이다. 채팅 profile은 전부 `low`라 **지금은 더 낮출 값이 없다** | enum을 늘리면 `profiles.yml` 검증과 eval이 같이 걸린다 |
| `src/heymoa/infrastructure/config/profiles.yml` | meeting=gpt-5/low/whole_note, note=gpt-5-mini/low/whole_note, workspace=gpt-5/low/note_index. provider는 gpt-5/medium | 측정 축이 여기 값이다 |
| `src/heymoa/infrastructure/agent/context/retrievers/whole_note.py` | 노트 전문을 **상한 없이** 근거 블록에 넣는다. 그 블록은 `caching.py`의 프리필 접두사 안, 이력 앞에 온다 | 전사 길이 축이 `context_fetch`와 프리필 둘 다에 걸린다 |
| `tests/evaluation/chatbot/test_quality.py` | 채팅 골든셋 6케이스를 `profiles.yml` 그대로 읽어 실제 그래프로 돌린다. 근거 언급을 판정한다 | effort를 바꾸면 이 eval이 바뀐 effort로 채점한다. **품질 비교 장치가 이미 있다** |
| `scripts/run_analysis_eval.py` | 과금되는 수동 실행 스크립트의 선례. `tests.evaluation`을 import해 쓴다 | 측정 스크립트가 따를 모양 |

```mermaid
flowchart LR
    A[세션 열기·그래프 진입<br/>checkpoint 로드] --> B[`context_fetch`]
    B --> C[`assemble`]
    C --> D[`model` = ainvoke 전체]
    D --> E[도구 실행]
    E --> F[승인 대기·checkpoint 저장·`aget_state`]
    A -.-> N1
    D -.-> N2
    E -.-> N1
    F -.-> N1
    N1[안 재는 구간]
    N2[누적이라 첫 토큰 시점을 못 집는다]
```

## 확인 못 한 것 <!-- surveyor -->

- **60~135초 턴의 실체.** 손에 있는 표본은 9.5초 한 줄뿐이다. 그 범위가 승인 대기인지,
  도구 왕복인지, `request_timeout=120` 타임아웃과 재시도인지 확인 못 했다. Langfuse에 쌓인
  `ttft_seconds`·`total_seconds` 분포를 아직 안 봤다
- **checkpoint 왕복과 그래프 컴파일이 잔차에서 차지하는 크기.** 계측이 없어서 추정뿐이다.
  `docs/decisions/2026-07-28-checkpoint-connection-stability.md`가 여기에 붙을 수 있다
- **LiteLLM 재시도 설정.** `request_timeout=120` 옆에 재시도가 몇 번인지 안 봤다
- **문제의 8.3초 턴의 대화 이력 길이.** `run_key`가 `chat_id`라 로그 한 줄로는 몇 번째 턴인지 모른다
- **OpenAI 프롬프트 캐시의 정확한 TTL.** 접두사 1024토큰·수 분 evict은 추정이다
- `tests/evaluation/chatbot/test_generation_quality.py`는 파일 자신이 "초록을 본 적이 없다"고
  적어 두었다. 임계값이 잠정이라 게이트로 못 쓴다

## 하려는 것과 하지 않는 것 <!-- designer -->

**한다**

1. 운영에 이미 쌓인 분포에서 느린 턴 표본을 먼저 확보한다. 그 줄의 `tools`·`events`·`outcome`이
   축을 정한다 (스크립트보다 먼저 한다)
2. 첫 토큰까지의 구간을 **뺄셈이 아니라 계측으로** 가른다. `entry_ms`(첫 stage 전),
   첫 토큰 시점의 stage 스냅샷, `ttft_model_ms`, `tool_ms`, `residual_ms`를 로그 한 줄에 낸다
3. `Effort`에 `minimal`을 더해 effort 축을 실행 가능하게 만든다 (지금은 아래가 없다)
4. 출력·추론 토큰을 `record_usage`가 세게 한다. "왜 빨라졌나"를 설명할 근거가 지금 없다
5. 수동 측정 스크립트 하나로 축을 흔들고, 결과를 이슈 폴더의 findings.md에 층별 표와
   트레이드오프 표로 남긴다. 품질은 기존 채팅 골든셋(`tests/evaluation/chatbot/test_quality.py`)을
   effort별로 한 번씩 돌려 붙인다

**안 한다**

- **`profiles.yml`의 운영 기본값을 바꾸지 않는다.** 이 이슈는 표까지다. 바꾸는 것은 ADR 한 장과
  함께 후속 이슈에서 한다 (되돌리는 조건이 있어야 하는 결정이다)
- **승인 대기를 따로 세는 stage를 안 만든다.** `residual_ms`가 그것을 드러내는 것까지만 한다.
  잔차가 승인 대기로 확인되면 그때 이슈를 판다
- **채팅 골든셋을 새로 만들지 않는다.** 6케이스가 이미 있다
- **`test_generation_quality.py`(ragas)를 게이트로 안 쓴다.** 참고 수치로만 표에 적는다
- provider(linear·github) 노드의 effort는 안 건드린다. 문제의 턴이 `tools=0`이다

## 설계 <!-- designer -->

```mermaid
flowchart LR
    subgraph 계측["로그 한 줄이 내는 층"]
        A[`entry_ms`<br/>세션·그래프 진입] --> B[`context_fetch_ms`]
        B --> C[`assemble_ms`]
        C --> D[`ttft_model_ms`<br/>첫 토큰까지 남은 시간]
        D --> E[`model_ms` 나머지 생성]
        E --> F[`tool_ms`]
        F --> G[`residual_ms`<br/>승인 대기·저장·종료]
    end
    D -.첫 토큰.-> T[first_token_ms]
```

**핵심은 스냅샷 하나다.** `mark_output()`이 처음 불릴 때 그 시점의 `stages`를 통째로 복사해
얼린다. 그러면 첫 토큰까지의 층은 누적값이 아니라 그 시점 값으로 계산되고, 도구 루프가 뒤에서
`context_fetch`를 더 쌓아도 값이 안 흔들린다.

| 새 필드 | 어떻게 구하나 | 무엇을 담나 |
|---|---|---|
| `entry_ms` | `stage()`가 **처음** 시작할 때 `start - started`를 한 번 기록 | DB 세션 열기, 그래프 컴파일, checkpoint 로드, 그래프 진입 |
| `ttft_<stage>_ms` | 첫 토큰 시점 스냅샷 | 첫 토큰까지의 조립·조회 |
| `ttft_model_ms` | `first_token − entry − 스냅샷 합` | 모델이 첫 토큰을 내기까지. 노드 사이 오버헤드가 여기 섞인다는 것을 이름과 docstring에 적는다 |
| `tool_ms` | `stage(TOOL)`을 두 실행 자리에 감싼다 | 도구 실행. `execute(request)` **한 줄만** 감싼다. 거절 경로의 프롬프트 조회가 섞이면 안 된다 |
| `residual_ms` | `total − (entry + 모든 stage 합)` | 승인 대기, checkpoint 저장, `aget_state`. **이것을 도구 시간이라고 부르지 않는다** |
| `reasoning_tokens` | `usage.output_token_details.reasoning` 누적 | effort를 낮췄을 때 무엇이 줄었는지의 근거 |

`stage(TOOL)`을 넣는 자리는 둘이다. `src/heymoa/infrastructure/agent/providers/nodes/tools.py`의
`execute_allowed`와 `src/heymoa/infrastructure/agent/branches/direct_tools.py`다. 한 곳만 넣으면
가장 흔한 턴(직결 도구)이 0으로 남는다.

측정 스크립트(새 파일 scripts/measure_chat_latency.py)는 **타이밍을 다시 재지 않는다.** 축을
흔들고 위 로그 한 줄을 모으는 러너다. 축은 OFAT(한 번에 하나)로 흔든다.

| 축 | 값 | 회차 |
|---|---|---|
| effort | `minimal` vs `low` | 10 (결정을 가르는 축) |
| 모델 | gpt-5 vs gpt-5-mini | 3 |
| 전사 길이 | 짧음·중간·긺 | 3 |

캐시가 결과를 만들지 않게 하는 규칙 넷이다. cold와 warm을 **열로 나눠** 적는다. cold는 근거
블록 **맨 앞**에 유니크한 한 줄을 넣어 만든다. 축은 블록이 아니라 섞어서(interleave) 돈다.
행마다 `prefill_tokens`·`cache_read_tokens`를 같이 적고, cold 행에 `cache_read > 0`이면 그 행을
버린다. 표에는 평균이 아니라 중앙값과 최소·최대를 적는다.

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| 코드를 안 고치고 뺄셈만 (`first_token − context_fetch − assemble`) | 오늘 바로 할 수 있다 | stage는 턴 전체 **누적**이고 `first_output`은 **시점**이라 차원이 다르다. 도구 턴에서는 음수가 나고, 단발 턴에서도 세션 열기·checkpoint 로드가 전부 "모델" 칸에 앉는다. 결론이 관측이 아니라 수식으로 정해진다 |
| Langfuse trace의 span 길이로 층을 가른다 | 코드 무변경 | 노드 **안**의 조회·조립은 span으로 안 갈린다. 콜백이 만드는 span은 LLM 호출 단위다. 트레이싱을 끈 환경에서는 아무것도 안 남는다 |
| pytest-benchmark 같은 벤치 하네스를 따로 세운다 | 반복·통계를 도구가 해 준다 | 프로덕션 계측이 안 늘어서 이슈가 끝난 뒤 회귀가 안 보인다. 대역 모델로 재면 재는 대상이 없다 |
| 기본값(effort·모델)을 먼저 내리고 운영에서 관측한다 | 가장 싸다 | 품질 변화를 재는 자가 없다. 이슈의 「조심할 것」이 정확히 이것을 막는다 |
| 승인 대기 stage를 이번에 같이 만든다 | 60~135초의 정체가 바로 갈린다 | `residual_ms`가 그것을 이미 드러낸다. 잔차가 크다는 것을 보이기 전에 `GraphSession`에 상태를 하나 더 두지 않는다 |
| Langfuse dataset을 새로 만들어 품질을 잰다 | 점수가 남는다 | 채팅 골든셋 6케이스가 `tests/evaluation/chatbot/`에 이미 있고 `profiles.yml`을 그대로 읽어 돈다. effort만 바꿔 두 번 돌리면 끝이다 |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| observability (`metrics.py`) | 단위 (`tests/unit/infrastructure/observability/test_metrics.py`) | 대역. `perf_counter`를 안 흔들고 stage를 직접 불러 필드 계산만 본다 |
| agent 노드 (`tools.py`·`direct_tools.py`) | 통합 (`tests/integration/test_chat_metrics.py`) | 대역 모델. 도구를 도는 턴에서 `tool_ms`가 나오는지 |
| 스트림 (`session.py`) | 통합 (`tests/integration/test_chat_stream_timing.py`) | 실물 uvicorn + 대역 모델. 첫 토큰이 노드 종료 전에 온다는 기존 판정을 그대로 쓴다 |
| 실측 (모델·요금) | 수동 스크립트 + `uv run pytest -m "eval and not integration"` | 실물 API. 과금돼서 CI에 안 넣는다 |
| 품질 | `tests/evaluation/chatbot/test_quality.py`를 effort별 1회 | 실물. ragas(`test_generation_quality.py`)는 참고 수치로만 |

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | 모델 호출 한 번인 턴 (`entry` → `context_fetch` → `assemble` → 첫 델타 → 종료) | 로그 한 줄에 `entry_ms`·`ttft_context_fetch_ms`·`ttft_assemble_ms`·`ttft_model_ms`가 다 있고, 넷의 합이 `first_token_ms`와 1ms 안에서 같다 | 정상 |
| 2 | 첫 토큰 뒤에 `context_fetch`가 한 번 더 누적되는 턴 (도구 왕복) | `ttft_context_fetch_ms`는 첫 토큰 시점 값 그대로이고, `context_fetch_ms`(누적)만 커진다 | 경계 |
| 3 | 텍스트 델타가 한 번도 없는 턴 (`mark_output` 미호출) | `first_token_ms=없음`이고 `ttft_*` 필드를 **아예 안 낸다**. 0으로 내지 않는다 | 경계 |
| 4 | 도구를 두 번 도는 턴 | `tool_ms`가 두 실행의 합이고, 도구가 없는 턴에서는 `tool_ms` 필드가 안 나온다 | 경계 |
| 5 | 도구 실행이 예외를 올리는 턴 | 예외는 그대로 위로 올라가고 `tool_ms`에 그 구간이 남는다 (`stage()`의 `finally`) | 실패 |
| 6 | 승인 판정에서 거절돼 `execute`까지 안 간 도구 호출 | `tool_ms`가 안 늘어난다. 거절 문구 프롬프트 조회가 도구 시간으로 안 잡힌다 | 실패 |
| 7 | `usage`에 `output_token_details`가 없거나 dict가 아닌 provider 응답 | `reasoning_tokens`가 0으로 남고 예외가 안 난다 | 실패 |
| 8 | 계측 자체가 터진 턴 (`_emit`이 예외) | 스트림은 정상으로 끝난다 (기존 `test_관측이_터져도_스트림은_정상으로_끝난다`가 계속 초록) | 실패 |
| 9 | 측정 스크립트가 cold라고 적은 행에 `cache_read_tokens > 0` | 그 행을 결과에서 버리고 몇 행을 버렸는지 stderr에 적는다 | 실패 |
| 10 | 측정 스크립트가 `minimal`을 안 받는 모델 조합을 돌린다 | LiteLLM의 `UnsupportedParamsError`를 그 셀의 실패로 기록하고 남은 셀은 계속 돈다 | 실패 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | 안 바뀐다. SSE 이벤트도 응답 스키마도 안 건드린다. 계측 로그만 늘어난다 |
| 관측 (Langfuse · 로그) | 로그 한 줄에 필드가 여섯 는다. `_stage_fields()`가 딕셔너리를 순회하므로 `TOOL` 상수를 더하면 자동으로 따라온다. Langfuse 점수는 이번에 안 늘린다 (`ttft_seconds`가 이미 있다) |
| 비용 (토큰 · 과금되는 실행) | 수동 측정 1회 약 $1~2 규모(추정, 모델 호출 50~70회). 품질 eval은 6케이스 × effort 2 = 2회 실행. `autonomous-run.md`의 "과금이 큰 실행은 한 번만"은 LLM-judge가 붙는 eval에 걸리고, 측정 스크립트는 그보다 한 자릿수 싸서 회차를 위 표대로 돈다 |
| 시크릿 (`toolCredentials` 경로) | 안 건드린다. `session.py`의 `_config()`가 `configurable`에 `thread_id`만 넣고 크리덴셜은 runtime `context=`로만 흐른다. 이번 변경은 stage 이름과 시각만 다뤄서 checkpoint에 새로 영속되는 값이 없다 |

## 되돌리는 조건 <!-- designer -->

- **`residual_ms`나 `entry_ms`가 느린 턴 시간의 절반을 넘으면** effort·전사 길이 축을 버린다.
  그 경우 이 이슈의 결론은 "축이 틀렸다"이고, 승인 대기 또는 checkpoint 왕복으로 후속 이슈를 판다
- **`minimal`이 `tests/evaluation/chatbot/test_quality.py`를 깨면** effort를 낮추자는 결론을 안 낸다.
  enum 값은 남기되 `profiles.yml`은 `low`로 둔다
- **로그 한 줄이 너무 길어져 읽기 어려우면**(필드 20개 초과) `ttft_*`를 Langfuse 점수로 옮기고
  로그에서 뺀다
- **60~135초 표본을 끝내 못 구하면** 이 이슈의 성공 기준을 8초 턴으로 좁히고, 60~135초는
  별도 이슈로 남긴다. 그 사실을 findings.md 맨 위에 적는다

## 성공 기준 <!-- designer -->

- [ ] 층 필드가 로그 한 줄에 나오고 합이 맞는다 — `uv run pytest tests/unit/infrastructure/observability/test_metrics.py -m "not eval" -q`
- [ ] 도구 턴에서 `tool_ms`가 나오고 거절 턴에서는 안 나온다 — `uv run pytest tests/integration/test_chat_metrics.py -m "not eval" -q`
- [ ] `Effort.MINIMAL`이 정책 검증을 통과한다 — `uv run pytest tests/unit -m "not eval" -q`
- [ ] 검사 넷이 통과한다 — `harness/current/bin/wf checks`
- [ ] 8초가 어디서 나오는지 층별 숫자가 적혀 있다 — `rg -q 'entry_ms|ttft_model_ms|residual_ms' docs/issues/APP-319-latency-breakdown/findings.md`
- [ ] 무엇을 얼마나 낮추면 몇 초 줄고 무엇을 잃는지가 표로 있다 — `rg -q '^\|.*(잃는|품질)' docs/issues/APP-319-latency-breakdown/findings.md`
- [ ] 모든 측정 행에 캐시 상태가 붙어 있다 — `rg -q 'cache_read' docs/issues/APP-319-latency-breakdown/findings.md`
- [ ] 실측 숫자가 맞는지는 **판정 불가**. 실물 API 호출이라 재현이 확률적이고, 값이 아니라 절차(회차·cold/warm 분리·잔차 병기)만 검사할 수 있다
