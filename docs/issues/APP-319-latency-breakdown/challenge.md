# 채팅 턴 지연 원인 분리 — 설계 반박

## 무엇을 봤나 <!-- challenger -->

`docs/issues/APP-319-latency-breakdown/spec.md` 를 먼저 열었는데 `harness/current/templates/spec.md`
와 같은 내용이었다. 절 이름과 `<이슈 제목>` 자리표시자가 그대로다. 그래서 반박 대상은 spec 이
아니라 프롬프트로 넘어온 설계안 네 항목이다.

조사 절에 요약으로 실려 온 것 중, 산술 분해가 성립하는지를 판정하려면 줄을 대야 하는 셋만 다시
열었다.

- `src/heymoa/infrastructure/observability/metrics.py` — `started` 가 언제 찍히는지, stage 가
  누적인지, `total` 이 무엇에서 무엇까지인지
- `src/heymoa/infrastructure/agent/runner.py` — `measure()` 가 감싸는 구간의 앞뒤에 무엇이 있나
- `src/heymoa/infrastructure/agent/session.py` — `mark_output()` 이 불리는 자리와 그 뒤에 남는 일

각도는 하나다. **"8초가 어디서 나오는지"를 이 방법으로 재면, 답이 관측이 아니라 뺄셈의 정의로
정해지지 않나.**

안 본 곳: `docs/decisions/` 열 장의 본문(파일명만 봤다), `stream/events.py`, 체크포인터 구현,
`context/retrievers/` 의 whole_note 외 나머지, Langfuse 대시보드에 실제로 쌓인 값.

## 반박 <!-- challenger -->

### 1. 재려는 턴과 아픈 턴이 다르다

- **갈래**: 코끼리
- **심각도**: 치명
- **무엇이 깨지나**: 이슈 제목은 60~135초인데, 손에 있는 표본은 `total_ms=9514` 한 줄이다.
  설계는 이 9.5초 턴을 축을 바꿔가며 반복 측정한다. 축을 다 돌려도 나오는 것은 "9.5초가 8.3초가
  됐다"이고, 60~135초는 한 번도 재지 않는다. 성공 기준의 "8초가 어디서 나오는지"는 채워지지만
  이슈가 왜 열렸는지는 안 채워진다.
- **근거**: 운영 계측 한 줄(`first_token_ms=8359 total_ms=9514 tools=0`)과 이슈 제목의 범위가 한
  자릿수 차이다. 그리고 `src/heymoa/infrastructure/llm/models.py` 의 `request_timeout=120` 이
  60~135 범위 한가운데에 있다. 120초 타임아웃과 재시도 한 번이 만드는 모양이 135초다. 여기까지는
  추측이지만, 추측이라도 "reasoning_effort 를 낮춘다"와는 고치는 자리가 완전히 다르다.
  더 확실한 근거가 하나 더 있다. `runner.py:54-58` 은 "계측의 수명이 세션이고, 승인이 끼면
  `stream()` 이 여러 번 불리는데 사용자가 기다린 시간은 세션 전체"라고 적혀 있다. 즉 승인 턴의
  `total_ms` 에는 **사람이 승인 버튼을 누르기까지의 시간이 들어간다.** 60~135초의 상당수가 승인
  대기일 수 있고, 그렇다면 모델을 아무리 줄여도 0초도 안 준다.
- **어떻게 피하나**: 먼저 60~135초 표본을 한 건이라도 확보해 그 줄의 `tools`·`events`·`outcome`
  을 본다. 그것이 승인 턴이거나 타임아웃 턴이면 이 이슈의 축(effort·전사 길이) 자체가 틀린 축이다.
  표본 확보 전에는 무엇을 잴지 정하지 않는다.

### 2. 뺄셈이 미계측 시간을 전부 "모델"로 보낸다

- **갈래**: 호랑이
- **심각도**: 치명
- **무엇이 깨지나**: `모델 첫 토큰 = first_token_ms − context_fetch_ms − assemble_ms` 는 시작점과
  세 stage 사이에 아무것도 없다는 가정 위에 있다. 실제로는 있다. `runner.py:67` 에서 `measure()`
  가 시작하고, 그 안쪽 `runner.py:68` 의 `self._contexts.session()` 열기, LangGraph 가 첫 노드에
  들어가기 전에 하는 checkpoint 로드(Postgres 왕복), 그래프 진입 노드가 전부 어느 stage 에도 안
  들어간다. 이 시간은 뺄셈에서 자동으로 "모델 첫 토큰" 칸에 앉는다. **결론이 측정이 아니라 수식
  으로 정해진다.** 8.3초의 정체가 checkpoint 로드였어도 표에는 "모델 8.1초"라고 적힌다.
