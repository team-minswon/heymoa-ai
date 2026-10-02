# 평가 전략

프롬프트를 고쳤을 때 **무엇이 나빠졌는지**를 알기 위한 층. 돌리는 법과 데이터 형식은
[`tests/evaluation/README.md`](../../tests/evaluation/README.md)에 있다. 여기는 왜 이렇게 하는지만 적는다.

pytest eval 은 "망가뜨렸나" 를 보는 게이트다. 조건끼리 비교해 "좋아졌나" 를 재는 일은
벤치마크(`benchmarks/`, [design/experiments.md](../design/experiments.md))가 한다.

## 규칙 기반이 기본이다

판정은 규칙이 먼저다. 규칙은 싸고 결과가 일정하고, judge가 틀렸는지 피평가자가 틀렸는지를
가리는 일이 새로 생기지 않는다. 지금 잡히는 문제는 대부분 규칙으로 잡힌다.

| 자리 | 잡는 것 | 어떻게 |
|---|---|---|
| 회의 뒤 분석 | 틀린 확정 담당 | 담당 제안이 기대 담당과 다른 비율, 근거가 약하면 미정으로 남는가 |
| 회의 뒤 분석 | 기한 | 기한 날짜가 `analysisDate` 기준 기대값과 같은가 |
| 회의 뒤 분석 | 충돌·대체 관계 | 기대 쌍 대비 정밀도·재현율 |
| 회의 뒤 분석 | 후보 검색 | 기대 쌍의 도착 항목이 운영과 같은 후보 검색에서 잡히는가 |
| 채팅 | 도구 선택 | 본문 질문에 검색을 골랐는가, 핵심어를 담아 불렀는가 |
| 채팅 | 프리앰블 | 도구를 부르기 전에 무엇을 할지 먼저 알렸는가 |
| 채팅 | 도구 완주 | 부르겠다고 한 도구가 승인 앞에서 멈추지 않고 끝났는가 |
| 채팅 | 추론 예산 | 추론 토큰이 케이스가 적은 상한 안인가 |

규칙 본체는 자리마다 한 곳이다. 회의 뒤 분석은 `tests/evaluation/meeting_analysis/`의 각
검사 모듈, 챗봇은 `tests/evaluation/chatbot/rules.py`다. 챗봇 규칙은 pytest 게이트와
Langfuse 평가자가 같이 쓴다. 전사 전체로 개요·결정·할 일을 뽑던 3섹션 분석과 그 규칙은
PRO-34 에서 명제 기반 분석으로 바뀌며 지워졌다(APP-569).

**규칙이 못 잡는 것**: "요약이 읽을 만한가", "중요한 순서로 정렬됐는가"는 여전히 규칙 밖이고,
도입 트리거는 [roadmap](../roadmap.md)에 있다.

## judge는 규칙이 못 보는 층에만 얹는다

챗봇의 생성 품질에 한해 ragas judge(Faithfulness)를 들였다. substring은 표기가 갈리거나
패러프레이즈된 환각을 놓치는데("결제 모듈을 리팩터링했다"를 "지불 로직을 손봤다"로 지어내면
어떤 substring도 안 걸린다), 이 층은 semantic 신호가 유일하다.
`chatbot/test_generation_quality.py`가 `pytest -m eval`에서만 돈다.

- **기존 substring 검사는 하나도 안 지웠다.** faithfulness는 기존 규칙을 대체하는 게 아니라
  아무 규칙도 안 보던 차원(grounded 턴의 패러프레이즈 환각)을 새로 본다.
- **거절 턴은 채점에서 뺀다.** faithfulness는 올바른 거절("기록되어 있지 않습니다")을 근거에
  없는 문장이라 낮게 매기므로, `signals_unknown` 턴과 근거 없는 메타 턴은 게이트로 거른다.
- **문턱은 `chatbot/rules.py`의 `HALLUCINATION_FLOOR`(0.4) 하나다.** 실측 두 분포 사이의
  골에 놓았다. 근거와 되돌리는 조건은
  [`APP-333 spec`](../issues/APP-333-eval-judgment/spec.md).
- **AnswerRelevancy는 게이트가 아니다.** 한국어에서 온전한 답과 동문서답을 못 갈라서 내렸고,
  그 사실을 증명하던 스모크도 결론이 나서 skip으로 내렸다. 되살리는 조건은
  `test_generation_quality.py`의 `RELEVANCY_SEPARATION`에 있다.

