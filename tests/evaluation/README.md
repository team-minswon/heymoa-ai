# tests/evaluation — 출력이 충분히 좋은가

| | 무엇을 재나 | 결과 |
|---|---|---|
| `tests/unit`·`integration`·`e2e` | 코드가 명세대로 도는가 | 통과 / 실패 |
| `tests/evaluation` | 출력이 충분히 좋은가 | 통과 / 실패 (하한선) |

돈이 들고 느리고 결정적이지 않다. `-m eval`로 격리했고 `pyproject.toml`의 `addopts`가
기본 실행에서 뺀다. **`LLM_API_KEY`가 없으면 건너뛰지 않고 실패한다.** 명시해야만 도는
계층이라 명시했는데 키가 없는 것은 설정 실수다. 조용한 초록은 아무것도 안 돈 실행을
통과로 읽게 한다. 판정은 `execution.py`의 `require_api_key`에 한 벌로 있다.

```bash
uv run pytest -m eval                          # 전부
uv run pytest tests/evaluation/chatbot -m eval  # 챗봇만
```

**영역은 폴더 경로로 고른다. 영역용 마커를 새로 만들지 마라.** `-m <새마커>`는 `addopts`의
`not eval`을 통째로 대체해서, 과금을 막는 유일한 방어선을 우회한다.

케이스 하나는 회차당 한 번만 태운다. `execution.py`의 `Once`가 결과를 기억하고 **실패도
결과로 기억한다.** 성공만 기억하면 실패한 케이스가 규칙 수만큼 다시 과금된다.

**폴더 이름과 마커 이름이 다르다.** 폴더는 `evaluation`이고 마커는 `eval`이다.
`tests/conftest.py`의 `MARKERS`가 그 대응을 갖는다. 표와 실제 폴더가 어긋난 적이
있고 그때 과금되는 111개가 기본 실행에 그대로 걸렸다. **대조하던 검사는 v005에서
걷었으니 폴더를 옮길 때 표를 같이 고친다.**

Langfuse 환경은 실사용과 분리한다. 안 나누면 평가 실행이 실사용 trace에 섞여서
나중에 못 가른다.

```bash
LANGFUSE_ENVIRONMENT=eval uv run pytest -m eval
```

## 배치

대상 하나가 폴더 하나다. 케이스 JSON은 그 폴더 안의 `cases/`에 있어서, 무엇을 재는
데이터인지 경로만 봐도 안다.

```
analysis/    cases/ · loading.py · rules.py · test_quality.py
chatbot/     cases/ · loading.py · evidence.py · harness.py · metrics.py · rules.py
             test_quality.py · test_generation_quality.py
retrieval/   cases/ · test_quality.py
conftest.py  답을 만드는 fixture (`analyze` · `run_chat`)
execution.py 키 확인과 회차당 한 번 실행 (`require_api_key` · `Once`)
```

## 실시간 맥락 private eval

`live_context`는 repo의 case 파일을 읽지 않는다. 승인된 비식별 export와 annotation artifact를
`APP452_PRIVATE_EVAL_ROOT` 밖에 두고 다음 파일을 함께 제공한다.

```text
manifest.json                         비식별 export 계약
approval.json                         데이터·privacy·ontology 승인과 annotation manifest SHA
export.jsonl                          segment-only 비식별 export
adjudicated-cases.v1.manifest.json    pin·agreement·slice 표본·case SHA
adjudicated-cases.v1.jsonl             snapshot 참조·semantic unit·batch별 provenance
human-labels.v1.jsonl                  blind human 원 label
codex-labels.v1.jsonl                  blind Codex 원 label
```

Case는 `segmentKey`만 참조한다. 원문, annotation label, rendered prompt, model input/output은 repo나
Langfuse에 복사하지 않는다. Human/Codex label은 private root에서만 읽고 SHA를 검증한 뒤 durable,
phenomenon, target/relation, outcome nominal Krippendorff's α를 다시 계산한다. Manifest가 보고한 α와
다르면 실패한다. Human/Codex는 서로 다른 raw label 파일이어야 한다. 세 사람의 승인은
`annotationManifestSha`로 case와 두 raw label의 SHA를 포함한 annotation manifest까지 고정한다.
Duplicate JSON key, production ID, 다른 meeting의 segment, 비연속 batch, 잘못된 snapshot invariant도
시작 전에 실패한다. Artifact나 승인이 없으면 skip하지 않는다.

