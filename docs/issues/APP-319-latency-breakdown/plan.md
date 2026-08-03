# 채팅 턴 지연 60~135초의 원인 분리 — 구현 계획

## 순서 <!-- designer -->

```mermaid
flowchart LR
    T1[1 느린 턴 표본 확보] --> T2[2 층 계측]
    T2 --> T3[3 도구 구간]
    T2 --> T4[4 추론 토큰]
    T3 --> T5[5 effort minimal]
    T4 --> T5
    T5 --> T6[6 측정 스크립트]
    T6 --> T7[7 findings 정리]
```

1이 먼저인 이유는 하나다. 표본이 승인 대기나 타임아웃이면 축(effort·전사 길이)이 통째로
틀린 축이라 2~7의 모양이 바뀐다. 3과 4는 서로 안 기댄다. 5는 2·3·4가 로그에 나온 뒤라야
"무엇이 줄었나"를 볼 수 있어서 뒤에 둔다.

## 태스크 <!-- designer -->

### 1. 느린 턴 표본 확보

- **고칠 것**: 없음 (조회만). 결과는 docs/issues/APP-319-latency-breakdown/findings.md 맨 위에 적는다
- **무엇을**: Langfuse의 `total_seconds`·`ttft_seconds` 분포에서 상위 턴을 고르고, 같은 `run_key`의
  로그 줄에서 `tools`·`events`·`outcome`·`cache_read_tokens`를 그대로 옮겨 적는다. 표본이 승인
  턴이거나 `outcome=aborted`이면 spec 「되돌리는 조건」의 첫 줄을 발동시키고 그 사실을 먼저 적는다
- **덮는 케이스**: 없음 (조사)
- **검증**: `rg -q '60|135' docs/issues/APP-319-latency-breakdown/findings.md` 로 느린 턴 표본 절이
  있는지 본다. 표본을 못 구했으면 "못 구했다"와 이유가 그 자리에 있어야 한다

### 2. 첫 토큰까지의 층 계측

- **고칠 것**: `src/heymoa/infrastructure/observability/metrics.py`,
  `tests/unit/infrastructure/observability/test_metrics.py`
- **무엇을**: `stage()`가 처음 시작할 때 `entry`를 한 번 기록한다. `mark_output()`이 그 시점의
  `stages`를 복사해 얼린다. `_emit()`이 `entry_ms`·`ttft_<stage>_ms`·`ttft_model_ms`·`residual_ms`를
  더 낸다. 첫 토큰이 없으면 `ttft_*`를 아예 안 낸다
- **덮는 케이스**: spec 「테스트 케이스」의 1, 2, 3, 8
- **검증**: `uv run pytest tests/unit/infrastructure/observability/test_metrics.py -m "not eval" -q` 가
  초록이고, 케이스 1의 "합이 `first_token_ms`와 1ms 안에서 같다" 단언이 그 파일에 있다

### 3. 도구 구간 계측

- **고칠 것**: `src/heymoa/infrastructure/observability/metrics.py`(상수 `TOOL`),
  `src/heymoa/infrastructure/agent/providers/nodes/tools.py`,
  `src/heymoa/infrastructure/agent/branches/direct_tools.py`,
  `tests/integration/test_chat_metrics.py`
- **무엇을**: 두 자리의 `execute(request)` **한 줄만** `stage(TOOL)`로 감싼다. 허용 판정과 거절
  경로는 바깥에 남긴다
- **덮는 케이스**: spec 「테스트 케이스」의 4, 5, 6
- **검증**: `uv run pytest tests/integration/test_chat_metrics.py -m "not eval" -q` 가 초록이고,
  도구 없는 턴의 로그 줄에 `tool_ms`가 안 나오는 단언이 있다

### 4. 추론 토큰 집계

- **고칠 것**: `src/heymoa/infrastructure/observability/metrics.py`,
  `tests/unit/infrastructure/observability/test_metrics.py`
- **무엇을**: `record_usage()`가 `output_token_details.reasoning`을 누적하고 `_emit()`이
  `reasoning_tokens`를 낸다. 없는 provider는 0으로 둔다
- **덮는 케이스**: spec 「테스트 케이스」의 7
- **검증**: `uv run pytest tests/unit/infrastructure/observability/test_metrics.py -m "not eval" -q`

### 5. `Effort.MINIMAL` 추가

- **고칠 것**: `src/heymoa/application/policies/nodes.py`, `tests/unit`의 정책 테스트
- **무엇을**: enum에 `MINIMAL = "minimal"`을 더한다. `profiles.yml`은 **안 고친다**(운영 기본값은
  이 이슈 밖이다). gpt-5 계열이 아닌 모델에 이 값을 주면 LiteLLM이 `UnsupportedParamsError`를
  올린다는 것을 `nodes.py`의 enum 옆 한 줄로 남긴다
- **덮는 케이스**: spec 「테스트 케이스」의 10
- **검증**: `uv run pytest tests/unit -m "not eval" -q` 와 `uv run mypy`

### 6. 측정 스크립트

