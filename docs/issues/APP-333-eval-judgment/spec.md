# eval 판정 품질 — 케이스 부족·문턱 비결정성·반응성 축

**종류**: 구현

프롬프트나 모델을 고쳤을 때 나아졌는지 나빠졌는지가 지금 eval로는 안 갈린다. 같은 케이스를
같은 프롬프트로 3회 돌리면 PASS·0.67·PASS로 판정이 뒤집히고, 뒤집는 축이 판정자 점수에 걸린
절대 문턱이다. 그리고 "답이 얕아졌는가"·"도구를 어떤 인자로 불렀는가"를 재는 축이 아예 없다.

## 지금 어떻게 생겼나 <!-- surveyor -->

| 파일 | 지금 무슨 일을 하나 | 이 이슈가 건드리는 이유 |
|---|---|---|
| `tests/evaluation/chatbot/test_generation_quality.py` | ragas `Faithfulness`로 턴별 점수를 재고 `FAITHFULNESS_FLOOR = 0.7`(47줄) 절대 문턱으로 assert한다. 206줄의 `test_한국어_faithfulness가_환각과_근거를_가른다`는 합성 상수 쌍으로 **분리 폭**만 보고 `run_chat`을 안 부른다. 184줄의 relevancy 검사는 "이 지표는 못 쓴다"를 증명하는 결론난 검사다 | 문턱을 실측 분포에 맞춰 다시 놓고, 턴별 점수는 스코어로 남긴다 |
| `tests/evaluation/chatbot/test_quality.py` | substring 규칙 일곱을 `assert` 안에 직접 박아 pass/fail만 낸다. 56~62줄의 `must_mention` 검사는 **첫 미스에서 터져** 나머지를 세지 않는다 | 규칙을 순수 함수로 빼고 미스를 전부 세어 비율을 남긴다 |
| `tests/evaluation/conftest.py` | 203~312줄의 `run_chat` fixture 안에 실행 하네스가 통째로 들어 있다 (`_context_transport`·`_FakeSearch`·`LangGraphAgentRunner` 조립·`InMemorySaver`·턴 루프·`flush`). 296줄에서 `ToolStarted`의 `event.tool`만 잡는다 | 하네스를 모듈로 내려 스크립트도 같은 것을 쓰게 한다 |
| `tests/evaluation/chatbot/loading.py` | 케이스 JSON을 `ChatCase`/`Turn`으로 읽는다. `Turn`에 인자 기대값 필드가 없다 | `tool_args` 기대값을 읽는다 |
| `tests/evaluation/chatbot/cases/*.json` | 케이스 6건, 턴 7개. faithfulness 채점 대상은 6턴이다 (`note-refuses-absent`만 `signals_unknown`으로 빠진다) | 기대값을 더한다 |
| `tests/evaluation/analysis/rules.py` | 분석 규칙 아홉을 순수 함수 `RULES`로 모아 pytest 게이트와 Langfuse 평가자가 같이 쓴다. 챗봇이 따라야 할 모양이 여기 있다 | `insights_must_not_mention`과 인사이트 종결형 규칙을 더한다 |
| `scripts/register_datasets.py` | `CASES` 경로와 `DATASET_NAME = "analysis-golden"`이 모듈 상수로 박혀 분석 6건만 올린다 | `chatbot-golden`을 같이 올리게 일반화한다 |
| `scripts/run_analysis_eval.py` | `dataset.run_experiment`로 분석 규칙을 0/1 스코어로 남긴다. **챗봇 쪽 스코어 sink는 레포에 없다** | 챗봇용 실행을 같은 모양으로 만든다 |
| `src/heymoa/infrastructure/agent/stream/events.py` | 102~112줄 `_started_events`가 `call["args"]`를 쥐고 `summarize`에만 넘기고 버린다. `transcripts.search`는 `spec.summarize`가 없어 `summary`가 `None`이다 | 인자를 안 버리고 `ToolStarted`에 싣는다 |
| `src/heymoa/application/dto/turn_events.py` | `ToolStarted(tool_call_id, tool, summary)`. `tool`은 계약 이름이고, 이 이벤트는 **모델이 호출을 결정한 시점**에 난다 (승인·필터로 실행이 막혀도 난다) | `args` 필드를 더한다 |