TRAIN은 annotation guide 예시를 재현하고, Prompt 변경은 먼저 DEV만 실행한 뒤 고정한 release 후보에서
아직 보지 않은 TEST를 한 번 실행한다.
세 split 모두 실제 `LiveContextClassifier`의 `gpt-5.6-luna/low` 경로를 사용한다. Codex
`gpt-5.6-sol/high`는 blind annotation lane이며 product `BaseChatModel`로 감싸지 않는다.

Report는 산출물 둘을 남긴다. **둘 다 점수·개수·ontology label뿐이라 private text가 없다.**

| 산출물 | JUnit property | 무엇 |
|---|---|---|
| `APP452_QUALITY` | `app452_quality` | `QualityReport` 전체. kind·회의 유형·phenomenon별 표본 수, precision, recall, wrong-kind absorption, false closure, 금지 operation 위반 |
| `APP452_V2_ENTRY` | `app452_v2_entry` | v1 출하 gate와 별도인 `V2_ENTRY` 판정. 전체·회의 유형별 unsupported durable prevalence, 중요한 HIGH unsupported unit이 2개 이상 누락된 회의 비율, annotation 준비·신뢰도 |

**둘 다 수집한다.** `V2_ENTRY`만 모으면 어느 kind가 기준을 못 넘겼는지가 안 남는다.

```bash
LANGFUSE_PUBLIC_KEY='' LANGFUSE_SECRET_KEY='' LANGFUSE_ENVIRONMENT=private-eval \
APP452_PRIVATE_EVAL_ROOT=/approved/private/app452 APP452_PRIVATE_EVAL_SPLIT=TRAIN \
LLM_API_KEY=... uv run pytest -o addopts=--strict-markers tests/evaluation/live_context -q -s

LANGFUSE_PUBLIC_KEY='' LANGFUSE_SECRET_KEY='' LANGFUSE_ENVIRONMENT=private-eval \
APP452_PRIVATE_EVAL_ROOT=/approved/private/app452 APP452_PRIVATE_EVAL_SPLIT=DEV \
LLM_API_KEY=... uv run pytest -o addopts=--strict-markers tests/evaluation/live_context -q -s

LANGFUSE_PUBLIC_KEY='' LANGFUSE_SECRET_KEY='' LANGFUSE_ENVIRONMENT=private-eval \
APP452_PRIVATE_EVAL_ROOT=/approved/private/app452 APP452_PRIVATE_EVAL_SPLIT=TEST \
LLM_API_KEY=... uv run pytest -o addopts=--strict-markers tests/evaluation/live_context -q -s
```

`execution.py`는 conftest에 두지 않는다. 단위 테스트가 이걸 import하는데, conftest에 두면
분석기와 챗봇 하네스가 통째로 딸려 온다.

`rules.py`는 pytest 게이트와 Langfuse 평가자가 함께 쓴다. 규칙 본체가 두 벌이 되면
스코어와 게이트가 서로 다른 것을 재게 된다.

`chatbot/harness.py`는 같은 이유로 **답을 만드는 쪽**을 한 벌로 둔다. conftest의 fixture와
`scripts/run_chatbot_eval.py`가 이 함수를 부른다. 두 곳이 답을 따로 만들면 게이트와 스코어가
다른 실행을 재게 된다.

## 검색 품질은 실물 pgvector로 잰다

`retrieval/test_quality.py`만 **가짜 임베딩을 안 쓴다.** 나머지는 전부 대역이다 —
`integration/test_embeddings`는 차원만 맞는 벡터라 멱등성만 보고, `chatbot/test_quality`는
`_FakeSearch`로 pgvector를 우회한다. 그래서 청킹·임베딩·코사인 검색이 깨져도 안 걸렸다.

