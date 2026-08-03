# eval 미검증 영역 전면 커버와 판정 모듈화 — 구현 계획

## 순서 <!-- designer -->

```mermaid
flowchart LR
    T1[1 캐시가 실패도 담는다] --> T2[2 키 없으면 실패한다]
    T2 --> T3[3 chat_kind 배선과 커버리지 검사]
    T3 --> T4[4 지표 로그를 읽는다]
    T4 --> T5[5 프리앰블 규칙]
    T3 --> T6[6 meeting 케이스]
    T4 --> T7[7 provider 대역과 승인 재개]
    T7 --> T8[8 provider 케이스와 추론 토큰 상한]
    T6 --> T9[9 데이터셋 재등록과 문서]
    T5 --> T9
    T8 --> T9
```

1과 2가 먼저인 이유는 하나다. **케이스를 늘리기 전에 재과금과 조용한 초록을 막아야 한다.**
그 뒤 3~5는 무료 계층에서 끝나고 6~8만 모델을 부른다. 6과 7은 서로 안 기댄다.
9는 앞의 것이 다 들어온 뒤 한 번 돈다.

## 태스크 <!-- designer -->

### 1. 실패까지 담는 실행 캐시

- **고칠 것**: `tests/evaluation/conftest.py`, 그리고 `tests/evaluation/` 아래 새 모듈 하나
- **무엇을**: memo를 fixture 밖의 순수 함수로 뺀다. 성공이면 결과를, 예외면 예외를 담고
  재호출 때 같은 예외를 다시 올린다. `run_chat`과 `analyze` 둘 다 그 함수를 쓴다.
  `conftest.py`에 두지 않는다 — unit에서 import할 때 하네스가 통째로 딸려 온다.
- **덮는 케이스**: spec 「테스트 케이스」의 1, 2, 3
- **검증**: `uv run pytest tests/unit/llmops -m "not eval"` 을 돌려서 실패 maker를 9번 불러도
  호출이 1회로 나오면 통과입니다

### 2. 키가 없을 때의 실패

- **고칠 것**: `tests/evaluation/conftest.py`
- **무엇을**: `-m eval`을 명시했는데 `LLM_API_KEY`가 없으면 `pytest.skip`이 아니라 실패한다.
  기본 실행은 `addopts`의 `not eval`이 이미 걸러서 영향이 없다.
- **덮는 케이스**: spec 「테스트 케이스」의 15
- **검증**: `LLM_API_KEY= uv run pytest -m eval` 이 0이 아닌 코드로 끝나면 통과입니다

### 3. `chat_kind` 배선과 자리별 케이스 커버리지 검사

- **고칠 것**: `tests/evaluation/chatbot/loading.py`, `tests/evaluation/chatbot/harness.py`,
  `tests/unit/llmops/` 아래 새 테스트 하나
- **무엇을**: `ChatCase`에 `kind`를 optional로 더하고(기본 personal) `_run_turn`이 그것을
  `ChatTurn`에 넘긴다. `profile` 필드는 안 건드린다. 그리고 `load_chat_policy()`의 프로필과
  provider 목록을 읽어, 자리마다 케이스가 1건 이상인지를 모델 없이 대조하는 검사를 둔다.
  0건이면 그 자리 이름을 대며 실패한다.
- **덮는 케이스**: spec 「테스트 케이스」의 4, 5, 6, 7
- **검증**: `uv run pytest tests/unit/llmops -m "not eval"` 을 돌려서 `meeting` 해석과
  자리 커버리지가 둘 다 초록이면 통과입니다

### 4. 런타임 지표 로그 읽기

- **고칠 것**: `tests/evaluation/chatbot/harness.py`, `tests/unit/llmops/` 아래 새 테스트 하나
- **무엇을**: `scripts/measure_chat_latency.py`가 쓰는 방식대로 로깅 핸들러를 붙여 지표 한 줄을
  받아 턴 결과에 싣는다. **여기서 시간을 다시 재지 않는다.** 값이 `없음`이거나 줄이 아예
  안 왔을 때를 0으로 세지 않고 측정 없음으로 구분한다. 파싱은 순수 함수로 두고 단위로 본다.
- **덮는 케이스**: spec 「테스트 케이스」의 10, 11
- **검증**: `uv run pytest tests/unit/llmops -m "not eval"` 을 돌려서 `없음`과 줄 없음이
  각각 측정 없음으로 나오면 통과입니다

### 5. 프리앰블 규칙

