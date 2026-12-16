# APP-1298 구현 검증

## 최종 dev 기준 검증

기준 dev는 `67039a4a62758b0bdfee5ad6c34188aa601d5830`, 검토 대상은 `8c2518cd213765d791edfffe7a3202cacb786ff8`이다. 내부 검색·인증을 PRO에 반영하고 APP를 rebase했다. 조립 충돌에서는 `internal_search`와 영어 실패 문구를 함께 보존하고, 기존 안건 검색 어댑터를 재사용한다. 통합 fixture에도 새 `Services.internal_search`를 전달했다. 아래가 이전 실행을 대신하는 최종 결과다.

| 검사 | 결과 |
|---|---|
| Ruff / format | 통과 / 1531 files |
| mypy / import-linter | 1495 files 통과 / 12 contracts kept |
| 기본 `pytest -q --tb=short --show-capture=no` | 5565 passed, 2127 deselected, 1 xfailed, 380.92s |
| `(integration or e2e) and not eval and not pair` | 497 passed, 7196 deselected, 140.86s |
| `benchmark and not eval` | 1906 passed, 5787 deselected, 110.30s |
| `pair and not eval` | 108 passed, 7585 deselected, 294.59s |

모두 종료 0이며 warning은 없었다. DB를 공유하는 기본·통합·벤치마크 검사는 직렬로 실행했다. 공유 DB에서 겹쳐 실행해 생긴 `alembic_version` 생성 충돌과 중단한 실행은 통과 근거에서 제외했다. rebase 직후 새 서비스 인자가 빠져 실패한 통합 2개도 수정 후 위 전체 검사에서 다시 통과했다.

최종 pair는 `PAIR_SERVER_IMAGE=heymoa-app:app-1299 PAIR_AI_IMAGE=heymoa-ai:app-1298-final PAIR_KEEP=1 uv run pytest -m 'pair and not eval' -q --tb=short`로 실행했다. 실제 컨테이너 `.Image`는 AI `sha256:8ca06a1d29a95366cefe3b133045b23d97814e9b7cc991ce8c7adfdb757f12a5`, server `sha256:a0a4ffca7975dd9ebed3056908ef7a8cbc47a6aed4a7b2e4463fedcabf129b04`다. 그 뒤 제품 소스 변경은 없다.

Claude CLI 통합 리뷰는 기준 dev와 위 대상 SHA를 대조해 조립·스키마·검색·인증·가짜 모델·승인 fixture의 상호작용을 확인했다. 종료 0, JSON is_error=false, 최종 결과 `P1·P2 없음`이다. APP-1297의 선행 전체 리뷰는 해당 이슈의 review.md에 있다. 기존 제품 P3 7건은 후속 후보로 유지한다. 새로 제기된 가짜 모델의 판정 헤딩 누락은 현재 두 언어 렌더가 모두 헤딩을 넣으므로 speculative로 반려했다.

최종 docs PRO는 `0d2b2804`다. `e3f97576`의 server spec·생성 미러, `9d1d3f17`의 AI spec·계약, 마지막 실행 경계·Ragas 보완 6줄을 포함한다. 배포는 이 검증에 포함하지 않는다.

## 이전 단계의 근거

기준: `f6d40a4f2983e37af7527c476b0a54cc5b09e2f6` (`pro-66/웹-국제화`). 작성: Codex, 교차 리뷰: Claude CLI(Read·Glob·Grep만 허용). PR 없는 커밋 전 점검이며 병합·운영 배포는 하지 않았다.

## 실행 근거

| 검사 | 결과 |
|---|---|
| `uv run ruff check .` / `uv run ruff format --check .` | 통과 / 1520 files |
| `uv run mypy` | 1484 files 통과 |
| `uv run lint-imports --cache-dir .cache/import-linter` | 12 contracts kept |
| `uv run pytest -m '(integration or e2e) and not eval and not pair' -q --tb=short` | 490 passed, 7160 deselected, 152.52s |
| `uv run pytest -q --tb=short` | 5522 passed, 2127 deselected, 1 xfailed, 391.42s, warning 없음 |
| `uv run pytest -m 'benchmark and not eval' -q --tb=short` | 1906 passed, 5744 deselected, 112.16s |
| `DOCS_CONTRACT_REF=origin/docs/app-1298/request-language REQUIRE_CONTRACT_TESTS=1 uv run pytest tests/unit/presentation/test_contract.py -q --tb=short` | 8 passed, 6.84s (pair 아님) |
| `PAIR_SERVER_IMAGE=heymoa-app:app-1299 PAIR_AI_IMAGE=heymoa-ai:app-1298 PAIR_KEEP=1 uv run pytest -m 'pair and not eval' -q --tb=short` | 108 passed, 7542 deselected, 305.65s, warning 없음 |