`retrieval/cases/*.json` 한 파일이 워크스페이스 하나다 — 노트 여러 개와 (질문 → 기대 노트).
**노트는 주제가 다르되 어휘가 겹치고**(예산·롤백·면접), **질문 일부는 정답 노트의 표면 어휘를
아예 안 쓴다** — "가입자가 내는 월 부담"의 답은 요금제 노트인데, '부담'은 채용 노트에만
'가입'은 캠페인 노트에만 있다. 어휘로 푸는 검색은 여기서 걸린다. 주제까지 뚜렷하고 질문이
본문 단어를 반복하면 무엇을 심어도 맞혀서 아무것도 재지 못한다.

`outsideNotes`는 같은 DB에 심되 워크스페이스 밖이라, `note_ids` 필터가 빠지면 그 노트가
답을 뺏는 상황이 실제로 만들어진다. 그 앞의 배선(도구 → `workspace_notes` → `note_ids`)은
`integration/test_chat_tools_loop.py`가 실제 도구로 본다 — 경계는 벡터와 무관해서 과금되는
여기서 반복하지 않는다.

`LLM_API_KEY` 외에 **docker가 필요하다** (`schema` fixture가 pgvector를 띄운다).

```bash
uv run pytest -m eval -k retrieval
```

기준은 **질문별**이다. 데이터의 `baseline`이 측정 결과이고(`hit` 8개 · `miss` 2개),
`hit`이던 질문이 하나라도 빗나가면 실패한다. 비율 하한을 안 쓰는 이유는 **상쇄** 때문이다 —
총합만 보면 맞던 질문이 깨지고 빗나가던 질문이 고쳐졌을 때 같은 8/10이라 통과한다.

`miss` 둘("면접은 몇 라운드", "새 팀원이 첫 출근하면")은 그대로 둔다. **빗나가는 질문을 쉽게
고치지 않는다** — 고치는 순간 골든셋이 아무것도 안 잰다. 그것들이 맞게 되면 `baseline`을
`hit`으로 올려 기준선을 조인다.

## 생성 품질은 ragas judge로 잰다

`chatbot/test_generation_quality.py`는 챗봇 답을 substring 대신 semantic하게 본다.
패러프레이즈된 환각을 Faithfulness로 잡는다. 거절 턴은 채점에서 뺀다. 문턱은 `chatbot/rules.py`의
`HALLUCINATION_FLOOR`이고, AnswerRelevancy는 한국어에서 자 노릇을 못 해 게이트가 아니다.
전략과 근거는 [`docs/llmops/eval.md`](../../docs/llmops/eval.md).

```bash
uv run pytest -m eval -k generation_quality
```

## 골든 데이터셋

`analysis/cases/*.json` 한 파일이 회의 하나다. 전부 **합성**이다 — 실제 녹취를 넣지 마라.

```json
{
  "name": "...", "why": "이 케이스가 무엇을 노리는가",
  "language": "ko", "participants": ["민수"],
  "segments": [["민수", "..."], [null, "화자를 모르는 발화"]],
  "expect": { "action_items": "empty", "unknown_names": ["철수"] }
}
```

기대값은 정답 문장이 아니라 **검증 가능한 명제**로 적는다. LLM은 같은 입력에 매번 다른
문장을 주기 때문에 "이 문장이 나와야 한다"는 검사는 통과할 수가 없다.

| 키 | 검사 |
|---|---|
| `action_items` | `present`면 `min_action_lines` 이상, `empty`면 항목이 없어야 한다 |
| `must_mention` | 본론의 핵심어. 하나라도 빠지면 실패. `["rollback", "롤백"]`처럼 배열로 쓰면 그중 하나만 있으면 된다 |
| `must_not_mention` | 잡담 소재. 요약에 올라오면 실패 |
| `decisions_must_mention` | 회의에서 내려진 결정. 결정 항목에 없으면 실패 |
| `decisions_must_not_mention` | 회의가 정하지 않은 것. 결정 항목에 단정으로 나오면 실패 |
| `unknown_names` | 전사에 없는 이름. 등장하면 환각이다 |
| `must_not_own` | 이름만 언급되고 회의에는 없던 사람. 할 일의 담당자가 되면 실패 |