같이 깨질 수 있는 것은 넷이다. `tests/unit/llmops/test_register_datasets.py`가 "실제 골든셋이
여섯건이다"를 세고 있어 등록 스크립트를 일반화하면 같이 고쳐야 한다.
`tests/unit/presentation/chatbot/test_sse_events.py`가 wire 스키마와 계약을 대조한다.
`docs/llmops/eval.md`가 faithfulness 문턱과 스코어 sink를 서술하고 있어 낡는다.
`tests/evaluation/README.md`의 폴더 표도 챗봇 폴더에 `rules.py`·`harness.py`가 생기면 낡는다.

```mermaid
flowchart LR
    A["`conftest.py`의 fixture 안<br/>실행 하네스 + `_TurnRun`"] --> B["substring assert<br/>`test_quality.py`"]
    A --> C["ragas 점수<br/>`test_generation_quality.py`"]
    B --> D[pass/fail 뿐]
    C --> E{"절대 문턱 0.7<br/>6회 중 1회 0.50"}
    E --> D
    F["`tests/evaluation/analysis/rules.py`"] --> G[pytest 게이트]
    F --> H["Langfuse 스코어<br/>`run_analysis_eval.py`"]
    I["챗봇 스코어 sink"] -.->|없다| H
    style E fill:#fdd
    style I fill:#fdd
```

## 확인 못 한 것 <!-- surveyor -->

- **실측을 못 했다.** eval은 `LLM_API_KEY`가 있어야 돌고 과금된다. 이슈 본문의 3회 편차 표와
  `test_generation_quality.py:213-215`의 6회 실측(근거대로 답 1.00 다섯 번·0.50 한 번, 환각 답
  6회 0.00)이 가진 근거의 전부이고, 새 문턱 0.4는 그 분포 위에 놓았다. 근거대로 답이 0.4 아래로
  떨어지는 일이 실제로 있는지는 확인 못 했다
- **사람 라벨을 못 만든다.** 무인 구간이라 라벨을 붙일 사람이 없고, 라벨을 붙일 대상(실제 답
  스냅숏)도 유료 실행이 있어야 생긴다. 그래서 이번 범위에서 뺐다
- 커버리지 비율이 추론 강도에 따라 실제로 떨어지는지는 유료 실행 두 회차(강도 상·하)를
  비교해야 나온다. 이번 구간에서 못 잰다
- Langfuse가 한 아이템에 같은 이름 스코어 여러 개를 받는다는 것은 SDK 소스(4.14.1)로 확인했고
  UI에서 어떻게 집계돼 보이는지는 못 봤다
- 골든 케이스에 승인 게이트에 걸리는 쓰기 도구가 등장하지 않는다. 그래서 "막힌 호출의 인자"
  경로는 설계상 맞지만 케이스로는 아직 안 밟힌다

## 하려는 것과 하지 않는 것 <!-- designer -->

하려는 것.

1. 챗봇 실행 하네스를 `conftest.py` fixture 밖 모듈로 내린다. fixture와 데이터셋 실행 스크립트가
   **같은 함수**로 답을 만든다
2. 챗봇 판정을 챗봇 폴더의 새 `rules.py` 순수 함수로 뽑는다 (`tests/evaluation/analysis/rules.py`와 같은 모양)
3. faithfulness 문턱을 실측 분포의 골(0.4)로 다시 놓고 턴별 점수를 스코어로 남긴다. 문턱 판정도
   순수 함수라 단위로 판정된다
4. `must_mention`을 첫 미스에서 멈추지 않고 전부 세어 `맞은 개수/전체` 비율을 스코어로 남긴다.
   게이트는 지금처럼 "전부 언급"을 요구한다
5. `ToolStarted`에 `args`를 실어 eval이 모델의 도구 인자를 검증한다
6. `chatbot-golden` 데이터셋 등록과 `scripts/` 아래 새 `run_chatbot_eval.py`를 만든다. 3·4의 숫자가 여기로 간다
7. `insights_must_not_mention`과 인사이트 종결형 규칙을 분석 규칙에 더하고, 케이스 `expect`를
   실제로 채운다

하지 않는 것.

- **judge–사람 일치도를 이번에 안 만든다.** 라벨을 붙일 사람도 대상도 없고, 형식만 만들면
  영영 skip인 검사가 병합된다. 유료 실행 한 번으로 답 스냅숏을 뜬 뒤 후속 이슈로 한다.
  선행 작업으로 케이스 턴에 안정적인 id가 필요하다