짝 실행 컨테이너의 `.Image`는 AI `sha256:941dae36cb5da5a51c104f36324cd8452161ddd2c2455b204d34b1b363dff632`, server `sha256:a0a4ffca7975dd9ebed3056908ef7a8cbc47a6aed4a7b2e4463fedcabf129b04`다. 이후 변경은 테스트·문서·벤치마크·평가 코드이며 운영 소스는 이 AI 이미지와 같다.

짝 범위는 AI 직접 영어 시작·영어 승인 거절 재개, 언어 생략 한국어 회귀, 영어 notes 합성 seed에서 server가 보내는 분석 본문·snapshot과 영어 프롬프트 선택이다. server의 기존/미설정 대화 저장 언어 고정은 이 검사에서 구분 검증하지 않았다. server 담당이 보고한 4175개 검사는 별도 근거다.

Ragas: 기존 설치 범위 `>=0.4.3,<0.5`에서 collections API로 전환했다. `--collect-only -q -W error::DeprecationWarning -m 'pair and not eval'` 종료 0, 108/7652 collected, warning 없음. 일회성 로컬 `httpx.MockTransport`로 실제 AsyncOpenAI→llm_factory→Faithfulness/AnswerRelevancy→MetricResult.value 경로와 임베딩 provider.only를 단언해 통과했다. 유료 모델 호출과 품질 재측정은 하지 않았으므로 과거 점수와 비교하지 않는다. 공식 참고: https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/answer_relevance/

## 독립 tester

`4dc28b930`은 분류 stream의 upstream 실패·취소와 소비자 취소 3개를 더했다. BaseException을 삼키는 process-local mutation에서 모두 실패했다. 관련 64개 단위 검사를 두 번 통과했다. `be81262ab`는 제품 대신 fake-model 장치 자체를 확인하던 2개 검사를 삭제했다. production 변경은 없고 한국어 테스트는 보존했다.

## rules 자체 판단

- 의존 방향: language 값은 안쪽 DTO, 언어별 구현 선택과 schema·문구 변환은 infrastructure 조립 경계에 있다. import 계약 12개를 유지했다.
- 수명·격리: 각 언어 구성요소는 기동 때 만들고 공유 자원을 재사용한다. 카드 문맥은 finally로 원복한다. 큐·worker에는 명시적 DTO 언어를 전달한다.
- 한국어: 원문 정책·프롬프트는 유지했다. 기존 검사 기대 결과는 바꾸지 않았고, 승인 fixture는 현재 공개 계약으로 준비 절차만 보완했다.
- 계약: docs 작업 ref `f1190a42`에 선택 language를 반영하고 수신 계약 8개를 통과했다. docs main 병합과 운영 적용은 아직 완료되지 않았다.
- 실패: 선택기 실패·취소 전파와 영어 번역 누락의 기동 실패를 확인했다. 아래 P3의 무응답 경고 로그 차이는 남아 있다.

## 리뷰 1 — 전체 — `396a56c9be2672241a6233ecffdadc5a5dc54fbd`

CLI 종료 0, JSON is_error=false, 최종 result 확인. P1·P2 0건, P3 9건.

# APP-1298 커밋 전 점검 결과 (f6d40a4f → 396a56c9)

결론부터 말씀드리면 P1·P2는 찾지 못했고, 아래 P3 아홉 건만 남습니다. 확인은 Read·Grep·Glob만으로 했고 테스트와 검사 넷은 돌리지 않았습니다.