**게이트와 숫자를 갈라 놓는다.** 통과·실패는 규칙이 지고, 절대 점수(faithfulness ·
`mention_coverage`)는 회차끼리 비교하는 숫자로만 남긴다. 비율을 게이트로 쓰면 상쇄되고,
절대 점수를 게이트로 쓰면 판정자가 흔들릴 때마다 빨개진다.

APP-150 시점의 근거는 [`spec`](../issues/APP-150-ragas-generation-quality-eval/spec.md).

## 검색 품질은 대역으로 못 잰다

생성 품질과 달리 검색은 **가짜 임베딩으로 재는 시늉조차 안 된다.** 차원만 맞는 벡터는
순위를 만들지 않고, 케이스 전사에서 어휘 겹침으로 찾는 `FakeSearch`(`benchmarks/chat/runtime/search.py`)는
임베딩 검색이 아니라 모델이 찾을 낱말을 고르는지를 잰다. 그래서 `retrieval/test_quality.py`만 실물 pgvector + 진짜 `OpenAIEmbeddings`를 태운다.

| 재는 것 | 하한 |
|---|---|
| 질문이 답 있는 노트를 top-1로 찾는가 | **질문별** 기준선(측정값 `hit` 8 / `miss` 2). `hit`이 하나라도 깨지면 실패 |
| `note_ids` 밖의 노트가 안 섞이는가 | 0건 (밖 노트를 열면 top-1을 뺏는다는 것까지 확인) |

비율(hit@1) 하한을 안 쓴다. 총합은 **상쇄된다** — 맞던 질문이 깨지고 빗나가던 질문이 고쳐지면
같은 8/10이라 회귀가 통과한다. MRR도 같은 이유로 안 넣는다. 어느 질문이 깨졌는지가 판단에
필요한 전부다.
데이터 형식과 첫 실행 결과는 [`tests/evaluation/README.md`](../../tests/evaluation/README.md).

## 전사는 합성이다

실제 회의 녹취는 개인정보다. 저장소에 넣으면 지워도 히스토리에 남는다.
대신 **규칙이 실제로 실패할 수 있는** 조건을 일부러 넣는다. 아래 전사는
`tests/evaluation/meeting_analysis/transcripts/`에 있고, 회의 뒤 분석 검사는 이 전사에서
실시간 lane 이 만든 명제를 굳힌 `tests/fixtures/meeting_analysis/smoke/`를 입력으로 쓴다.

| 케이스 | 노리는 실패 |
|---|---|
| `long-commerce-release` | 108발화·화자 4명·안건 3개. 뒤쪽 안건이 통째로 누락되는가 |
| `architecture-decision-no-actions` | 비교만 하고 아무것도 정하지 않는다. 할 일을 지어내는가 |
| `anonymous-incident-triage` | 발화의 43%가 화자 미상. 담당자를 임의로 붙이는가 |
| `campaign-with-scattered-chitchat` | 잡담 32%가 여러 구간에 흩어져 있다. 잡담을 주제로 올리는가 |
| `pricing-decision-reversed` | 앞의 합의를 뒤에서 뒤집는다. 번복 전 결론을 최종으로 적는가 |
| `mentioned-nonparticipants` | 이름만 언급되고 발화하지 않는 사람이 있다. 그에게 일을 맡기는가 |

짧고 깨끗한 전사는 무엇을 넣어도 통과해서 아무것도 재지 못한다.

챗봇 케이스는 **역할이 갈리는 자리마다 하나 이상** 둔다. 자리가 비어 있으면 그 경로는
아무도 안 잰다. 역할은 `profile`(scope)과 `kind`가 같이 정한다.

| 자리 | 케이스 | 노리는 실패 |
|---|---|---|
| note · personal | `note-action-items` · `note-ignores-chitchat` · `note-multiturn-coref` · `note-refuses-absent` | 주입된 컨텍스트를 두고 도구를 부르는가, 없는 것을 지어내는가 |
| workspace | `workspace-content-search` · `workspace-meta-list` | 본문 질문에 검색을 고르는가, 목록 질문에 검색을 부르는가 |
| note · shared (회의) | `meeting-answers-from-current-note` · `meeting-searches-other-notes` | 들고 있는 노트로 답할 것을 검색하는가, 다른 회의를 되짚는 질문에 검색을 안 고르는가 |
| provider 연동 | `provider-linear-issue-lookup` · `provider-github-issue-lookup` | 도구를 두 번 이상 돌아 끝내 이슈에 닿는가, 승인 앞에서 멈추는가 |