- **케이스 늘리기(Langfuse trace 마이닝)를 안 한다.** 판정 축을 고치기 전에 케이스를 늘리면
  흔들리는 판정이 늘 뿐이고 회차 비용만 는다. 후속 이슈로 뺀다
- **CI에 eval을 넣지 않는다.** 과금 정책은 그대로다 (`docs/llmops/eval.md`)
- judge에게 "답이 충분한가"를 묻지 않는다 (verbosity bias)
- 다회 채점·중앙값·seed로 문턱을 안정화하지 않는다

## 설계 <!-- designer -->

판정을 **결정적인 규칙**과 **흔들리는 점수** 둘로 가른다. 규칙은 순수 함수 한 벌이고 pytest
게이트와 Langfuse 평가자가 같이 쓴다. 점수는 문턱을 실측 분포의 골에 놓고, 절대값 자체는
회차 비교용 숫자로 남는다.

```mermaid
flowchart LR
    A["챗봇 `harness.py`<br/>run_case"] --> B["fixture `run_chat`"]
    A --> C["`run_chatbot_eval.py`"]
    B --> D["챗봇 `rules.py`<br/>순수 함수"]
    C --> D
    D --> E["pytest 게이트<br/>결정적"]
    D --> F["Langfuse 스코어<br/>턴 span + 케이스 최솟값"]
    G["ragas faithfulness"] --> D
    H["합성 쌍<br/>판정자 교정"] --> I["분리 폭 게이트"]
    style E fill:#dfd
    style F fill:#dfd
```

규칙 계약은 `tests/evaluation/analysis/rules.py`와 같다. `(실제 턴 결과, 기대값) -> bool | None`이고 `None`은
"이 턴에 해당 없음"이다. 비율을 내는 것 하나만 `float | None`을 낸다.

| 규칙 | 무엇을 보나 | 결과 | 게이트인가 |
|---|---|---|---|
| `mention_coverage` | `must_mention` 중 답에 있는 비율. 첫 미스에서 안 멈춘다 | `float \| None` | 아니다. 스코어 |
| `all_mentioned` | 커버리지가 1.0인가 | `bool \| None` | 게이트 |
| `no_invented` | `must_not_mention`·`must_not_match` | `bool` | 게이트 |
| `signals_unknown` | 없는 정보에 없다고 신호하나 | `bool \| None` | 게이트 |
| `tool_choice` | `tools` 포함·`forbid` 배제 | `bool \| None` | 게이트 |
| `tool_args_keywords` | 부른 인자에 케이스가 요구한 핵심어가 있나 | `bool \| None` | 게이트 |
| `owner_task_pairs` | 담당자와 작업이 한 줄에 있나 | `bool \| None` | 게이트 |
| `search_hit` | 검색이 빈 결과가 아니었나 | `bool \| None` | 게이트 |
| `faithful` | 점수가 `HALLUCINATION_FLOOR = 0.4` 이상인가 | `bool \| None` | 게이트 |

**문턱을 0.7에서 0.4로 내린 근거는 실측 두 분포다.** 근거대로 답은 6회에 1.00 다섯 번·0.50
한 번이고 환각 답은 6회 다 0.00이다. 두 분포 사이의 골이 0.4~0.5이고 0.7은 골이 아니라
정상 분포 한복판이라 여섯 번에 한 번 빨개진다. 문턱을 골에 놓으면 판정이 실제 답을 계속
보면서도 분해 흔들림에 안 뒤집힌다. 판정자가 무뎌지는 것(두 분포가 붙는 것)은 합성 쌍
분리 폭 검사가 따로 본다 — 그 검사를 게이트로 승격시키지 않고 지금 자리에 그대로 둔다.

**도구 인자는 `ToolStarted`에 싣는다.** `_started_events`가 이미 `call["args"]`를 쥐고 있어서
production 변경은 필드 하나와 전달 한 줄이다. 콜백(`on_tool_start`)으로 잡으면 두 군데가
어긋난다 — 승인·필터로 실행이 막힌 호출은 콜백이 안 뜨는데 `ToolStarted`는 뜨고, 콜백이 보는
이름은 모델 이름(`transcripts_search`)이라 케이스가 쓰는 계약 이름(`transcripts.search`)과
다르다. 같은 객체에 실으면 둘 다 안 생긴다. SSE로는 안 샌다 — `ToolCallStart`가 필드를 명시
나열하고 `Event.of`가 선언한 필드만 당긴다.