- **근거**: `metrics.py:64` `started = time.perf_counter()` 는 `TurnMetrics` 생성 시점이고, 생성은
  `measure()` 진입(`metrics.py:204`)이다. stage 이름은 `context_fetch`·`assemble`·`model` 셋뿐이다
  (`metrics.py:40-46`). 그래프 진입 전 구간을 감싸는 stage 가 없다.
  같은 문제가 뒤쪽에도 있다. `나머지 생성 = total_ms − first_token_ms` 인데, 첫 토큰 뒤에는 생성
  말고도 `session.py:116` 의 `aget_state()` 왕복과 `_conclude()` 가 있다. 여기도 뺄셈이 전부
  "생성"으로 보낸다.
  덤으로 층이 서로 겹친다. `MODEL` stage 는 `ainvoke` 전체를 감싸므로 `model_ms` 는 생성 끝까지고,
  "나머지 생성"과 구간이 중복된다. 네 층을 더해도 `total_ms` 가 안 된다. 더해지지 않는 표를
  "층별 분해"라고 부르면 읽는 사람이 합을 맞춰 보다가 틀린다.
- **어떻게 피하나**: 먼저 `total_ms − (stage 합)` 잔차를 매 회 같이 적어라. 잔차가 작다는 것을
  보이기 전에는 뺄셈 결과를 층 이름으로 부르지 않는다. 잔차가 크면 그때 계측을 늘릴지 정한다.

### 3. `reasoning_effort` 를 더 낮출 자리가 없다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 축 (a) "effort low vs 더 낮춘 판"이 실행 불가다. 채팅 profile 셋(meeting·
  note·workspace)이 이미 전부 low 이고, `Effort` 는 low|medium|high 셋뿐이라 아래가 없다.
  스크립트를 다 짜고 나서야 이 축이 빈칸으로 남는다.
- **근거**: `src/heymoa/application/policies/nodes.py` 의 `Effort` 는 세 값, `config/profiles.yml`
  의 채팅 profile 은 전부 effort low. 이슈의 요구("낮춘 판과 지금 판을 비교")를 만족시키려면
  `Effort` 에 값을 하나 더하고 `models.py` 의 `model_kwargs` 로 흘려야 하는데, 그 순간 "새 코드는
  측정 스크립트 하나"라는 설계안 2번의 전제가 깨진다. gpt-5 가 그 값을 받는지, ChatLiteLLM 이
  그대로 통과시키는지도 확인 안 됐다.
- **어떻게 피하나**: 이 축을 (b) 모델 축에 흡수시키고 빼거나, `Effort` 확장을 이 이슈의 범위에
  명시적으로 넣고 "조사"가 아니라 "구현 포함"으로 종류를 바꾼다. 둘 중 하나를 고르는 것이지 지금
  처럼 안 적고 넘어갈 수는 없다.

### 4. 스크립트가 재는 입력이 운영 입력과 다르다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 축으로 전사 길이 3단계를 잡았는데, 프리필을 키우는 다른 축인 **대화 이력**이
  빠져 있다. 스크립트가 회차마다 새 `chat_id` 를 쓰면 checkpoint thread 가 비어 있어 `ASSEMBLE` 의
  history fold 도 프리필도 운영보다 작다. 반대로 같은 `chat_id` 를 재사용하면 이력이 회차마다
  자라서 축이 아니라 회차 순서가 결과를 만든다. 게다가 `run_key` 가 `chat_id` 라 같은 chat 을 쓰면
  로그 줄에서 회차를 못 가른다.
- **근거**: `runner.py:67` `measure(CHAT, turn.chat_id, callbacks)` — run_key 는 chat_id 다.
  `session.py:142` `configurable: {"thread_id": chat_id}` — 이력은 chat_id 로 이어진다.
  문제의 8.3초 턴이 이력 0 이었는지 50턴째였는지는 로그 한 줄로 알 수 없다.
- **어떻게 피하나**: 회차마다 새 chat_id 를 쓰되 이력 길이를 축으로 명시해 넣거나, 최소한 운영
  표본의 이력 길이를 먼저 확인하고 그 값을 고정한다.

### 5. 프롬프트 캐시가 회차 순서를 축 효과로 읽게 만든다

- **갈래**: 호랑이
- **심각도**: 보통
- **무엇이 깨지나**: 같은 입력으로 N회 반복하면 2회차부터 프리필이 캐시에서 읽힌다. 축을 순서대로
  돌리면 나중에 돈 축이 유리하게 나오고, 표는 그것을 effort 나 모델의 효과로 적는다. 운영의 8.3초가
  캐시 미스 상태였다면 스크립트가 재는 것은 애초에 다른 상태다.
- **근거**: 캐시는 이 레포가 이미 변수로 인정한 값이다. `metrics.py:99-109` 의 `record_usage()` 가
  `input_token_details.cache_read` 를 따로 세고, `metrics.py:190` 이 `cache_hit_ratio` 를 점수로
  남긴다. 로그에도 `cache_read_tokens` 가 나간다.
- **어떻게 피하나**: 회차마다 `cache_read_tokens / prefill_tokens` 를 표에 같이 싣고, 캐시가 다른
  회차를 같은 칸에 평균 내지 않는다.

### 6. 이미 쌓인 것을 안 보고 새로 재려 한다