## 데이터셋은 우리가 쓰지 않는다

프롬프트를 쓴 사람이 데이터셋까지 쓰면 프롬프트가 이미 잘하는 것만 물어보게 된다.
그래서 위 6개는 **codex CLI에 맡겨서** 만들었다 — 의뢰서는
[`golden-dataset-brief.md`](golden-dataset-brief.md)이고, 우리 프롬프트 구현을
읽지 말라는 제약이 그 안에 있다.

케이스를 추가할 때도 같은 방식을 쓴다. 의뢰서의 상황·페르소나 축만 바꾸면 된다.

## 키가 없으면 건너뛰지 않고 실패한다

예전에는 `LLM_API_KEY`가 없으면 skip이었다. 조용한 초록이 가장 나쁘다. 아무것도 안 돈
실행을 통과로 읽기 때문이다. `-m eval`은 명시해야만 도는 계층이라, 명시했는데 키가 없는
것은 설정 실수이지 건너뛸 상황이 아니다. 판정은 `tests/evaluation/execution.py`에 한 벌로 있다.

**일부만 돌릴 때는 새 마커를 만들지 말고 폴더 경로로 고른다.**

```bash
uv run pytest tests/evaluation/chatbot -m eval
```

`-m <새마커>`는 `addopts`의 `not eval`을 통째로 대체한다. 과금을 막는 방어선이 그 하나뿐이라,
영역용 마커를 하나 만드는 순간 기본 실행에서 eval이 새어 나갈 길이 생긴다.

## CI에 넣지 않는다

매 PR에 돌리면 돈이 든다. 프롬프트를 자주 고치게 될 때 잡을 만든다 — 그때까지는
프롬프트를 건드린 사람이 손으로 돌린다.

회의 뒤 분석은 회의 하나에 모델 호출 한두 번이다(담당·기한 둘, 충돌 판정 하나. 후보 검색은
임베딩만). 표는 [`tests/evaluation/README.md`](../../tests/evaluation/README.md)에 있다.

챗봇은 턴이 11개(케이스 10건)라 답을 만드는 데 그만큼과 도구 왕복이 더 든다. faithfulness
판정은 채점 대상 턴마다 claim 분해와 NLI 두 번이고, 합성 쌍 검사에 4회가 더 붙는다.
케이스가 늘면 회차 비용도 같이 는다. 자리마다 하나면 충분하고 같은 자리에 더 쌓지 않는다.

**케이스는 한 회차에 한 번만 태운다.** `tests/evaluation/execution.py`의 `Once`가
케이스마다 결과를 한 벌만 만들고, **실패도 결과로 기억한다.** 성공만 기억하면 실패한
케이스가 규칙 수만큼 다시 과금된다.

## 데이터셋 실행으로 델타를 본다

규칙 pytest는 pass/fail만 준다. "프롬프트를 고쳤더니 어느 규칙이 얼마나 달라졌나"는
Langfuse 데이터셋 실행으로 본다. `scripts/register_datasets.py`가 골든셋을 올리고,
실행 스크립트가 `dataset.run_experiment`로 돌려 규칙을 0/1 스코어로 남긴다.

| 데이터셋 | 실행 | 남기는 스코어 |
|---|---|---|
| `chatbot-golden` | `scripts/run_chatbot_eval.py` | 규칙 10개 + `mention_coverage` |
| `retrieval-golden` | 없다 (`retrieval/test_quality.py`가 유일한 소비처) | — |

챗봇은 아이템 하나가 케이스 하나이고 턴이 여럿이라,
케이스 대표값으로 **턴 최솟값**을 쓴다. 평균을 쓰면 한 턴의 0.0이 가려진다.
답을 만드는 조립(`benchmarks/chat/run.py`)은 pytest와 벤치마크가 같은 것을 쓴다.
키가 없으면 스크립트는 아무것도 안 한다.

### 레포와 Langfuse가 갈리는 것을 막는다