**확인했고 문제가 없던 지점**
- **회의 분석 언어:** 작업 객체를 만드는 곳이 `_job(request)` 한 곳뿐이라 언어가 빠지지 않습니다.
- **실시간 snapshot:** 만드는 곳이 `live_mapping.py` 한 곳뿐이라 언어가 빠지지 않습니다.
- **채팅 영어 문구:** 종류 이름 키(`NPKRED`)가 `_KINDS`와 같습니다. `CardSpec`의 필드 순서와 `_FIELDS`의 영어 키도 맞습니다.
- **영어 출력 스키마:** `_generate`를 지나는 출력 스키마 일곱 종 모두에 영어 키가 있습니다.
- **짝 대역:** fake-model의 `_FATES` 순서가 원래 순서와 같습니다.
- **선택 구현:** `ByLanguage*`가 port의 메서드를 빠짐없이 감쌉니다.
- **Ragas 픽스처:** pytest 설정이 `asyncio_default_fixture_loop_scope = "session"`이라 session 범위 async 픽스처가 안전합니다.

**확인하지 못한 것**
- docs 계약(2단계)이 `origin/main`에 들어갔는지: git 명령이 금지라 보지 못했습니다.
- 짝 검사에 쓸 server 이미지에 `notes.language`가 있는지: 보지 못했습니다.
- Ragas collections API의 시그니처: 문서를 대조하지 못했습니다.

---

- [P3][local] 한국어 턴의 「답 없음」 실패가 경고 로그를 잃습니다 — `src/heymoa/infrastructure/agent/chatbot/session.py:205-211`
  **무엇:** `raise DomainError(NO_ANSWER)`를 `yield TurnFailed(...)`로 바꾸면서 `_report_failure`를 지나지 않게 됐습니다. 그래서 한국어 경로에서도 「Agent 턴을 거절로 끝냈습니다」 경고가 남지 않습니다.
  **어떻게:** 한국어 턴에서 답이 빈 문자열이나 공백으로만 끝나는 경우입니다. 실패 프레임과 코드는 그대로이지만 로그가 사라집니다.
  **왜:** 영어 문구 `no_answer`를 붙이려고 예외 경계(`_report_failure`, 「턴의 예외 경계는 여기 하나」)를 우회했습니다. plan의 「가두는 규칙」(한국어 동작 불변)과 docstring의 단일 경계 약속에 어긋납니다. `_report_failure`에서 `NO_ANSWER`를 구분하는 쪽이 경계를 지킵니다.

- [P3][local] 영어 턴에서만 실패한 조회·웹 카드의 한 줄이 다른 문장으로 바뀝니다 — `src/heymoa/infrastructure/agent/chatbot/stream/tool_cards.py:115-120`
  **무엇:** `result.failed`이면서 영어 문구가 있으면 쓰기가 아닌 도구에도 「Could not run this tool.」를 냅니다.
  **어떻게:** 영어 턴에서 `transcripts_search`가 `failed_with(...)`로 끝나는 경우입니다. 한국어는 `None`이라 시작 줄이 그대로 남지만, 영어는 시작 줄이 실패 문장으로 바뀝니다. 실패한 쓰기는 서버가 준 구체 사유 대신 일반 문장이 됩니다.
  **왜:** 한국어 실패 본문이 새지 않게 하려는 분기가 쓰기 도구로 한정되지 않았습니다. 바로 아래 `_counted_label` docstring의 「다른 문장을 쓰면 읽던 글자가 치환됩니다」 원칙과 어긋나고, 언어별 화면 동작이 갈립니다.

- [P3][speculative] 그래프를 기동 때 무조건 첫 profile로 컴파일합니다 — `src/heymoa/infrastructure/agent/chatbot/runner.py:82-97`
  **무엇:** `prepare()`가 `ResolvedProfile` 조립을 `ChatPolicy.select_profile`(`application/policies/chat.py:514-524`)과 똑같이 한 벌 더 갖습니다. 또 컴파일 기준이 「첫 턴의 profile」에서 「yml 첫 profile」로 바뀌었고, 한국어 runner에도 적용됩니다.
  **어떻게:** `build_agent_graph`는 `profile.direct_tools()`·`delegated()`로 도구를 고릅니다(`builder.py:81,84`). 그래서 profile마다 이 값이 다르면 컴파일되는 도구 구성이 달라집니다. 실제로 다른지는 확인하지 못했습니다.
  **왜:** `writing-code.md` 「같은 규칙이 두 벌이면 하나가 틀린 것」에 해당합니다. `ResolvedProfile`에 필드가 늘면 두 곳을 같이 고쳐야 합니다.

