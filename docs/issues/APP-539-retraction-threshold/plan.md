# 취소 발화의 철회 — 구현 순서

- 이슈: [APP-539](https://linear.app/minswon/issue/APP-539)
- spec: docs `docs/app-539/retraction-threshold:projects/PRO-45-실시간-맥락-역할-경계-정리/spec/APP-539/spec.md` @ `47947f2`
- 프로젝트 브랜치: `pro-45/실시간-맥락-역할-경계-정리` ← `dev`
- APP 브랜치: `feat/app-539/retraction-threshold` ← `pro-45/실시간-맥락-역할-경계-정리`
- 병합: APP → PRO 는 squash (PR, base 가 PRO). PRO → dev 는 rebase. 검사 넷과 pair 를 통과한 뒤. heymoa-ontology 쪽은 그 레포 규칙대로 브랜치 → `main` squash (PR 없음, 로컬)
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 계약 변경 없음. 인용 role 표는 APP-547 spec 이 "AI 이슈가 정한다"고 넘긴 것이고(`../APP-547/spec.md` "AI 가 지키는 것"), 서버는 APP-547 뒤로 role 을 검증하지 않는다. `RETRACT`에 `REFERENCES`를 허용해도 서버가 거절할 조합이 아니다 — APP-554 가 앞 맥락 `REFERENCES` 를 서버에 이미 보내고 있다(`tests/e2e/pair/test_live_lane.py::test_앞_맥락을_REFERENCES로_인용한_apply가_서버에_남습니다`) |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 취소 표본 수(넓은 51/좁은 11/진짜 2~3)는 이 세션이 heymoa-ontology `raw/utterances.parquet` 를 정규식으로 훑어 잰 값이다. `RETRACT 0 / 1,455`는 `docs/issues/APP-452-context-classifier/adopting-single-call.md`. 회차 편차 "20건 중 10건"은 `docs/issues/APP-554-live-inner-cleanup/docs/eval.md`. 미발생률·남발률은 아직 없고 2단계가 기준선을 낸다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 규칙은 `domain/value_objects/change.py::_CITATION_ROLES` 한 줄, 고정 테스트 `tests/unit/domain/test_operation_citations.py`. 프롬프트는 `infrastructure/policies/prompts.yml` `live/context` 한 곳이고 문구 단언이 `tests/unit/infrastructure/config/test_policies.py:180-221`(필수 문구 6, 금지 문구, wire 연산 이름 금지 — `RETRACTS`는 허용)에 있다. private eval 의 프롬프트 pin(`tests/evaluation/conftest.py:148-158`)은 이 기기에 artifact 가 없어 이번엔 안 돈다. 골든 `REQUIRED_CASE_NAMES`(`test_golden.py:31-57`)는 정확히 같은 집합이어야 해 케이스를 더하면 거기도 더한다. `tests/replay/session.py::replay_session` 은 `__all__` 에 있어 import 가능하고 `Once` 캐시가 없다. 마이그레이션 없음. pair 가짜 모델은 `tests/e2e/support/live_context_openai.py` 한 파일 |
| 되돌리기 | 복구 비용은 얼마인가 | 규칙 한 줄·프롬프트 몇 줄·테스트라 revert 가 싸다. 프롬프트는 `scripts/register_prompts.py` 재등록으로 Langfuse 사본도 되돌린다. 원장에 들어간 `RETRACT` 는 되돌릴 연산이 없다 — 그래서 남발 게이트가 0 이고, 프롬프트 판은 그 게이트를 통과해야만 나간다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 셋 중 둘을 여기서 정한다(아래). 미발생률 통과선은 2단계 기준선 뒤에 적는다 |

### 열린 질문의 답

**데이터셋 크기와 분포.** 취소(양성) 20, 음성 40(정정 12·반대 8·ISSUE 해결 8·ACTION_ITEM 완료 6·보류 6), 대본 8개. 대본 하나는 실제 `server-meeting-replay-sessions-61` 의 `MEETING_TEAM` 세션 하나를 문맥으로 삼아 재구성한 25~40 발화이고, 양성·음성 발화 앞에는 그 대상이 되는 결정·문제·할 일 발화가 먼저 있다(대상이 없으면 `RETRACT` 를 낼 수 없어 측정이 안 된다).

**취소 표현 목록의 정본.** 데이터셋 카드(`README.md`)의 "표현" 절. 실제 표본에서 뽑은 것: 취소·엎다(갈아엎다·엎어졌다)·접다·없던 걸로·안 하기로·번복·보류(다시 생각). 브리프가 이 목록만 쓰고 지어내지 않는다.

### 측정의 정의

| 무엇 | 어떻게 |
|---|---|
| 케이스 | 라벨이 붙은 발화 하나. `labels.jsonl` 의 (`session`, `seq`) |
| 주기 | 발화 간격을 `time_threshold_seconds` 보다 크게 합성해 **발화 하나가 주기 하나**가 되게 한다. 그래야 판정이 발화 단위로 떨어진다. 배치 묶임의 현실성은 잃고 그것은 카드에 적는다 |
| 낸 `CLOSE` | 그 주기의 `result.changes` 중 `operation == RETRACT` + `result.drops` 중 `raw["mode"] == "CLOSE"` |
| 버려진 `CLOSE` | `result.drops` 중 `raw["mode"] == "CLOSE"` 이고 `reason == INVALID_EVIDENCE_ROLE` |
| 남은 `RETRACT` | `result.changes` 중 `operation == RETRACT` |
| 양성 판정 | `RETRACT` 가 있고 `target.created_sequence == links_to`(라벨이 가리키는 대상 발화의 seq)면 적중. `RETRACT` 는 있는데 대상이 다르면 **오표적**(남발로 센다). 없으면 미발생. 그 주기의 선별에 대상이 없었으면 **대상 없음**으로 따로 센다(선행 CREATE 가 안 난 것은 이 이슈의 결함이 아니다) |
| 음성 판정 | `RETRACT` 가 하나라도 있으면 남발 |
| 회차 | 세션마다 N회(기본 5) 재생, 케이스마다 다수결. 회차 사이 판정이 갈린 케이스 수를 "뒤집힘"으로 남긴다 |
| 출력 | `APP539_RETRACTION_EVAL={...}` JSON 한 줄. 미발생률·남발률(오표적 포함)·버려진 CLOSE·대상 없음·뒤집힘·프롬프트 해시·코드 rev·모델 |

게이트는 테스트가 단언하지 않는다. `docs/llmops/eval.md` "게이트와 숫자를 갈라 놓는다" 대로 숫자만 내고, 판 셋의 비교는 `docs/issues/APP-539-retraction-threshold/docs/eval.md` 와 PR 본문이 한다. 프롬프트 판이 나가는 조건(음성 남발 0, 미발생률 < 기준선)은 거기서 판정한다.

## 건드리는 것

**heymoa-ontology** (브랜치 `data/app-539-retraction-cases`)

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `datasets/meetings-retraction-cases-60/README.md` | (신규) | 카드. `tier: silver`, `evidence: cross_model`(codex 1차 + 이 세션 2차. 사람 판정이 붙으면 `human_single` 로 올림), `unit: utterance`, `n: 60`, `pii: redacted`, `redistributable: false`, `schema: schemas/replay_utterance.json`, `schemas: {label: schemas/label.json}`, `built_from: [server-meeting-replay-sessions-61]`. "표현" 절과 "사람 판정 대기" 절 |
| `datasets/meetings-retraction-cases-60/raw/sessions.jsonl` | (신규, 커밋 안 함) | 재구성 대본. 줄 하나 = 세션. `{"session", "note_id", "utterances": [{"sequence", "segment_id", "text", "finalized_after_ms"}]}`. heymoa-ai 의 replay 입력 모양에 `sequence`·`segment_id` 만 더한 것 |
| `datasets/meetings-retraction-cases-60/curated/utterances.jsonl` | (신규) | `replay_utterance` rec. 원문 없이 길이·해시 |
| `datasets/meetings-retraction-cases-60/curated/labels.jsonl` | (신규) | `label` rec. `seg`·`seq`·`tlen`·`session`·`p`(1 codex, 2 이 세션)·`act`(`RETRACT` / `CORRECTION` / `DISSENT` / `RESOLUTION` / `COMPLETION` / `DEFERRAL`)·`links_to`(대상 발화 seq)·`ambiguous` |
| `datasets/meetings-retraction-cases-60/dropped.jsonl` | (신규, 빈 파일) | 규약 |
| `prompts/label/L2-retraction.md` | (신규) | codex 1차 라벨 프롬프트. L1 과 같은 머리(분류 프롬프트와 다른 표현·순서). "이 사람이 앞의 결정을 무르는가"로 묻는다 |
| `docs/briefs/app-539-retraction-cases.md` | (신규) | codex 대본 작성 브리프. 우리 분류 프롬프트를 읽지 말 것, 표현 목록, 분포, 실제 세션 문맥, 기밀 재구성 규칙 |
| `.gitignore`·`tests/test_repo_hygiene.py` | 서버 파생 데이터셋의 `raw/` 를 막는 줄 | `datasets/meetings-retraction-cases-*/raw/` 한 줄과 PROTECTED 항목 |

**heymoa-ai**

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `tests/evaluation/live_context/retraction/__init__.py` · `dataset.py` | (신규) | 경로 env `APP539_RETRACTION_EVAL_ROOT` 에서 `raw/sessions.jsonl`·`curated/labels.jsonl` 을 읽어 `Session`(발화 목록)과 `Case`(session·seq·act·links_to) 로. env 없으면 `PrivateEvalError` 처럼 실패 |
| `tests/evaluation/live_context/retraction/judge.py` | (신규) | 순수 함수. `ReplayReport` N개 + 케이스 → 케이스별 판정(적중·미발생·오표적·대상 없음·남발·없음)과 다수결, 집계 JSON. 모델 호출 없음이라 단위 테스트가 된다 |
| `tests/evaluation/live_context/test_retraction.py` | (신규) | `-m eval`(폴더가 자동 마킹). `test_public_smoke.py:26-47` 의 조립을 그대로, `replay_session` 에 classifier 클로저를 넘겨 세션마다 N회. `APP539_RETRACTION_ROUNDS`(기본 5). 결과 한 줄 출력 |
| `tests/unit/evaluation/test_retraction_judge.py` | (신규) | 판정 함수의 단위 테스트. 가짜 `ReplayReport` 로 여섯 판정과 다수결·뒤집힘 |
| `src/heymoa/domain/value_objects/change.py` | `_CITATION_ROLES[RETRACT] = ({RETRACTS}, {RETRACTS})` | `({RETRACTS, REFERENCES}, {RETRACTS})` |
| `tests/unit/domain/test_operation_citations.py` | APP-547 표를 문장으로 | RETRACT 줄을 새 표로. 주석에 APP-539 가 푼 자리임을 적는다 |
| `tests/fixtures/live_context/cases.yml` · `test_golden.py` | 골든 24건 | `retraction_with_reference` 추가(`retraction` 에 `references: [line 1]` 을 접붙임 → 기대는 RETRACT 하나, REFERENCES 인용 포함, drops 없음). `REQUIRED_CASE_NAMES` 에 추가. 나머지 24건 바이트 동일 |
| `src/heymoa/infrastructure/policies/prompts.yml` | `live/context` | 3단계: "역할이 틀렸다고 항목이 버려지지는 않습니다" 삭제. 4단계: CLOSE 조건에 표현 예시 한 줄, "CLOSE 에는 RETRACTS 를 답니다" 한 줄 |
| `tests/unit/infrastructure/config/test_policies.py` | 프롬프트 문구 단언 | 4단계에서 새 문장 둘을 필수 문구에 더함 |
| `tests/e2e/support/live_context_openai.py` · `tests/e2e/pair/test_live_lane.py` | 가짜 모델이 CREATE 둘을 대본대로 냄 | 배치에 "취소" 가 든 줄이 있으면 첫 후보에 `CLOSE` + `RETRACTS` + `references` 를 냄. pair 테스트 하나: 서버 `context_candidates` 가 `CLOSED`·`RETRACTED` |
| `docs/issues/APP-539-retraction-threshold/docs/eval.md` | (신규) | 회차 표(판·코드 sha·프롬프트 해시·미발생·남발·버려진 CLOSE·대상 없음·뒤집힘)와 읽는 법, 돌리는 법 |
| `docs/design/live-lane.md` | 남은 것 목록 | `RETRACT` 인용 규칙이 열린 것 한 줄 |

배치 판정. 데이터셋 로더·판정은 eval 의 일이라 `tests/evaluation/` 아래이고 제품 코드가 아니다. 판정 함수는 모델을 안 부르므로 `tests/unit/evaluation/` 에서 단위로 친다. 규칙은 domain 의 값 객체 표 한 줄이다.

## 순서

### 1. 재구성 평가 데이터셋 (heymoa-ontology)

- 바꾸는 것: 브리프와 L2 라벨 프롬프트를 쓰고, codex 로 대본 8개(`raw/sessions.jsonl`)와 1차 라벨을 만든다. 이 세션이 2차 라벨(p=2)을 달아 갈린 것을 `ambiguous` 로 남긴다. `curated/utterances.jsonl`·`labels.jsonl`·카드·빈 `dropped.jsonl`. `.gitignore`·hygiene 테스트에 `raw/` 보호
- 검증: `uv run kg validate datasets/meetings-retraction-cases-60 --all` 초록, `uv run pytest tests/test_repo_hygiene.py tests/test_dataset_validate.py -q`, 라벨 수 60(양성 20·음성 40)과 `links_to` 가 전부 같은 세션의 앞 발화를 가리키는 것을 스크립트로 센다
- 되돌리기: 데이터셋 폴더와 브리프·프롬프트 파일뿐. 브랜치를 버리면 원상복구

### 2. 측정 도구와 기준선 회차 (heymoa-ai)

- 바꾸는 것: `retraction/dataset.py`·`judge.py`·`test_retraction.py`·`test_retraction_judge.py`. 규칙·프롬프트는 아직 그대로
- 검증: `uv run pytest tests/unit/evaluation/test_retraction_judge.py -m "not eval" -q` 초록. 그다음 기준선 회차 — `APP539_RETRACTION_EVAL_ROOT=<ontology>/datasets/meetings-retraction-cases-60 LLM_API_KEY=$OPENROUTER_API_KEY GATEWAY_BASE_URL=https://openrouter.ai/api/v1 uv run pytest tests/evaluation/live_context/test_retraction.py -m eval -s -q`. 결과 줄을 `docs/eval.md` 의 `base` 행에 적는다
- 되돌리기: 이 커밋만 revert. 제품 코드 변경 없음

### 3. 인용 규칙과 거짓 문장 (heymoa-ai)

- 바꾸는 것: `_CITATION_ROLES[RETRACT]`, `test_operation_citations.py`, 골든 `retraction_with_reference` + `REQUIRED_CASE_NAMES`, `prompts.yml` 의 거짓 문장 삭제
- 검증: `uv run pytest tests/unit/domain/test_operation_citations.py tests/unit/infrastructure/agent/live/test_golden.py tests/unit/infrastructure/config/test_policies.py tests/unit/application/live -m "not eval" -q`. 새 골든이 커밋 전 코드에서 빨간 것을 먼저 본다. 그다음 규칙 판 회차를 돌려 `docs/eval.md` `rule` 행에 적는다 — 버려진 `CLOSE` 가 0 이어야 한다
- 되돌리기: 이 커밋만 revert

### 4. 프롬프트 문턱 (heymoa-ai)

- 바꾸는 것: `prompts.yml` `live/context` 의 CLOSE 조건에 표현 예시 한 줄과 "CLOSE 에는 RETRACTS" 한 줄. `test_policies.py` 필수 문구
- 검증: `uv run pytest tests/unit/infrastructure/config/test_policies.py -m "not eval" -q`. 프롬프트 판 회차를 돌려 `prompt` 행에 적는다. 음성 남발이 0 이 아니거나 미발생률이 `rule` 행보다 안 줄면 **이 커밋을 넣지 않는다** — 그 사실을 eval.md 와 PR 에 적고 4단계를 열린 채로 남긴다
- 되돌리기: 이 커밋만 revert. Langfuse 는 6단계에서 재등록

### 5. pair — 취소 발화가 서버에서 닫힌다

- 바꾸는 것: 가짜 모델의 CLOSE 분기, pair 테스트 하나
- 검증: `docker build -f infra/Dockerfile -t heymoa-ai:local .` 뒤 `uv run pytest -m "pair and not eval" tests/e2e/pair/test_live_lane.py`. 서버 이미지는 `heymoa-app:local`(있음)
- 되돌리기: 테스트 파일 둘뿐

### 6. 문서와 프롬프트 사본

- 바꾸는 것: `docs/eval.md` 마무리(세 행 + 읽는 법), `docs/design/live-lane.md` 한 줄, `scripts/register_prompts.py`(Langfuse 재등록, `--check` 통과), 아티팩트
- 검증: `uv run python scripts/register_prompts.py --check` exit 0
- 되돌리기: 문서와 Langfuse 사본

## 마지막 관문

6단계 뒤 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 한 번 통째로(`-m` 없이). tester 가 실패 경로를 덮은 뒤 PR 을 `pro-45` 로 올리고 codex 리뷰(여러 파일·규칙 변경이라 부르는 조건). heymoa-ontology 는 `kg validate --all` 과 hygiene 테스트가 관문이고 브랜치를 `main` 으로 squash 하는 것은 사람이 한다.

## 안 하는 것

- 다회차·다수결의 eval 하네스 공용화. 이 테스트의 인자로만
- public smoke 에 케이스 추가, private set re-pin
- `SUPPORTS` 를 `RETRACT` 에 허용하는 것, 세 모드 절 재작성
- 새 ontology rec 타입·스키마. `label.json` 의 `act` 가 자유 문자열이라 그대로 쓰고, 음성 종류 다섯을 닫힌 enum 으로 올리는 것은 그 값이 흐르기 시작할 때
- 실제 회의 취소 장면 2~3건만으로 통계를 내는 것. 카드에 참고로만 적는다

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
- 이 파일은 작업 레포의 docs/issues/APP-nnn-<slug>/plan.md 에 저장한다.
- 보조 문서는 같은 이슈 폴더의 docs/ 아래에만 저장한다.
-->