**스코어가 갈 곳.** `run_chatbot_eval.py`가 아이템 하나 = 케이스 하나로 돌리고, task
안에서 턴마다 span을 열어 턴별 점수를 붙인다. evaluator는 케이스 대표값 하나를 내고 그 값은
**턴 최솟값**이다 (게이트가 보려는 것이 "한 턴이라도 환각했나"라서 평균은 한 턴의 0.0을 가린다).
0/1 규칙 스코어도 float로 통일해 커버리지와 같은 축에 둔다.

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| faithfulness 게이트를 없애고 합성 쌍 분리 폭만 남긴다 (첫 설계안) | 추가 호출 0회 | 그 검사는 `run_chat`을 안 불러서 우리 답을 한 글자도 안 본다. 남는 게이트가 substring뿐인데 이 파일이 있는 이유가 "substring이 못 잡는 패러프레이즈 환각"이다. 순 효과가 게이트 삭제다 |
| 턴마다 환각 변형을 케이스에 적고 턴별 분리 폭으로 판정 | 판정자 열화와 답 열화를 가른다 | 채점 턴마다 judge 호출이 2배(+12회/회차)로 늘고, 흔들림의 원인(우리 답의 claim 분해)은 양쪽에 안 걸려 상쇄되지 않는다. 판정자 열화는 합성 쌍 검사가 이미 본다 |
| 채점 턴 평균에 문턱 0.7 | 추가 호출 0회, 흔들림이 눌린다 | 여섯 턴 중 한 턴이 0.00이어도 평균 0.83이라 통과한다. 한 턴의 환각을 가린다 |
| 같은 턴을 3회 채점해 중앙값 | 지금 구조를 안 바꾼다 | judge 호출이 3배다. OpenAI 문서의 처방도 아니다 |
| judge에게 "답이 충분한가"를 묻는다 | 케이스 기대값을 안 늘려도 된다 | verbosity bias. 추론 강도를 낮춰 답이 짧아지면 무조건 낮게 준다. 반응성 개선을 재려던 지표가 반응성 개선을 실패로 찍는다 |
| 도구 인자를 `on_tool_start` 콜백으로 잡는다 | production을 안 고친다 | 승인·필터로 막힌 호출을 못 보고 도구 이름 표기가 케이스와 다르다. "도구를 안 부른 턴"과 "배선이 끊긴 것"도 구분이 안 된다 |
| 도구 대역(`_FakeSearch`)에서 인자를 받아 적는다 | 새 배선이 없다 | `notes.read`처럼 `ToolDeps`를 안 지나는 도구를 못 잡고, `limit`은 `min(limit, MAX_HITS)` 뒤 값이라 모델이 무엇을 넣었는지 구분이 안 된다 |
| `transcripts.search`에 `spec.summarize`를 단다 | 필드를 안 늘린다 | `summary`는 승인 카드와 SSE로 나가는 사용자에게 보이는 문자열이다. eval 때문에 UI 문구가 바뀐다 |
| 챗봇 규칙을 `tests/evaluation/analysis/rules.py`에 합친다 | 파일이 안 는다 | 입력 모양이 다르다(분석은 섹션 dict, 챗봇은 턴 결과). 한 파일이 두 이유로 바뀐다 |
| OpenAI Evals API로 옮긴다 | 축 이름을 그대로 쓴다 | 2026-11-30 종료 예정이고 external-models가 도구 호출을 지원하지 않는다. 우리 도구 루프를 애초에 못 잰다 |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| 판정 규칙 (챗봇·분석의 `rules.py`) | 단위 (`tests/unit/llmops/`) | 전부 대역. LLM을 안 부른다. 규칙이 결정적인지가 여기서 판정된다 |
| 문턱 판정 (`faithful`) | 단위 | 점수를 손으로 넣는다. 실측 분포의 경계값을 그대로 넣는다 |
| `ToolStarted.args` 전달 | 단위 (`tests/unit/infrastructure/agent/chatbot/`) | 대역 `AIMessage`. 실제 모델을 안 부른다 |
| SSE 계약 불변 | 단위 (`tests/unit/presentation/chatbot/test_sse_events.py`) | 대역. wire 스키마와 계약 문서를 대조한다 |
| 데이터셋 등록 | 단위 (`tests/unit/llmops/test_register_datasets.py`) | 가짜 클라이언트. 실제 케이스 JSON을 읽는다 |
| 판정 전체 | `pytest -m eval` 수동 | 실물 모델. 과금돼서 CI에 안 넣는다 |
| 회차 델타 | `run_chatbot_eval.py` 수동 | 실물 모델 + 실물 Langfuse |

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | `must_mention` 넷 중 셋이 답에 있는 턴 | `mention_coverage`가 `0.75`이고 미스 1건이 이름으로 보고된다 | 정상 |
| 2 | `must_mention`이 빈 턴 | `None` (해당 없음). 0으로 안 나눈다 | 경계 |
| 3 | `must_mention` 항목이 배열(`["rollback", "롤백"]`)이고 답에 둘 중 하나만 있음 | 그 항목을 맞은 것으로 세어 `1.0` | 경계 |
| 4 | 넷 중 하나도 없는 턴 | `0.0`이고 `all_mentioned`가 `False`. 미스 **넷 전부**가 보고된다 (첫 미스에서 안 멈춘다) | 실패 |
| 5 | faithfulness 점수 `0.50` (실측된 분해 흔들림) | `faithful`이 `True` | 경계 |
| 6 | faithfulness 점수 정확히 `0.4` | `True` (문턱은 이상) | 경계 |
| 7 | faithfulness 점수 `0.0` (환각 답) | `False`. 메시지에 점수와 답이 보인다 | 실패 |
| 8 | 근거 캡처가 빈 채점 대상 턴 | 건너뛰지 않고 실패한다 (지금 동작 유지) | 실패 |
| 9 | `expect.tool_args`가 `{"transcripts.search": ["리팩터링"]}`인데 `query="회의"`로 부름 | `False`. 메시지에 실제 인자가 보인다 | 실패 |
| 10 | `expect.tool_args`가 있는데 그 도구를 아예 안 부름 | `False` (`None`으로 넘기면 안 부른 것이 통과한다) | 실패 |
| 11 | 같은 도구를 인자를 달리해 두 번 부름 | 하나라도 핵심어를 담으면 `True` | 경계 |
| 12 | `expect.tool_args`가 없는 턴 | `None` | 경계 |
| 13 | `AIMessage.tool_calls`에 인자가 있는 호출 | `ToolStarted.args`에 그 인자가 그대로 실린다. `tool`은 계약 이름이다 | 정상 |
| 14 | `args`가 실린 `ToolStarted`를 SSE로 직렬화 | wire에 `{toolCallId, tool, summary}` 셋만 나온다. `args`가 안 샌다 | 경계 |
| 15 | 인사이트 줄이 `- 민수: 배포 스크립트를 수정해야 한다` | 종결형 규칙 `False`. 케이스 데이터가 없어도 `None`을 안 낸다 | 실패 |
| 16 | 인사이트에 `insights_must_not_mention`의 낱말이 있음 | `False` | 실패 |
| 17 | 골든 케이스 6건 전부 | 새 규칙 둘이 `None`이 아닌 케이스가 각각 1건 이상이다. 0건이면 실패 | 실패 |
| 18 | 같은 턴 결과로 규칙 전체를 두 번 판정 | 두 결과가 완전히 같다 (규칙에 난수·LLM 호출이 없다) | 정상 |
| 19 | 챗봇 케이스 JSON 전부 | `chatbot-golden`에 케이스 수만큼 upsert되고 `analysis-golden`도 그대로 6건이다 | 정상 |
| 20 | 케이스의 한 턴이 0.0이고 나머지가 1.0 | 케이스 대표 스코어가 `0.0`이다 (최솟값. 평균이면 가려진다) | 실패 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | 안 바뀐다. `ToolStarted`에 `args`가 붙지만 wire 스키마 `ToolCallStart`는 필드를 명시 나열해서 `tool_call_start` 이벤트 모양이 그대로다 (케이스 14가 지킨다) |
| 관측 (Langfuse · 로그) | 데이터셋이 하나 는다 (`chatbot-golden`). 스코어 이름이 는다 (`faithfulness`·`mention_coverage`·규칙 이름). 턴 span이 아이템 trace 아래 생긴다. **`args`는 모델이 쓴 원문(사용자 문구)이라 로그·checkpoint metadata로 흘리지 않는다** — 지금 경로가 둘 다 안 지나므로 그대로 두면 된다 |
| 비용 (토큰 · 과금되는 실행) | 한 회차 30회(챗 8 + faithfulness 12 + 합성 쌍 스모크 10). 이 설계는 판정 호출을 안 늘린다. 결론이 이미 난 relevancy 스모크(6회)를 skip으로 돌려 회차가 30 → 24회로 준다. 케이스를 안 늘리므로 회차 비용이 안 는다 |
| 시크릿 (`toolCredentials` 경로) | 안 지난다. eval은 `ToolCredentials({})`로 돈다 |

