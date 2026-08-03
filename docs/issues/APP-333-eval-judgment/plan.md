# eval 판정 품질 — 구현 계획

## 순서 <!-- designer -->

```mermaid
flowchart LR
    T1[1 하네스 추출] --> T5[5 챗봇 데이터셋 실행]
    T2[2 ToolStarted args] --> T3[3 챗봇 규칙 순수 함수]
    T3 --> T4[4 eval 테스트를 규칙 위로]
    T3 --> T5
    T6[6 분석 규칙 둘] --> T7[7 문서]
    T5 --> T7
    T4 --> T7
```

1은 5의 전제다. 스크립트가 fixture를 못 부르니 답을 만드는 함수가 모듈에 있어야 한다.
2는 3의 전제다. 인자 규칙이 판정할 값이 이벤트에 실려야 한다. 6은 나머지와 안 기댄다.

## 태스크 <!-- designer -->

### 1. 챗봇 실행 하네스 추출

- **고칠 것**: `tests/evaluation/conftest.py`, 새 `tests/evaluation/chatbot/harness.py`
- **무엇을**: `run_chat` fixture 본문(`_context_transport`·`_FakeSearch`·runner 조립·턴 루프·
  `_TurnRun` 조립)을 `harness.py`의 `run_case(case, settings) -> list[TurnRun]`으로 내린다.
  fixture는 그 함수를 부르고 케이스명 캐시와 `observability.flush()`만 맡는다. `_TurnRun`도
  같이 옮겨 공개 이름(`TurnRun`)으로 둔다 — 스크립트가 `conftest`의 밑줄 이름을 import하면
  안 된다. **도구 인자는 턴 루프 안에서 매번 새로 만든다** (근거 캡처는 누적이 맞지만 인자는
  아니다. 누적하면 2턴이 1턴 인자를 물려받아 도구를 안 불러도 통과한다)
- **덮는 케이스**: 없다 (순수 이동). 아래 검증이 이동이 무해했음을 본다
- **검증**: `uv run pytest -m "not eval and not integration and not e2e" -q` 가 통과하고
  `grep -c "MockTransport" tests/evaluation/conftest.py` 가 0이면 통과입니다

### 2. `ToolStarted.args`

- **고칠 것**: `src/heymoa/application/dto/turn_events.py`,
  `src/heymoa/infrastructure/agent/stream/events.py`
- **무엇을**: `ToolStarted`에 `args: Mapping[str, Any] | None = None`을 더하고(frozen·slots이라
  기본값이 있어야 한다) `_started_events`가 `call["args"]`를 그대로 넘긴다. presentation
  `ToolCallStart`는 안 고친다. `args`가 wire에 안 나오는 것을 계약 테스트로 못 박는다
- **덮는 케이스**: spec 「테스트 케이스」의 13, 14
- **검증**: `uv run pytest tests/unit/presentation tests/unit/infrastructure/agent -q` 가 통과하고
  `args`를 실은 `ToolStarted`의 wire dump가 `{toolCallId, tool, summary}` 셋만 내면 통과입니다

### 3. 챗봇 판정 규칙 순수 함수

- **고칠 것**: 새 `tests/evaluation/chatbot/rules.py`, `tests/evaluation/chatbot/loading.py`,
  새 `tests/unit/llmops/test_chat_rules.py`
- **무엇을**: spec 「설계」의 규칙 표를 그대로 함수로 쓴다. `(TurnRun, Turn) -> bool | None`이고
  `mention_coverage`만 `float | None`이다. `mention_coverage`는 **첫 미스에서 안 멈추고** 미스
  이름을 같이 낸다. `faithful`은 점수를 받아 `HALLUCINATION_FLOOR = 0.4`와 비교한다.
  `tool_args_keywords`는 `ToolStarted.args`를 계약 이름으로 조회하고, 기대가 있는데 그 도구를
  안 불렀으면 `None`이 아니라 `False`다. `Turn`에 `tool_args: dict[str, list[str]]`를 읽는다