- **갈래**: 코끼리
- **심각도**: 높음
- **무엇이 깨지나**: 운영에는 이미 turn 마다 `ttft_seconds`·`total_seconds`·`tool_roundtrips`·
  `cache_hit_ratio` 점수가 trace 에 붙어 쌓이고 있다. 60~135초 표본도, 이력 길이도, 캐시 상태도
  거기 있을 가능성이 크다. 설계는 그 분포를 한 번도 안 보고 새 스크립트부터 짠다. 그런데 반박 1이
  말하듯 스크립트로는 60~135초를 재현조차 못 한다. **분포 조회 한 번이 스크립트 전체보다 이슈에
  더 가깝다.**
- **근거**: `metrics.py:184-191` `_scores()`, `metrics.py:167-182` `_score()` 가 trace_id 에 직접
  점수를 붙인다. 이 경로는 이미 도는 코드다.
- **어떻게 피하나**: 순서를 뒤집는다. 쌓인 분포에서 느린 턴을 골라 그 줄의 필드를 먼저 본다.
  거기서 답이 나오면 스크립트는 안 짜도 된다. 안 나오는 것이 확인된 뒤에 짠다.

### 7. "스트리밍 소비 시점이 first_token_ms 를 부풀린다"는 걱정

- **갈래**: 종이호랑이
- **심각도**: 낮음
- **무엇이 깨지나**: 안 깨진다. `mark_output()` 은 첫 비어 있지 않은 `TextDelta` 에서만 걸리고
  (`session.py:85-88`), 그 앞에 소비자가 처리하는 것은 `TurnStarted` 하나뿐이다. 소비자 쪽 backpressure
  가 끼어들 자리가 사실상 없다. 전송 버퍼링이 아니라는 확인과도 맞는다.
  서브그래프 stage 누적 걱정도 이 턴에서는 안 물린다. tools=0 이면 모델 노드가 한 번 돌고, 세
  stage 는 그 노드 안에서 순차라 겹치지 않는다. 리트리버 `gather` 도 `CONTEXT_FETCH` 타이머 하나
  안에 들어 있다.
- **근거**: `session.py:77-95` `_counted()`, `metrics.py:94-97` `mark_output()`,
  `metrics.py:85-92` `stage()` 가 누적이라는 것과 `metrics.py:56-58` 의 "도구 왕복 때문에 누적"
  설명.
- **어떻게 피하나**: 고칠 것은 없다. 다만 설계안이 스스로 모순이다. 항목 1은 도구 턴의 분해 공식
  (`도구 = total − stage합 − 나머지 생성`)을 적어 두고, 항목 4는 도구 구간을 안 한다고 적는다.
  도구 턴에서는 stage 가 여러 번 누적되어 그 공식이 성립하지 않는다. 안 할 것이면 공식도 지운다.

### 8. 산출물이 판정 불가이고, 결과가 결정으로 굳을 자리가 없다

- **갈래**: 호랑이
- **심각도**: 보통
- **무엇이 깨지나**: 성공 기준 두 항목("층별 숫자", "트레이드오프 표") 중 어느 것도 판정 명령이
  없다. 셀 수 있는 것은 `findings.md` 존재와 표 행 수 정도인데 그건 내용이 맞는지를 안 본다.
  그리고 `findings.md` 는 `docs/issues/` 규약(`spec.md`·`plan.md`)에 없는 파일명이라 색인에도 안
  걸리고, 이 조사가 만드는 실제 산출물("effort 를 낮춘다"·"전사에 상한을 둔다")은 되돌리는 조건이
  필요한 결정인데 ADR 자리가 설계에 없다. 되돌리는 조건 없는 잠정 수치가 findings 에서 영구 규칙이
  된다.
- **근거**: `harness/current/templates/spec.md:102-107` 이 항목마다 판정 명령을 요구한다.
  `harness/current/rules/docs-layout.md` 의 폴더 구성은 두 파일이다. CLAUDE.md 의 문서 규칙은
  결정에 ADR 한 장과 `docs/README.md` 한 줄을 요구한다.
- **어떻게 피하나**: 판정 못 하는 기준은 "불가"라고 적고 왜인지 쓴다. 결론이 축 하나라도 바꾸자는
  것이면 ADR 한 장을 산출물에 넣는다.

## 안 본 것 <!-- challenger -->

- `docs/decisions/` 열 장의 본문. 특히 `2026-07-28-checkpoint-connection-stability.md` 는 반박 2의
  checkpoint 로드 시간과 직접 붙어 있을 수 있는데 파일명만 봤다. 여기에 이미 "checkpoint 왕복이
  느리다"가 적혀 있으면 반박 2의 심각도가 더 올라간다.
- Langfuse 에 실제로 쌓인 `ttft_seconds` 분포. 반박 1과 6은 그 분포를 안 보고 쓴 것이라, 60~135초
  턴의 정체는 여전히 추측이다.
- `request_timeout=120` 에 재시도가 붙어 있는지. `models.py` 의 그 줄만 요약으로 받았고 LiteLLM
  재시도 설정은 안 봤다. 135초의 출처는 추측이다.
- `stream/events.py` 와 체크포인터 구현. 첫 토큰 앞뒤에 다른 왕복이 더 있는지 확인 못 했다.
- gpt-5 가 `minimal` 계열 effort 를 받는지, ChatLiteLLM 이 그것을 통과시키는지.