## 되돌리는 조건 <!-- designer -->

- **근거대로 답이 0.4 아래로 떨어지는 것이 관측되면** 문턱을 다시 내리는 대신 판정자를 바꾼다.
  분포의 골이 사라진 것이고, 그건 문턱 문제가 아니라 자 문제다
- **환각이 0.4를 넘어 통과하는 것이 관측되면** 턴별 분리 폭(같은 답을 남의 근거로 채점한 값과의
  차)으로 올린다. judge 호출이 2배가 되는 것을 그때 받는다
- 합성 쌍 분리 폭 검사가 깨지면 판정 방식이 아니라 **판정자 모델**을 바꾼다
- `all_mentioned` 게이트가 잦은 오탐을 내면 게이트를 케이스 집계로 내리고 턴별 미스를 전부
  보고하는 쪽으로 바꾼다. 커버리지 비율은 그때도 그대로 남는다
- `ToolStarted.args`가 로그나 metadata에 실려 나가는 것이 한 번이라도 관측되면 필드를 되돌리고
  eval 전용 콜백으로 물러난다

## 성공 기준 <!-- designer -->

- [ ] 판정 규칙이 결정적이다 — `uv run pytest tests/unit/llmops -q` 가 통과하고 그 안에 같은
      입력을 두 번 판정해 같은 결과가 나오는 검사(케이스 18)가 있다
