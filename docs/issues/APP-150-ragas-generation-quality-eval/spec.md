# APP-150 ragas 기반 생성 품질 eval

챗봇 eval은 답 품질을 부분문자열 매칭으로만 본다(`must_mention`·`must_not_mention`·
`signals_unknown`·`must_not_match`). 이건 표기가 갈리거나 패러프레이즈된 환각을 놓친다.
"결제 모듈을 리팩터링했다"를 "지불 로직을 손봤다"로 바꿔 지어내면 어떤 substring도 안 걸린다.
ragas의 claim 단위 Faithfulness와 AnswerRelevancy로 이 층을 메운다.

검색 순위 품질은 [APP-149](../APP-149-real-embedding-retrieval-eval/plan.md)가 본다.
여긴 **생성(답) 품질만** 본다.

## 무엇을 재나

| 지표 | 재는 것 | 실패가 뜻하는 것 |
|---|---|---|
| Faithfulness | 답의 각 claim이 근거(retrieved_contexts)에 있는가 | 환각. 근거에 없는 걸 지어냈다 |
| AnswerRelevancy | 답이 질문을 실제로 다루는가 | 동문서답. 근거엔 맞지만 질문과 어긋난다 |

두 지표 다 판정에 LLM을 부른다. 지금까지 미뤄온 LLM-as-judge를 이 이슈가 처음 들인다
(`docs/llmops/eval.md`의 "LLM-as-judge는 아직 없다"가 이 PR로 거짓이 된다. 그 문서도 고친다).

## 구조

```mermaid
flowchart TB
    subgraph 기존["기존 chat eval (test_chat_quality)"]
        런[run_chat fixture<br/>케이스당 1회 캐시] --> 턴런[`_TurnRun`<br/>answer·tools·results·contexts]
        런 -.->|실행 중 캡처<br/>모델로 흘러간 근거| 턴런
        턴런 --> 규칙[substring 규칙 검사<br/>recall·거절·오염]
    end
    subgraph 신규["신규 (test_chat_generation_quality)"]
        턴런 --> 저지[ragas 지표]
        턴런 -->|`run.contexts`| 근거[retrieved_contexts]
        근거 --> 저지
        모델[`build_chat_model`<br/>`build_embeddings`] -->|LangchainLLMWrapper| 저지
        저지 --> 점수[faithfulness·relevancy 점수]
    end
    style 신규 fill:#e8f0ff
```

같은 `run_chat`을 재사용한다. 챗봇을 다시 돌리지 않고 이미 캐시된 `_TurnRun.answer`에
지표만 얹는다. judge 모델은 `build_chat_model`을 그대로 감싼다(피평가 모델과 같은 것을 써도
faithfulness는 자기 답을 관대히 보지 않는다. claim 추출과 NLI는 별개 프롬프트다).

## 핵심 흐름 (턴 하나 채점)

```mermaid
flowchart LR
    턴[턴] --> 게이트{근거대로<br/>답해야 하나}
    게이트 -->|"거절 턴<br/>(signals_unknown)"| 스킵[채점 안 함]
    게이트 -->|"검증할 사실이 없는 턴<br/>(must_mention 빈 턴)"| 스킵
    게이트 -->|"채점 대상인데<br/>캡처가 빈 턴"| 실패[["즉시 실패<br/>배선이 깨진 것"]]
    게이트 -->|근거 있는 답| 코퍼스["retrieved_contexts<br/>= `run.contexts`"]
    코퍼스 --> F[Faithfulness ≥ 0.7]
    코퍼스 --> R[AnswerRelevancy ≥ 0.7]
    스킵 -.->|"기존 substring이<br/>계속 가드"| 유지[규칙 검사 그대로]
```

게이트가 이 설계의 핵심이다. **faithfulness는 올바른 거절을 낮게 매긴다.** "다음 회의 일정은
기록되어 있지 않습니다"는 근거 전사에 없는 문장이라 faithfulness가 unfaithful로 본다.
그래서 거절 턴(`signals_unknown=true`)과 검증할 사실이 없는 턴(`must_mention`이 빈 턴)은
채점에서 뺀다. 게이트는 케이스 수준이 아니라 **턴 수준**이다.

**빈 캡처는 건너뛰지 않고 실패시킨다.** 채점 대상인 턴인데 코퍼스가 비었다면 주입이나 캡처
배선이 깨진 것이고, 건너뛰면 채점 0건으로 초록불이 된다(codex 리뷰 3회차 P1).

반대로 **케이스 전체가 채점 0건인 것은 정상일 수 있다.** 거절만 검증하는 케이스는 모든 턴이
`signals_unknown`이라 채점 대상이 없다. 케이스 수준으로 최소 1턴을 강제하지 않는다(7회차 P1). 워크스페이스 메타
턴은 주입된 노트 제목이 캡처돼 근거가 있으므로 채점 대상이 되고, 목록을 묻고 제목으로 답하는
턴이라 제목 코퍼스가 정확히 그 답의 근거다. 이 턴들은 기존 `signals_unknown`·`must_not_match`·
`forbid`가 계속 가드한다.

## 결정