- **덮는 케이스**: spec 「테스트 케이스」의 1~7, 9~12, 18
- **검증**: `uv run pytest tests/unit/llmops -q` 가 통과하고 `-k "coverage or tool_args"` 가
  0건이 아니면 통과입니다

### 4. eval 테스트를 규칙 위로

- **고칠 것**: `tests/evaluation/chatbot/test_quality.py`,
  `tests/evaluation/chatbot/test_generation_quality.py`
- **무엇을**: `test_quality.py`의 assert들을 규칙 함수 호출로 바꾼다(판정 로직을 테스트에 두 벌
  두지 않는다). `test_generation_quality.py`의 `FAITHFULNESS_FLOOR`를 지우고 `rules.faithful`을
  쓰며, 턴별 점수를 실패 메시지와 반환값에 남긴다. 빈 캡처는 지금처럼 실패시킨다.
  결론이 난 relevancy 스모크는 `@pytest.mark.skip`으로 돌리고 사유에 문서 링크를 남긴다
  (회차 6회 절약)
- **덮는 케이스**: spec 「테스트 케이스」의 5~8
- **검증**: `grep -rn "FAITHFULNESS_FLOOR" tests/` 가 0건이고
  `uv run pytest -m "not eval and not integration and not e2e" -q` 가 통과하면 통과입니다
  (eval 자체는 과금돼서 무인 구간에서 안 돌립니다)

### 5. 챗봇 데이터셋 등록과 실행

- **고칠 것**: `scripts/register_datasets.py`, 새 `scripts/run_chatbot_eval.py`,
  `tests/unit/llmops/test_register_datasets.py`
- **무엇을**: 등록 스크립트를 (케이스 폴더, 데이터셋 이름) 쌍의 목록으로 일반화해
  `chatbot-golden`을 같이 올린다. 실행 스크립트는 아이템 하나 = 케이스 하나로 돌리고, task
  안에서 턴마다 span을 열어 턴별 스코어(`faithfulness`·`mention_coverage`·규칙들)를 붙인다.
  evaluator는 케이스 대표값 하나를 내고 값은 **턴 최솟값**이다. 스코어는 전부 float다.
  키가 없으면 아무것도 안 하는 것은 기존 두 스크립트와 같다
- **덮는 케이스**: spec 「테스트 케이스」의 19, 20
- **검증**: `uv run pytest tests/unit/llmops -q` 가 통과하고
  `uv run python -m scripts.register_datasets` 가 키 없이 "아무것도 안 합니다"로 끝나면 통과입니다

### 6. 분석 규칙 둘

- **고칠 것**: `tests/evaluation/analysis/rules.py`, `tests/evaluation/analysis/cases/*.json`,
  `tests/unit/llmops/test_scoring_rules.py`
- **무엇을**: `rule_no_banned_in_insights`(`insights_must_not_mention`)와 인사이트 종결형 규칙을
  더한다. 종결형 규칙은 **케이스 데이터를 안 받는 형식 규칙**이라 `None`을 안 낸다 — 인사이트
  줄이 할 일 모양(`~해야 한다`·`~하겠다`·`~할 예정`)이면 위반이다. `insights_must_not_mention`은
  최소 두 케이스의 `expect`에 실제로 채운다. 새 규칙이 6케이스에서 한 번도 안 걸리면
  단위 테스트가 실패한다
- **덮는 케이스**: spec 「테스트 케이스」의 15, 16, 17
- **검증**: `uv run pytest tests/unit/llmops -q -k insights` 가 통과하면 통과입니다

### 7. 문서

- **고칠 것**: `docs/llmops/eval.md`, `tests/evaluation/README.md`
- **무엇을**: 판정을 규칙(게이트)과 점수(회차 비교)로 가른 것, 문턱 0.4의 근거와 되돌리는 조건,
  챗봇 스코어 sink가 생긴 것, 폴더 표에 `harness.py`·`rules.py`가 는 것을 반영한다.
  근거는 spec을 링크하고 옮겨 적지 않는다