- [P3][local] `card_text`의 키가 `code_texts()`와 대조되지 않아 영어가 조용히 한국어로 떨어집니다 — `src/heymoa/infrastructure/tools/card_texts.py:22-23` · `src/heymoa/infrastructure/policies/code_texts.py:93-268`
  **무엇:** 기동 검사는 `en.yml`의 `code/` 키와 손으로 적은 `_CHAT_TEXTS`가 같은지만 봅니다. 코드 곳곳의 `card_text("code/…", 한국어)`와 `phrases.get("code/…", 한국어)` 호출 키는 대조하지 않습니다.
  **어떻게:** 새 카드 문구를 `card_text`로 감싸고 목록 두 곳에 키를 빠뜨리면 기동 검사는 통과합니다. 그 카드는 영어 턴에서 한국어로 나갑니다. `test_card_languages`가 대표 인자만 덮어서 인자에 따라 갈리는 분기는 놓칠 수 있습니다.
  **왜:** 목록이 코드에서 모이지 않고 손으로 유지됩니다. plan 5단계는 「코드 쪽 목록 `code_texts()`가 키를 모은다」고 적었지만, 카드 키는 실제로 모이지 않습니다.

- [P3][local] plan 표와 구현이 다릅니다 — `docs/issues/APP-1298-request-language/plan.md`
  **무엇:** 다음 다섯 곳이 다릅니다.
  - **입력 빌더:** 「건드리는 것」 표는 `services/agendas/inputs.py`의 `build_*_request(language=)`를 적었지만, 구현은 `replace(request, language=…)`를 씁니다(`live_settlement.py:68,86`, `relation_link.py:194`).
  - **9단계 짝 파일:** 표는 `test_live_lane.py`·`test_meeting_analysis_lane.py`에 「추가만」 한다고 적었지만, 실제로는 새 파일 `tests/e2e/pair/test_language_lanes.py`입니다.
  - **9b 시점:** plan은 9b를 「APP-1299가 들어온 뒤」로 미뤘는데 이미 들어와 있습니다.
  - **fake-model:** `infra/fake-model/app.py`·`final_summary.py` 수정이 표에 없습니다. `_relate_output`은 언어와 무관하게 형식 자체를 바꿨습니다.
  - **`load_live_proposals`:** 운영 코드에서 쓰는 곳이 없고 `tests/unit/application/agendas/test_live_inputs.py`만 가져갑니다. 그런데도 `__all__`에 남았습니다. plan이 래퍼로 남긴다고 정한 것과는 맞습니다.

  **어떻게:** 다음 사람이 plan을 믿으면 입력 빌더에서 언어 인자를 찾게 됩니다. 9b가 끝났는지도 판단할 수 없습니다.
  **왜:** `dividing-the-work.md` 「plan이 틀렸으면 고치기 전에 문서를 고칩니다」에 걸립니다. 9b 짝은 `UPDATE notes SET language='en'`이 server 스키마에 기대므로, APP-1299가 반영되지 않은 이미지라면 짝 관문이 실패합니다. 이 부분은 server 이미지를 확인하지 못해 speculative입니다.

- [P3][local] 같은 helper `_label`이 두 벌입니다 — `src/heymoa/infrastructure/agent/analysis/meeting_links.py:244-245` · `src/heymoa/infrastructure/rendering/meeting_relation_pairs.py:56-57`
  **무엇:** 두 함수가 같은 키 접두(`code/meeting/input/`)와 같은 분기를 갖습니다.
  **어떻게:** 접두사를 바꾸면 한쪽만 고쳐질 수 있습니다.
  **왜:** `writing-code.md` 냄새 표의 「불필요한 반복」에 해당합니다.

- [P3][local] 새 `language` 수신 필드에 설명이 없습니다 — `src/heymoa/presentation/schemas/chat.py:53` · `src/heymoa/presentation/schemas/meeting_analysis.py:40` · `src/heymoa/application/dto/meeting_analysis/job.py:21,34`
  **무엇:** 형제 필드는 `Field(description=…)`나 필드 docstring을 갖는데 `language`만 맨몸입니다.
  **어떻게:** 회의 요청의 「결과를 바꾸지만 `input_version` 밖에 두는 이유」(plan의 계약 검토)가 코드에 없습니다. 그래서 나중에 `input_version`에 언어를 넣는 수정이 들어오기 쉽고, 들어오면 기존 보관본의 digest가 바뀝니다.
  **왜:** 바로 위의 `reader` 필드가 「입력 버전에 넣지 않습니다」를 docstring으로 남긴 관례와 다릅니다.