- **고칠 것**: `tests/evaluation/chatbot/rules.py`, `tests/unit/llmops/test_chat_rules.py`
- **무엇을**: 도구를 부른 오케스트레이터 턴에서 첫 텍스트의 인덱스가 첫 도구 시작보다 앞인지
  본다. 도구를 안 부른 턴과 provider 안에서만 도구를 부른 턴은 해당 없음이다. `RULES` 목록에
  등록해 Langfuse 평가자와 pytest가 같은 것을 쓰게 한다. **먼저 실측으로 이벤트 순서를
  확인하고**, 순서 가정이 틀리면 spec의 「되돌리는 조건」대로 판정을 다시 짠다.
- **덮는 케이스**: spec 「테스트 케이스」의 12, 13, 14
- **검증**: `uv run pytest tests/unit/llmops -m "not eval"` 을 돌려서 세 갈래가 각각
  통과·해당없음·해당없음으로 나오면 통과입니다

### 6. `chat/meeting` 케이스

- **고칠 것**: `tests/evaluation/chatbot/cases/` 아래 새 케이스 JSON 둘
- **무엇을**: scope가 note이고 kind가 shared인 케이스를 더한다. 판정은 배선이 아니라 **프롬프트
  행동**만 본다 — `meeting`은 현재 노트를 검색에서 빼므로, 다른 회의를 되짚는 질문에
  `transcripts.search`를 고르고 그 결과에 근거해 답하는가를 본다.
- **덮는 케이스**: spec 「테스트 케이스」의 4, 6
- **검증**: `uv run pytest tests/evaluation/chatbot -m eval -k meeting` 이 초록이면 통과입니다
  (과금됩니다. 한 번만 돌립니다)

### 7. provider 대역과 승인 재개

- **고칠 것**: `tests/evaluation/chatbot/harness.py`
- **무엇을**: 케이스가 연동 목록을 적으면 가짜 토큰을 `ToolCredentials`에 넣고, `ToolDeps`의
  외부 transport를 대역으로 갈아끼운다. **대역은 모르는 요청에 예외를 낸다.**
  이벤트 루프가 `ApprovalRequested`를 잡아 케이스가 허용하면 재개하고, 안 하면 그 사실을
  결과에 남긴다. 도구 판정은 시작이 아니라 완료 status로 본다.
- **덮는 케이스**: spec 「테스트 케이스」의 8, 9
- **검증**: `uv run pytest tests/unit/llmops -m "not eval"` 로 대역이 모르는 요청에 예외를
  내는지 보고, `harness/current/bin/wf checks` 가 초록이면 통과입니다

### 8. provider 케이스와 추론 토큰 상한

- **고칠 것**: `tests/evaluation/chatbot/cases/` 아래 새 케이스 JSON 둘,
  `tests/evaluation/chatbot/rules.py`
- **무엇을**: linear·github 각각 읽기 사슬을 도는 케이스를 더한다. 도구가 2회 이상 돌게 짠다.
  판정은 「끝내 목표에 닿았나」이고 왕복 횟수는 안 본다. 추론 토큰 상한 규칙을 더하되
  **상한값은 기준 회차 1회를 돌려 실측에서 뽑고 그 숫자와 날짜를 케이스 JSON 옆에 적는다.**
- **덮는 케이스**: spec 「테스트 케이스」의 6, 8, 9
- **검증**: `uv run pytest tests/evaluation/chatbot -m eval -k provider` 가 초록이고, provider
  effort를 `high`로 올린 뒤 같은 명령이 빨개지면 통과입니다 (과금됩니다)

### 9. 데이터셋 재등록과 문서

- **고칠 것**: `docs/llmops/eval.md`, `tests/evaluation/README.md`
- **무엇을**: 규칙 개수와 케이스 자리 표를 갱신하고, 영역을 폴더 경로로 고르는 법과 키가
  없을 때 실패한다는 것을 적는다. 새 케이스를 `scripts/register_datasets.py`로 한 번 올린다.
- **덮는 케이스**: 없음 (문서와 등록)
- **검증**: `uv run pytest tests/unit/rules -m "not eval"` 이 초록이고
  `harness/current/bin/wf checks` 가 통과하면 됩니다

## 반박에 대한 답 <!-- designer -->