- **고칠 것**: 새 파일 scripts/measure_chat_latency.py (`scripts/run_analysis_eval.py`의 모양을 따른다)
- **무엇을**: 축을 OFAT로 흔들며 채팅 턴을 돌리고, `TurnMetrics`가 낸 로그 줄을 로깅 핸들러로
  받아 파싱해 표를 낸다. 타이밍을 다시 재지 않는다. cold/warm을 열로 나누고, cold 행에
  `cache_read_tokens > 0`이면 버린다. 축은 섞어서 돈다. 키가 없으면 아무것도 안 한다
- **덮는 케이스**: spec 「테스트 케이스」의 9, 10
- **검증**: 키 없이 `uv run python -m scripts.measure_chat_latency` 를 돌리면 "키가 없습니다"를
  찍고 0으로 끝난다. 실측은 키를 넣고 한 번 돌려 표가 나오는 것으로 본다

### 7. findings 정리

- **고칠 것**: docs/issues/APP-319-latency-breakdown/findings.md
- **무엇을**: 층별 표(행마다 중앙값·최소·최대·`prefill_tokens`·`cache_read_tokens`·잔차)와
  트레이드오프 표(무엇을 얼마나 낮추면 몇 초 줄고 무엇을 잃나)를 적는다. 품질은
  `tests/evaluation/chatbot/test_quality.py`를 effort별 한 번씩 돌린 결과와 답변 원문을 붙인다
- **덮는 케이스**: 없음 (산출물 정리)
- **검증**: spec 「성공 기준」의 `rg` 셋이 전부 초록

## 반박에 대한 답 <!-- designer -->

| 반박 | 어떻게 했나 |
|---|---|
| 1. 재려는 턴(9.5초)과 아픈 턴(60~135초)이 다르다 | 고침. 태스크 1을 맨 앞에 놓아 표본 확보를 스크립트보다 먼저 한다. 표본이 승인·타임아웃 턴이면 축을 버리라는 조건을 spec 「되돌리는 조건」 첫 줄에 박았다 |
| 2. 뺄셈이 미계측 시간을 전부 "모델"로 보낸다 | 고침. 뺄셈을 버리고 `entry_ms`(그래프 진입 전)와 첫 토큰 시점 stage 스냅샷을 새로 잰다. 남는 것은 `ttft_model_ms`와 `residual_ms`로 이름을 붙여, 무엇이 안 재진 시간인지 로그에서 보이게 했다 |
| 3. `reasoning_effort`를 더 낮출 자리가 없다 | 고침. 종류를 「구현」으로 바꾸고 `Effort.MINIMAL` 추가를 태스크 5로 범위에 넣었다. gpt-5는 `minimal`, 5.1은 `none`이고 LiteLLM이 모델별로 검증해 틀리면 터진다는 것을 확인했다(llmops 보고). 비교는 `minimal` 대 `low` 하나다 |
| 4. 스크립트의 입력이 운영과 다르다 (이력·`run_key`) | 부분만 고침. 태스크 1에서 운영 표본의 이력 길이를 먼저 확인하고 스크립트는 회차마다 새 `chat_id`를 쓴다. **이력 길이를 축으로는 안 넣었다** — 축을 넷으로 늘리면 회차가 반토막 나고, 문제의 턴이 `tools=0`이라 이력보다 전사 블록이 크다. 이력이 표본에서 지배적이면 그때 축을 바꾼다 |
| 5. 프롬프트 캐시가 회차 순서를 축 효과로 읽게 만든다 | 고침. cold/warm을 열로 나누고, cold는 근거 블록 맨 앞을 유니크하게 만들어 만들고, 축은 섞어서 돌고, 행마다 `prefill_tokens`·`cache_read_tokens`를 병기하고, cold 행에 `cache_read > 0`이면 버린다(테스트 케이스 9) |
| 6. 이미 쌓인 것을 안 보고 새로 재려 한다 | 고침. 태스크 1이 그것이다. Langfuse 분포에서 답이 나오면 태스크 6은 축이 줄거나 안 돌아도 된다 |
| 7. 스트리밍 소비 시점 걱정은 종이호랑이 | 받아들임. LangGraph 문서가 `.invoke`로도 message 이벤트가 나온다고 명시하고, `tests/integration/test_chat_stream_timing.py`가 실물 소켓으로 이미 판정한다(langgraph 보고). 지적대로 도구 턴 분해 공식은 지웠고, 대신 `stage(TOOL)`을 실제로 넣어 잔차와 도구 시간을 갈랐다 |
| 8. 판정 불가한 산출물이고 결정이 앉을 자리가 없다 | 부분만 고침. 성공 기준 전부에 명령을 붙이고, 실측 값 자체는 「판정 불가」라고 명시했다. **ADR은 이번에 안 쓴다** — 이 이슈는 기본값을 안 바꾸므로 되돌릴 결정이 없다. 기본값 변경은 후속 이슈에서 ADR 한 장과 `docs/README.md` 한 줄과 함께 간다. findings.md는 `docs/issues/` 폴더 안 산출물이고, 같은 폴더의 `decisions.md`처럼 규약이 이미 허용한다 |