### 근거 채점

항목마다 그 항목이 나온 전사 세그먼트가 붙는다. 케이스가 적는 것이 없고 결과만 보는 규칙 셋이다.

| 규칙 | 하한 |
|---|---|
| `evidence_in_range` | 전사 밖 세그먼트를 가리키는 근거가 **0건**. 범위 밖 줄 번호는 ai가 이미 버리므로, 여기 남으면 되돌리는 표가 갈린 것이다 |
| `evidence_coverage` | 근거가 하나도 없는 항목의 비율이 `rules.py`의 `UNGROUNDED_CEILING` 아래. **미확인 값이라 첫 회차 실측 뒤에 조인다** |
| `evidence_supports_item` | 근거로 지목한 줄이 항목의 낱말을 하나도 안 담은 항목의 비율이 `MISMATCH_CEILING` 아래. 범위 규칙은 번호만 봐서, 아무 줄이나 대는 응답을 이것만 잡는다 |

근거 0개 항목은 버리지 않는다(설계 D2). 그래서 개수 자체는 위반이 아니고 비율만 본다.
빨개졌을 때 문턱을 올려서 초록을 만들면 그때부터 근거를 아무것도 안 잰다.

케이스를 추가할 땐 **이 규칙들이 실제로 실패할 수 있는** 전사를 쓴다. 짧고 깨끗한 전사는
무엇을 넣어도 통과해서 아무것도 재지 못한다.

### 챗봇 케이스

`chatbot/cases/*.json` 한 파일이 대화 하나다. `profile`(scope)과 `kind`가 어떤 역할이
걸릴지를 정하고, 나머지는 그 대화가 서는 무대를 세운다. 스키마는 `chatbot/loading.py`가 갖는다.

| 키 | 기본값 | 무엇 |
|---|---|---|
| `kind` | `personal` | `personal`이면 개인 대화, `shared`면 공유 대화다 |
| `integrations` | 없음 | 연동된 것으로 칠 provider 목록. 하네스가 가짜 토큰을 만들어 넣는다 |
| `external` | 없음 | provider API 대역. 아래 참고 |
| `approves` | `false` | 승인 요청이 오면 이어 줄 것인가. `false`면 그 턴은 승인 대기로 남는다 |
| `reasoning_ceiling` | `0` | 추론 토큰 상한. `0`이면 안 본다. 실측한 값과 날짜를 `why`에 적는다 |

`external` 한 항목이 대역 응답 하나다. `match`는 요청 문자열(메서드·URL·본문)에 **전부**
들어가야 하는 조각들이고, `json`이 응답 본문, `status`는 기본 200이다. 어느 항목에도 안
맞는 요청이 오면 대역이 실패를 낸다. 조용한 기본 응답을 주면 "빈 결과 성공"과 진짜
실패가 안 갈리기 때문이다.

```json
"external": [
  { "match": ["issueSearch"], "json": { "data": { "issueSearch": { "nodes": [] } } } }
]
```

전체 예시는 [`chatbot/cases/provider-linear-issue-lookup.json`](chatbot/cases/provider-linear-issue-lookup.json)에 있다.

Langfuse 키가 있으면 같은 골든셋을 데이터셋 실행으로 돌려 규칙을 스코어로 남길 수 있다.
등록 스크립트가 `analysis-golden`과 `chatbot-golden`을 같이 올린다.
**케이스를 더하거나 고쳤으면 등록 스크립트를 한 번 다시 돌려야** 데이터셋이 파일과 맞는다.

    uv run python -m scripts.register_datasets
    LANGFUSE_ENVIRONMENT=eval uv run python -m scripts.run_analysis_eval
    LANGFUSE_ENVIRONMENT=eval uv run python -m scripts.run_chatbot_eval

전략과 한계는 [`docs/llmops/eval.md`](../../docs/llmops/eval.md).