- [P3][speculative] 영어 스키마 번역 실패가 측정 구간 밖에서 올라갑니다 — `src/heymoa/infrastructure/agent/analysis/meeting.py:199-203`
  **무엇:** `localize_schema`가 `with measure(...)`와 `try` 앞에서 불립니다.
  **어떻게:** 출력 모델에 한글 설명이 새로 생겼는데 `en.yml`과 `code_texts`에 키가 없는 경우입니다. 영어 생성마다 `KeyError`가 나고, 그 호출은 `metrics.outcome`에도 실패 번역(`translate`)에도 잡히지 않습니다. 지금 스키마 일곱 종은 단위 테스트가 막고 있어 실제로 재현되지는 않습니다.
  **왜:** 번역을 측정 구간 안으로 옮기면 「터지지 않는 구조」 쪽에 맞습니다.

- [P3][local] Ragas 전환의 「배선 확인」 근거가 커밋에 없습니다 — `docs/issues/APP-1298-request-language/plan.md` 마지막 절 · `tests/evaluation/chatbot/judge.py`
  **무엇:** plan은 warning을 오류로 보는 수집 검사와 로컬 HTTP 대역으로 요청·채점 배선을 확인한다고 적었습니다. diff에는 그 테스트가 없습니다.
  **어떻게:** 따로 손으로 확인했다면 그 결과가 남지 않았고, 하지 않았다면 eval을 실제로 돌리기 전까지 `RoutedEmbeddings`의 `extra_body` 전달이 검증되지 않은 상태입니다.
  **왜:** 메모리의 「eval이 리뷰가 못 보는 것을 잡는다」에 해당합니다. 못 돌렸다면 미검증이라고 적어 두는 편이 맞습니다.

- P1·P2 없음

### 판단

- plan 불일치는 최종 구현으로 정정했다. Ragas 배선 검증 결과와 이미지·계약 검증의 확인 한계를 위에 기록했다.
- 무응답 경고 로그, 영어 실패 카드 문장, prepare의 profile 조립 중복, 카드 키 수동 목록, 렌더 라벨 helper 중복, DTO 언어 설명, schema 변환의 측정 경계는 P3 후속 후보로 남긴다. 현재 사용자 출력 계약·기동 검증·검사 관문을 막는 재현은 없으며 이 기록을 통해 차이를 숨기지 않는다.
- rules-lint의 monkeypatch 3개 파일은 기동 뒤 그래프 재컴파일 금지와 한국어 내부 용어 측정 금지 검출, 외부 CLI 진입점의 대역 배선용이다. 현재 제품 결함으로 단정하지 않는다.


## 리뷰 2 — 최종 범위 대조 — `8d5dbc94dc5f8454c878985059e720a999a23666`

Claude CLI 종료 0, JSON is_error=false, 61.06s, 최종 결과 `P1·P2 없음`을 확인했다. 이전 전체 회차 이후 제품 소스 변경은 없으므로 기존 판정을 이어받고 새 fixture·문서 세 파일과 fixture 사용처 전부를 다시 읽었다. 제품 코드 전체를 새로 읽은 회차로 표기하지 않는다.

- 기존 P3 9건 중 plan·Ragas 근거 2건은 해소, 제품 P3 7건은 위 후속 후보로 유지한다.
- plan에 남은 「기존 테스트 변경 하나뿐」 두 문장도 승인된 예외 목록으로 정정했다.
- PATCH 응답에서 다른 항목이 사라질 때 next가 실패한다는 P3는 speculative로 반려한다. 이번 PATCH는 선택 플래그만 수정하고 실제 공개 API 짝 검사에서 항목은 유지된다. 없는 동작을 대비하는 코드는 더하지 않는다.
- 합의: 확인된 잔여 P1·P2는 0건이다. 이 회차 이후 변경은 본 검증 기록과 plan 표현 정정뿐이며 제품·검사 코드는 같다.
