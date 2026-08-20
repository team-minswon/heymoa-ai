# 도메인부터 프롬프트로 — 표를 먼저 세우고 모델을 마지막에 붙인다

- 이슈: [APP-452](https://linear.app/minswon/issue/APP-452)
- spec: **이 폴더의 [`spec.md`](spec.md) (초안).** docs 레포에 아직 없다 — `/moa:spec APP-452` 로 옮기면 그때 경로와 SHA 를 여기 적는다
- 프로젝트 브랜치: `pro-33/회의-중-맥락-연결` ← `dev`
- APP 브랜치: `feat/app-452/context-classifier` ← `pro-33/회의-중-맥락-연결`
- 병합: APP → PRO 는 `squash`, PRO → `dev` 는 `rebase`
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

**선행이 안 끝났다.** [APP-466](https://linear.app/minswon/issue/APP-466) 이 `ContextClassifier` port 와 묶음 DTO 를 정의한다. 그것이 병합되기 전에는 이 계획의 1단계부터 형태가 흔들린다.

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | **어긋나지 않는다.** `openapi3-ai.yml` 에 표면을 더하지 않는다. 후보 조회와 delta 전달은 heymoa-server 계약이고 APP-453 이 발행한다 — **아직 없다** |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | **묶음당 후보 수 분포는 재본 적이 없다.** spec 이 짐작으로 표시했다. 골든셋은 직접 열어 확인했다 — `tests/evaluation/analysis/cases/` 6건, `expect` 키가 `min_action_lines`·`must_mention`·`unknown_names` 등 **규칙형이고 항목 단위 기대 목록이 없다** |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | **마이그레이션이 없다** — 이 이슈는 저장하지 않는다. 호출자는 APP-466 의 조율 use case 하나뿐이고 아직 없다. 프롬프트는 `config/prompts.yml` 에 이름으로 들어가고 `PromptSource.resolve` 가 찾는다. 구조화 출력은 `agent/analysis/section.py` 의 `STRICT`·`create_model`·`call_linked` 가 선례다 |
| 되돌리기 | 복구 비용은 얼마인가 | **싸다.** 정본을 안 쓰고 테이블도 안 만든다. 되돌리면 port 구현이 사라지고 조율이 부를 대상을 잃을 뿐이다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | **넷 다 안 났고, 넷 다 착수를 막지 않는다.** 상한 값·선별 시점·정밀 측정용 골든 데이터·쪼갠 판 비교는 전부 **돌려본 뒤** 정할 것이고, spec 이 무엇을 보고 정할지까지 적었다 |

### 검토 중 정한 것 둘

**프롬프트 캐시 경계를 회의 메타 끝에 둔다.** 열린 후보가 매 호출 바뀌므로 그 뒤는 캐시하지 않는다. `prompts.yml` 머리의 경고(*"분석 셋의 system prompt 는 바이트 단위로 같아야 한다"*)와 같은 이유이고, 이 lane 은 호출이 하나라 그 제약이 더 단순하다.

**개수 상한을 `sections.yml` 방식으로 두지 않는다.** 저쪽은 섹션마다 다른 값을 갖지만 여기는 호출이 하나이고 묶음 크기와 무관한 고정값이라, 정책 객체에 필드 하나면 된다.

## 무엇을 건드리나

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/domain/entities/candidate.py` | (신규) | `ContextCandidate` — **근거가 비면 거부한다.** `MeetingItem` 을 재사용하지 않는다 |
| `src/heymoa/domain/value_objects/candidate_kind.py` | (신규) | 후보 유형. `StrEnum`, `SpeakerState` 가 선례 |
| `src/heymoa/application/policies/classification.py` | (신규) | 개수 상한·지시문·유형 목록 |
| `src/heymoa/application/services/live_context.py` | (신규) | 분류 use case. `ContextClassifier` port(APP-466 정의)를 구현하는 쪽이 아니라 **그 port 뒤에 놓일 것을 조립하는 자리** |
| `src/heymoa/infrastructure/agent/live/__init__.py` | (신규 폴더) | 실시간 분류. **`StateGraph` 를 쓰지 않는다** — 호출이 하나라 그래프가 오버헤드다 |
| `…/live/schema.py` | (신규) | 구조화 출력. `section.py` 의 `STRICT` + `create_model` 방식 |
| `…/live/render.py` | (신규) | 열린 후보와 묶음을 프롬프트 본문으로. 번호를 붙이고 표를 만든다 |
| `…/live/resolve.py` | (신규) | 번호 → 식별자 되돌리기. **표에 없는 값은 버리고 센다.** `section.py` 의 `_resolve` 가 선례 |
| `…/live/classifier.py` | (신규) | `ContextClassifier` 구현. 모델 호출 하나 |
| `src/heymoa/infrastructure/config/prompts.yml` | 분석·채팅 프롬프트 | 실시간 분류 system prompt 하나 추가 |
| `src/heymoa/infrastructure/observability/metrics.py` | 항목·근거·드롭 카운터 | **상한 포화 · 새 후보:수정 · 후보별 수정 횟수** 를 더한다 |
| `src/heymoa/infrastructure/container.py` | 조립 | 분류 조립 |
| `tests/doubles/ports.py` | 포트 더블 | 후보 조회 더블 |

**`interfaces/live/` 는 APP-466 이 만든다.** 이 이슈는 그 폴더에 파일을 더하지 않는다 — port 를 정의하는 쪽은 부르는 쪽이다.

## 순서

### 1. 도메인 타입

- 바꾸는 것: `domain/entities/candidate.py`, `domain/value_objects/candidate_kind.py`
- **근거가 비면 거부한다.** `MeetingItem` 과 규칙이 정반대인 이유를 docstring 한 줄로 남긴다
- 검증: `uv run pytest tests/unit -q && uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 부르는 곳이 없어 자유롭다

### 2. 번호 표와 되돌리기

- 바꾸는 것: `agent/live/render.py`, `agent/live/resolve.py`
- 전사와 열린 후보에 번호를 붙이고, 모델이 답한 번호를 표로 되돌린다. **표에 없는 값은 버리고 사유별로 센다**
- 검증: `uv run pytest tests/unit -q`
- 되돌리기: 순수 변환이라 자유롭다

### 3. 구조화 출력 스키마

- 바꾸는 것: `agent/live/schema.py`, `policies/classification.py`
- 개수 상한은 **묶음과 무관한 고정값**이다. 상한은 발행 스키마에만 걸고 검증으로 걸지 않는다 — `section_schema` 와 같은 이유
- 검증: `uv run pytest tests/unit -q && uv run mypy`
- 되돌리기: 자유롭다

### 4. 프롬프트

- 바꾸는 것: `config/prompts.yml`
- **캐시 경계가 회의 메타 끝**이다. 열린 후보는 그 뒤에 온다
- 검증: `uv run pytest tests/unit -q` — 프롬프트 이름 해석이 깨지지 않는지
- 되돌리기: 자유롭다

### 5. 분류기

- 바꾸는 것: `agent/live/classifier.py`
- 모델 호출 하나. 타임아웃을 호출 안에 건다 — `section.py` 가 왜 `add_node(timeout=)` 이 아닌지 적어둔 것과 같은 이유
- 검증: `uv run pytest tests/unit -q` — 가짜 모델로. `test_analysis_graph.py` 의 `FakeModel` 이 선례
- 되돌리기: 조립 전이라 자유롭다

### 6. 지표

- 바꾸는 것: `observability/metrics.py`
- **상한 포화 · 새 후보:수정 · 후보별 수정 횟수** 셋. 셋이 짝이라 함께 읽는 규칙을 주석이 아니라 spec 이 갖는다
- 검증: `uv run pytest tests/unit -q`
- 되돌리기: 계측이라 본 기능에 영향이 없다

### 7. 조립

- 바꾸는 것: `services/live_context.py`, `container.py`, `tests/doubles/ports.py`
- 검증: **검증 전문**
- 되돌리기: 조립만 빠지고 나머지는 죽은 코드로 남는다

## 마지막 관문

7단계에서 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 통째로 돈다.

`lint-imports` 를 특히 본다 — `domain` 은 pydantic 도 못 쓰므로 `ContextCandidate` 는 dataclass 여야 하고, 그 경계가 여기서만 걸린다.

**`pytest` 에 `-m` 을 직접 주지 않는다.** `addopts` 의 `not eval` 이 풀려 과금되는 eval 이 같이 돈다.

## 안 하는 것

- **묶음의 경계와 재시도** — APP-466
- **후보 저장과 식별자 발급** — heymoa-server (APP-453). 계약이 아직 없어 더블로 돈다
- **열린 후보 선별** — 열린 후보 수와 나이 분포를 보고 정한다. 그전에 "왜 안 닫히나"를 먼저 본다
- **추출·해소를 갈라 재는 골든 데이터** — 새 데이터가 필요하다. 지표 셋으로 먼저 방향을 보고, 부족하다고 말할 때 만든다
- **eval 규칙의 상한 공백** — `rule_no_invented_actions` 와 `rule_no_missing_actions` 가 `_wants_actions` 로 배타적이라 할 일이 있는 5개 케이스에 상한이 없다. **현재 회의 종료 lane 의 구멍이고 이 이슈와 무관하다.** 이슈 번호가 아직 없다