- **덮는 케이스**: 없다 (문서)
- **검증**: `harness/current/bin/wf checks` 가 통과하면 통과입니다

## 반박에 대한 답 <!-- designer -->

| 반박 | 어떻게 했나 |
|---|---|
| 1. 항목 1·2·5가 전부 "기록만"인데 기록할 곳이 없고 순 효과는 게이트 삭제다 | 고침. 태스크 5가 스코어 sink(`run_chatbot_eval.py`)를 만들고, 그 전제인 하네스 추출을 태스크 1로 앞에 뒀다. sink가 없는 항목(judge 일치도)은 범위에서 뺐다 |
| 2. 남기겠다는 게이트는 합성 문자열만 재고 우리 답을 안 본다 | 고침. 게이트를 없애지 않는다. 문턱을 실측 두 분포의 골(0.4)로 옮기고 턴별 판정을 유지한다. 합성 쌍 검사는 판정자 교정용으로 지금 자리에 그대로 둔다 |
| 3. `run.tools`와 콜백 인자는 시점도 이름도 다르다 | 고침. 콜백을 버리고 `ToolStarted`에 `args`를 싣는다(태스크 2). 같은 객체라 시점도 이름도 어긋날 자리가 없다 |
| 4. 게이트가 1.0이면 커버리지 비율은 정보를 안 만든다 | 고침. 게이트는 `all_mentioned`(boolean)가 지고 비율은 **게이트를 안 진다**. 비율은 회차 비교용 스코어이고, 첫 미스에서 안 멈춰 미스를 전부 센다. 강도를 내렸을 때 얼마나 떨어졌는지가 여기서 보인다 |
| 5. `rules.py` 추출만으로는 실행 스크립트가 안 생긴다. 하네스가 conftest 안이다 | 고침. 태스크 1이 하네스를 먼저 모듈로 내린다. 성공 기준에 "두 곳이 같은 하네스를 쓴다"를 grep 명령으로 넣었다 |
| 6. "같은 커밋 두 번 → 같은 판정"은 이 설계로 성립 안 한다 | 고침. 성공 기준을 규칙 축(명령으로 판정 가능)과 생성·도구 축(불가)으로 쪼개고, `_FakeSearch`가 모델 질의어에 따라 hit를 준다는 것을 그 자리에 적었다 |
| 7. `labels.json`은 턴 식별자가 없고 비면 skip이라 태어나면서 죽는다 | 받아들여 **항목을 통째로 뺐다**. 라벨을 붙일 사람도 대상도 없다. 후속 이슈로 미루고 선행 작업(턴 id)을 spec에 적었다 |
| 8. 새 규칙을 `.get`으로 읽으면 전 케이스가 `None`이라 재는 것이 안 는다 | 고침. 종결형 규칙은 케이스 데이터를 안 받는 형식 규칙으로 쓰고, `insights_must_not_mention`은 케이스 `expect`를 실제로 채운다. 한 번도 안 걸리면 단위 테스트가 실패한다(케이스 17) |
| 9. 병렬 호출·직렬화는 안 물리고, 진짜 위험은 턴 간 인자 누적이다 | 고침. 태스크 1에 "도구 인자는 턴 루프 안에서 매번 새로 만든다"를 명시했다. 병렬 호출은 `ToolStarted`가 호출마다 하나씩 나서 짝이 안 깨진다 |
| 10. spec.md가 빈 템플릿이라 이 설계는 문서에 없다 | 고침. spec을 다 채웠고 문턱 변경에 되돌리는 조건 둘(근거대로 답이 0.4 아래로 떨어질 때 / 환각이 0.4를 넘을 때)을 붙였다. ADR은 안 만든다 — eval 판정 근거는 `docs/llmops/eval.md`와 이 spec이 이미 갖는다 |