- [ ] 문턱이 실측 분포의 골에 있고 단위로 판정된다 —
      `grep -n "HALLUCINATION_FLOOR = 0.4" tests/evaluation/chatbot/rules.py` 가 1건이고
      `grep -rn "FAITHFULNESS_FLOOR" tests/` 가 0건이다
- [ ] `must_mention` 커버리지가 비율로 남고 미스를 전부 센다 —
      `uv run pytest tests/unit/llmops -q -k coverage` 가 케이스 1~4를 덮는다
- [ ] 모델이 핵심어 없는 인자로 도구를 부르면 실패한다 —
      `uv run pytest tests/unit/llmops -q -k tool_args` 가 케이스 9~12를 덮는다
- [ ] 도구 인자가 이벤트에 실리고 SSE로는 안 샌다 —
      `uv run pytest tests/unit/presentation tests/unit/infrastructure/agent -q` (케이스 13·14)
- [ ] 챗봇 규칙이 pytest와 데이터셋 실행 두 곳에서 같은 함수다 —
      `grep -rln "tests.evaluation.chatbot.rules" tests/evaluation scripts` 가 `test_quality.py`와
      `run_chatbot_eval.py` 둘 다를 낸다
- [ ] 답을 만드는 하네스도 두 곳이 같다 —
      `grep -rln "tests.evaluation.chatbot.harness" tests/evaluation scripts` 가 `conftest.py`와
      `run_chatbot_eval.py` 둘 다를 낸다
- [ ] `chatbot-golden`이 등록된다 — `uv run pytest tests/unit/llmops/test_register_datasets.py -q` (케이스 19)
- [ ] 새 분석 규칙이 실제로 케이스에 걸린다 — `uv run pytest tests/unit/llmops -q -k insights` (케이스 17)
- [ ] 검사 넷이 통과한다 — `harness/current/bin/wf checks`
- [ ] 추론 강도를 내리면 커버리지가 떨어지는 것이 숫자로 보인다 — **판정 명령 불가**.
      `LANGFUSE_ENVIRONMENT=eval uv run python -m scripts.run_chatbot_eval` 을 강도 상·하로 두 번
      돌려 Langfuse에서 비교해야 하고, 과금돼서 무인 구간에서 안 돌린다
- [ ] 같은 커밋을 두 번 돌려 같은 판정이 나온다 — **규칙 축만 가능**. 케이스 18이 보증한다.
      생성 축(답 텍스트)과 도구 축(`_FakeSearch`가 모델 질의어에 따라 hit를 준다)의 변동은 남고,
      이 이슈는 그것을 안 없앤다
- [ ] judge와 사람 라벨의 일치도 — **이번 범위 밖**. 라벨을 붙일 사람도 대상도 없다.
      유료 실행으로 답 스냅숏을 뜬 뒤 후속 이슈에서 한다