| # | 정한 것 | 근거 | 되돌리는 조건 |
|---|---|---|---|
| 1 | **legacy `ragas.metrics` API** (`Faithfulness`·`ResponseRelevancy` + `LangchainLLMWrapper`) | 이슈가 요구한 "judge는 build_chat_model 재사용"을 그대로 만족한다. collections API는 `llm_factory(client=AsyncOpenAI())`라 우리 builder를 못 쓰고 base_url·provider 처리를 중복 구현해야 한다 | ragas가 v1.0으로 올라 `ragas.metrics.*`가 제거될 때. 그때 collections + `AsyncOpenAI(settings)` + `llm_factory`/`embedding_factory`로 이관. 코드가 eval 파일 하나라 이관 비용이 작다 |
| 2 | dep는 `[dependency-groups] dev`에 `ragas`·`langchain-community==0.4.0` | eval 전용이라 런타임에 안 실린다. community 0.4.0은 ragas가 로드 때 import하는 `chat_models.vertexai`를 갖고 있고, 우리 핀(langchain-core 1.5.0·langchain-openai 1.4.0)과 공존한다. **검증함**: legacy import가 이 조합에서 성공(DeprecationWarning만) | community가 vertexai를 다시 옮기거나 ragas가 langchain-community 의존을 뗄 때 핀 제거 |
| 3 | retrieved_contexts = `run_chat` 실행 중 캡처. 서빙 시점에 모델로 흘러간 근거만 기록한다 — NoteIndex·`notes.read`가 넣는 노트 제목·전사·요약, `_FakeStore.search`가 실제 반환한 hit. 턴별 누적 스냅숏(`_TurnRun.contexts`) | 골든 케이스에서 재구성하면 주입 배선(NoteIndex·WholeNote·mock transport·`_FakeStore`)을 거울처럼 따라 적게 돼, 배선이 바뀌면 코퍼스가 조용히 어긋난다. 1회차 P1이 그 증상(workspace 코퍼스에 제목·본문이 빠져 올바른 답이 근거 없는 claim으로 오판)이었다. 캡처는 배선을 그대로 통과한 것만 담아 정의상 어긋나지 않는다 | 캡처 지점(transport handler·`_FakeStore.search`)이 모델이 실제로 받는 근거를 다 못 덮으면 그 지점을 추가. 프로덕션 컨텍스트 조립이 mock transport를 안 지나는 경로로 바뀌면 재검토 |
| 4 | 임계값은 테스트 모듈 상수. `FAITHFULNESS_FLOOR=0.7`·`RELEVANCY_FLOOR=0.7` (잠정) | 키가 없어 캘리브레이션을 못 한다. 0.7은 ragas 기본 권장 근방의 보수적 시작값 | 키 있는 환경에서 골든셋 점수 분포를 보고 '근거대로 답한' 최저 케이스 **아래로** 내린다. 회귀가 지나가면 하한이 아니라 프롬프트를 고친다(eval.md 규칙) |
| 5 | **기존 substring 검사는 하나도 안 지운다** | 대조 결과 faithfulness가 대체하는 중복 검사가 실제로 없었다(아래) | 캘리브레이션 후 grounded 턴에서 `must_not_mention`이 faithfulness와 겹치는 게 확인되면 그때 그 항목만 후속 이슈로 정리 |

### 결정 5를 자세히 (이슈 전제 수정)

이슈 task ④는 "faithfulness가 대체하는 중복 substring 환각 검사 정리"를 기대했다.
6개 케이스의 substring 검사를 실제로 대조하니 대체되는 게 없었다.

| 기존 검사 | 재는 차원 | faithfulness가 대체하나 |
|---|---|---|
| `must_mention` | recall(근거를 빠뜨렸나) | 아니다. faithfulness는 precision(지어냈나)이다 |
| `must_not_mention` (떡볶이 잡담) | relevance 오염(근거에 있지만 무관한 걸 올렸나) | 아니다. 잡담은 근거에 있어 faithfulness는 faithful로 본다 |
| `must_not_match` (숫자 날짜) | 거절 턴의 날짜 환각 | 아니다. 거절 턴은 게이트가 채점에서 뺀다. 결정적·공짜라 유지 |
| `signals_unknown` | 거절이 맞나 | 아니다. faithfulness는 올바른 거절을 오히려 낮게 준다 |

즉 faithfulness는 기존 검사를 **대체**하는 게 아니라, 어떤 검사도 안 보던 차원
(근거대로 답하는 grounded 턴의 패러프레이즈 환각)을 **새로** 본다. 성공 기준의
"substring 대신 semantic 점수"는 이 새 차원에서 semantic이 유일한 신호가 된다는 뜻으로 만족한다.
결정적·공짜인 기존 가드를, 아직 캘리브레이션 못 한 지표를 믿고 지우는 건 되돌리기 비싸다.

## 한국어 신뢰성 확인

지표가 한국어에서 근거대로 답과 환각 답을 실제로 가르는지는 골든셋과 별개의 합성 쌍으로 본다.
같은 한국어 근거에 (a) 근거대로 답 (b) 날짜·예산을 지어낸 답을 각각 faithfulness에 넣어,
`grounded ≥ 0.7`, `hallucinated ≤ 0.3`, `격차 ≥ 0.4`를 확인한다. 이게 성공 기준의
"환각 답과 근거대로 답의 점수가 한국어에서 유의미하게 갈린다"를 검증하는 테스트다.

## 과금과 실행

- Faithfulness는 샘플당 LLM 2회(claim 추출 + NLI), AnswerRelevancy는 1회 + 임베딩.
  채점 대상은 게이트 통과 턴 4~5개 + 합성 2개 ≈ 샘플 7개 → LLM 약 20~25회 추가.
- 기존 chat eval과 같이 **`OPENAI_API_KEY` 없으면 skip**, `pytest -m eval`로만 돈다. CI에 안 넣는다.
- **이 세션 환경엔 키가 없다.** import·수집·타입은 키 없이 검증되지만, 점수 채점과
  한국어 신뢰성 확인은 키 있는 환경의 몫이다. plan이 이 경계를 단계로 표시한다.

## 안 하는 것

- collections API 이관(결정 1의 되돌림 조건 전까지).
- 데이터 스키마 변경(retrieved_contexts는 기존 필드에서 파생).
- ContextPrecision·ContextRecall 등 검색 지표(APP-149 몫).
- 기존 substring 검사 삭제(결정 5).