| 반박 | 어떻게 했나 |
|---|---|
| 1. eval은 어떤 게이트도 안 돌린다. 넓혀도 돌 자리가 없다 | 사실 확인함 — `.github/workflows/`에 `cd.yml`뿐이고 `addopts`의 `not eval`이 `uv run pytest`에서 eval을 정의상 0건으로 만든다. **다만 결론은 안 받는다.** `docs/llmops/eval.md`가 과금 때문에 CI에 안 넣기로 이미 정했고, eval은 게이트가 아니라 프롬프트를 고쳤을 때 부르는 회귀 스위트다. 그 결정을 이 이슈에서 뒤집지 않는다. 반박이 짚은 진짜 결함인 「키가 없으면 조용히 초록」은 태스크 2로 고친다 |
| 2. provider 케이스는 승인 게이트에서 끊기고 그때 초록으로 끝난다 | 받음. 태스크 7이 `ApprovalRequested`를 잡아 재개하고, 판정을 `ToolStarted`가 아니라 완료 status로 옮긴다. 케이스가 승인을 허용 안 했으면 결과에 남겨 규칙이 빨개지게 한다 |
| 3. 이 이슈가 잡겠다는 배선 결함은 이미 무료로 잡혀 있다 | 받음. `tests/integration/test_chat_stream.py`를 열어 확인했다. 설계에서 「해석된 프로필 이름을 턴 결과에 싣는다」를 뺐다. eval 케이스는 프롬프트 행동만 보고, 프로필 해석 대조는 무료 단위(태스크 3)로 내렸다 |
| 4. effort=high를 잡을 신호가 설계 어디에도 없다 | 받되 해법은 다르게. 신호는 추론 토큰이 맞다. **포트를 넓힐 필요는 없다** — `scripts/measure_chat_latency.py`가 이미 지표 로그 한 줄을 파싱해서 그 값을 읽고 있다. 태스크 4가 같은 길을 쓴다. 상한값은 실측이 없어서 태스크 8의 기준 회차에서 뽑는다 |
| 5. 하네스가 직접 재는 TTFT는 프로덕션 정의와 다른 값이다 | 받음. `perf_counter()` 안을 버렸다. 태스크 4가 런타임이 낸 로그를 읽어 정의를 한 벌로 둔다. 「TTFT 예산 단언」은 절대 문턱 대신 추론 토큰 상한으로 바꾸고, TTFT 자체는 숫자로만 남긴다 |
| 6. 프리앰블 규칙이 공허하다는 걱정은 절반만 맞다 | 받음. orchestrator는 `answers`라 규칙이 실제로 빨개지고 provider는 `narrates`라 공허하다. 규칙 대상을 오케스트레이터 경로로 좁히고, **`providers/*` 프리앰블은 이 규칙이 안 잡는다는 것을 성공 기준에 명시했다.** 순서 가정 자체는 태스크 5에서 실측으로 확인한다 |
| 7. provider 케이스는 대역이 있어도 비결정적이다 | 받음. 대역이 모르는 요청에 예외를 내게 한다(조용한 기본 응답 금지). 판정을 「끝내 목표에 닿았나」로 좁혀 `max_steps`·`max_failures` 루프 횟수에 안 걸리게 한다. 그래도 갈리면 spec 「되돌리는 조건」대로 게이트에서 빼고 스코어로만 남긴다 |
| 8. 「같은 커밋 두 번에 같은 판정」에 설계가 아무것도 안 한다 | 받음. 그 기준을 **불가**로 적고 왜인지 성공 기준에 남겼다. eval은 정의상 비결정적이라 재현 장치 없이는 못 지킨다. 장치는 안 만든다 — 대신 「규칙이 문장 표현이 아니라 명제만 본다」를 무료 단위로 가린다 |
| 9. 케이스 스키마 변경이 Langfuse 데이터셋을 같이 깨고 되돌릴 수 없다 | 받음. `profile`을 `scope`로 고치는 안을 버렸다. `kind`만 optional로 더해서 기존 아이템이 그대로 읽힌다. 이름이 뜻과 어긋난 것은 별개로 떼고, 데이터셋 재등록을 태스크 9에 넣었다 |
| 10. 캐시·마커·xdist 걱정 중 실제로 무는 것은 하나뿐이다 | 받음. xdist는 미설치라 안 다룬다. 폴더 추가가 마커를 안 깬다는 것도 확인했고 그래서 폴더 선택을 골랐다. 무는 것 하나(일시적 실패가 세션에 못 박힘)는 spec 「되돌리는 조건」에 넣었다. 성공 기준 문장도 「규칙 수와 무관하게 일정」이 아니라 **「케이스당 실행 1회」**로 좁혔다 |