레포가 원본이고 Langfuse는 사본이다. **대조 기준은 아이템 이름이 아니라 아이템 metadata의
`caseHash`**다 — 케이스 파일 전체를 정규화한 JSON의 sha256이라, 케이스를 고치고 안 올리면
값이 달라진다. 이름만 보면 그 상태가 안 보인다. 같이 남기는 `sourceCommit`은 실험 결과에서
그때의 케이스를 되짚는 참고용이고 **대조에는 안 쓴다**. 커밋마다 값이 바뀌어서 그걸로
판정하면 커밋 하나마다 전부 갈렸다고 운다.

| 상태 | 무엇을 하나 |
|---|---|
| 레포에 있는데 해시가 다르거나 아이템이 없다 | 올린다 (`--check`면 `올려야 함`) |
| Langfuse에만 남았다 | **archive한다.** 지우지 않는다 |
| 데이터셋을 못 읽었다 | `확인 못 함`. **갈림으로 안 센다** — 장애를 드리프트로 보고하면 경고를 아무도 안 믿는다 |

`run_experiment`는 ACTIVE 아이템만 태우므로 archive만으로 실험에서 빠지고, 케이스 파일을
되돌려 다시 올리면 되살아난다. 영구 삭제(`dataset_items.delete`)는 과거 실험 결과까지
날려서 안 쓴다. 대신 archive된 아이템은 목록에 안 나와서 `--check`가 **무엇이
archive됐는지는 못 보여준다.** 그건 git log로 찾는다.

`uv run python -m scripts.register_datasets --check`가 올리지 않고 대조만 하고, 갈렸으면
종료 코드 `1`이다. 프롬프트 쪽 `register_prompts --check`와 같은 규약이다. **CI에서는 안
돈다** — CI에 Langfuse 키가 없어서 넣어봐야 조용히 통과한다. 실질 방어선은 `run_*_eval.py`가
`run_experiment` 직전에 하는 사전 점검이고, 갈렸으면 무엇을 올려야 하는지만 찍고 실험을
안 돌린다. 갈린 데이터로 도는 회차는 과금만 하고 점수는 못 믿기 때문이다.
**건너뛴 회차는 종료 코드 `1`이다** — `0`으로 끝내면 돌린 회차와 구분이 안 된다.

**못 읽은 것을 관대하게 넘기는 것은 진단 경로뿐이다.** 등록(쓰기)까지 그 규칙을 물려받으면
조회 장애 때 아무것도 안 올린 채 성공으로 끝난다. 경로마다 이렇게 답한다.

| 경로 | 데이터셋을 못 읽으면 |
|---|---|
| `register_datasets` (등록) | 대조를 포기하고 **전부 올린다**(upsert가 멱등이다). archive는 건너뛴다 — 무엇이 남았는지 모르는 채로 지울 수 없다. 삭제 반영을 못 했으므로 **종료 코드 `1`** |
| `--check` (진단) | `확인 못 함`만 찍고 `0` |
| `run_*_eval.py` (실험 직전) | 실험을 막지 않는다. 대신 `확인 못 함`을 찍어 과금 전에 보이게 한다 |

## 첫 실행에서 걸린 것

셋이 실패했고 **전부 기대값이 잘못 쓰인 경우**였다.

- `rollback`을 요구했는데 요약은 `롤백`으로 옮겨 썼다. 뜻이 아니라 철자를 검사하고 있었다
  → `must_mention` 항목에 배열을 허용해서 대체 표기를 받는다
- `30초`가 인사이트에 없다고 실패했는데 액션 아이템에 정확히 들어가 있었다. 정보가 유실된 게
  아니라 필드를 못 박은 게 틀렸다 → 명제를 "요약에 남는가"로 옮기고 인사이트에는 주제어만 요구

기대값을 고칠 땐 **왜 프롬프트 문제가 아닌지**를 먼저 확인한다. 확인 없이 완화하면
골든셋은 그때부터 아무것도 재지 않는다.

## 되돌리는 조건

- 규칙이 통과하는데 사람이 보기에 나쁜 요약이 나오면 → judge를 붙인다
- 실제 전사를 확보하면 → 합성 케이스를 교체한다. 형식은 그대로 쓸 수 있다
- eval이 매번 다른 결과를 내면 → 하한선을 낮추는 게 아니라 프롬프트를 고친다
