# 안쪽부터 바깥으로 — 상태·정책·조율을 먼저 세우고 마지막에 붙인다

- 이슈: [APP-466](https://linear.app/minswon/issue/APP-466)
- spec: docs `origin/main:projects/PRO-33-회의-중-맥락-연결/spec/APP-466/spec.md` @ `8f39e80`
- 프로젝트 브랜치: `pro-33/회의-중-맥락-연결` ← `dev`
- APP 브랜치: `feat/app-466/live-dispatch` ← `pro-33/회의-중-맥락-연결`
- 병합: APP → PRO 는 `squash`, PRO → `dev` 는 `rebase`
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | **어긋나지 않는다.** `origin/main:contracts/specs/openapi3-ai.yml` 의 path 는 `/internal/v1/analyses` · `agent-chats/{chatId}/messages` · `agent-chats/{chatId}/approvals/{approvalId}` 셋뿐이고 이 이슈는 표면을 더하지 않는다. **다만 소비할 server 계약이 아직 없다** — `openapi3-server.yml` 에서 `transcript-updates` · `transcript-segments` 검색 0건이다. APP-451 이 발행한다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | **왕복 p50 5.7초(n=44)는 직접 뽑았다** — Grafana Loki 의 `분석을 마쳤습니다` 로그, 30일 전수. 회의 종료 분석의 값이라 실시간 상한 어림이고 spec 도 그렇게 적었다. 최장 발화는 n=1 이라 하한이다. **추가로 확인한 것**: `tiktoken.encoding_for_model("gpt-5.6-luna")` 가 `KeyError` 다. 토큰 계산에 chat 모델 인코더를 쓸 수 없다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | **기존 호출자가 없다** — 신규 lane 이고 `TranscriptAnalysisService` 를 건드리지 않는다. 마이그레이션은 Alembic 이고 `migrations/versions/` 최신이 `0006` 이라 다음은 `0007` 이다. 테이블 모델은 어댑터와 같은 파일에 두는 선례가 있다(`analysis_archive.py` 의 `AnalysisResultRow`). 포트 더블은 `tests/doubles/ports.py` 에 모인다(`Archive` · `Running`). 주기 태스크 자리는 `container.py:156` 의 `asyncio.create_task(drift.watch(...))` 옆이다 |
| 되돌리기 | 복구 비용은 얼마인가 | **싸다.** 정본을 쓰지 않으므로 되돌리면 `heymoa_ai` 에 테이블 하나가 남고 아무도 안 읽는다. `0007` 은 `down_revision` 체인이라 `downgrade` 로 지운다. 워터마크 행을 지우면 회의를 처음부터 다시 읽을 뿐 유실이 없다 — 원본이 heymoa-server 에 있다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | **시작값은 확정됐다** — 토큰 임계 150 · 시간 임계 15초 · 폴링 1초 · 재시도 상한 3회. 열린 질문 넷은 값이 아니라 **튜닝 대상**이고 실시간 lane 이 돌아야 답이 난다. 착수를 막지 않는다. 새로 물을 것은 없다 |

### 검토 중 정한 것 하나

토큰을 세는 인코더는 **`TiktokenMeasure(settings.llm.embedding_model)`(= `cl100k_base`)를 재사용한다.** chat 모델 인코더가 `tiktoken` 에 없고, 마감 임계는 경험적으로 조정할 휴리스틱이라 인코딩이 정확히 chat 모델의 것일 필요가 없다.

**같은 숫자를 프롬프트 상한 검증에 재사용하지 않는다.** 그쪽은 정확도가 필요하고 이 값은 근사다.

## 무엇을 건드리나

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `migrations/versions/0007_meeting_progress.py` | (신규) | 회의별 진행 상태 테이블. `down_revision = "0006"` |
| `src/heymoa/infrastructure/persistence/meeting_progress.py` | (신규) | 테이블 모델과 `MeetingProgress` 구현. 워터마크 전진은 **조건부 UPDATE** 로 단조를 구조에 박는다 |
| `src/heymoa/application/interfaces/live/` | (신규 폴더) | `interfaces/` 직속이 이미 8개라 폴더로 올린다 |
| `…/live/progress.py` | (신규) | `MeetingProgress` port |
| `…/live/segments.py` | (신규) | `SegmentSource` port — 진행 중 노트 조회와 `sequence` 범위 조회 |
| `…/live/classifier.py` | (신규) | `ContextClassifier` port. **부르는 쪽이 정의한다.** 구현은 APP-452 |
| `src/heymoa/application/dto/live_batch.py` | (신규) | 마감된 묶음. 경계를 넘는 단순 데이터 |
| `src/heymoa/application/policies/batching.py` | (신규) | 임계·재시도 상한·마감 판정. 순수 함수 |
| `src/heymoa/application/services/live_dispatch.py` | (신규) | 조율 use case — 마감 판정, 포기 경로, 회수 |
| `src/heymoa/infrastructure/server/segments.py` | (신규) | `SegmentSource` 의 HTTP 구현. 봉투는 `context_source.py` 방식을 따른다 |
| `src/heymoa/domain/exceptions.py` | `DomainError` 계열 다섯 | 재시도해도 같은 결과인 실패를 나타내는 예외 하나 추가 |
| `src/heymoa/application/policies/failures.py` | 계약 코드로만 분류 | **재시도 가능 여부 축**을 더한다. 계약 코드 표는 안 건드린다 |
| `src/heymoa/infrastructure/config/settings.py` | LLM·DB·server 설정 | 임계 넷을 설정으로 뺀다 |
| `src/heymoa/infrastructure/container.py` | 조립과 `drift.watch` 태스크 | 조율 조립과 주기 태스크 하나 추가 |
| `tests/doubles/ports.py` | `Archive` · `Running` 등 | 새 port 셋의 더블 |

**모델을 부르는 코드가 없다.** 이 이슈는 `ContextClassifier` port 를 정의만 하고 부른다. 구현은 APP-452 이므로 그때까지 더블로 돈다.

## 순서

### 1. 진행 상태 테이블과 어댑터

- 바꾸는 것: `0007` 마이그레이션, `persistence/meeting_progress.py`, `interfaces/live/progress.py`
- **워터마크 전진을 조건부 UPDATE 로 짠다.** 규율이 아니라 제약으로 단조를 지킨다
- 검증: `uv run pytest tests/integration -q` — `test_locks.py` 가 실제 DB 를 쓰는 선례다
- 되돌리기: 이 커밋만 revert 하면 테이블이 남는다. `alembic downgrade` 로 지운다

### 2. 전사 조회 port 와 더블

- 바꾸는 것: `interfaces/live/segments.py`, `dto/live_batch.py`, `tests/doubles/ports.py`
- **HTTP 구현은 아직 안 만든다.** 계약이 server 에 아직 없으므로 port 와 더블로 형태를 먼저 고정한다
- 검증: `uv run pytest tests/unit -q && uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 부르는 곳이 없어 revert 가 자유롭다

### 3. 마감 판정 정책

- 바꾸는 것: `policies/batching.py`
- 토큰 임계·시간 임계·종료 경계·단일 발화 초과를 순수 함수로. **발화 경계에서만 자른다**
- 검증: `uv run pytest tests/unit -q`
- 되돌리기: 순수 함수라 자유롭다

### 4. 조율 use case

- 바꾸는 것: `services/live_dispatch.py`
- 회의별 잠금, 마감 판정 호출, 워터마크 전진. 잠금은 `PgSingleFlight` 를 주입받는다
- 검증: `uv run pytest tests/unit -q`
- 되돌리기: 조립 전이라 자유롭다

### 5. 실패 분류와 포기 경로

- 바꾸는 것: `domain/exceptions.py`, `policies/failures.py`, `services/live_dispatch.py`
- **재시도해도 같은 결과인 실패는 재시도를 소모하지 않는다.** 상한을 넘긴 것과 함께 포기 구간으로 기록하고 워터마크를 전진시킨다
- 검증: `uv run pytest tests/unit -q && uv run mypy`
- 되돌리기: 포기 기록이 테이블에 남지만 읽는 곳이 없어진다

### 6. 회수

- 바꾸는 것: `services/live_dispatch.py` 의 주기 점검
- 조건은 **종료 경계를 받았는데 워터마크가 못 미치는 회의** 하나다. 시간 조건을 넣지 않는다
- 검증: `uv run pytest tests/unit -q`
- 되돌리기: 자유롭다

### 7. 조립과 HTTP 어댑터

- 바꾸는 것: `infrastructure/server/segments.py`, `config/settings.py`, `container.py`
- 주기 태스크를 `drift.watch` 옆에 붙인다. 설정에 임계 넷을 뺀다
- 검증: **검증 전문**
- 되돌리기: 태스크가 안 뜨고 나머지는 죽은 코드로 남는다

## 마지막 관문

7단계에서 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 통째로 한 번 돈다.

`lint-imports` 를 특히 본다 — `application` 이 `infrastructure` 를 보면 안 되고, 새 port 가 그 경계를 지키는지가 여기서만 걸린다.

**`pytest` 에 `-m` 을 직접 주지 않는다.** `addopts` 의 `not eval` 이 풀려 과금되는 eval 이 같이 돈다.

## 안 하는 것

- **후보 분류와 수정 판정** — APP-452. 이 이슈는 `ContextClassifier` port 를 정의만 한다
- **실제 server 응답과의 통합 검증** — APP-451 이 계약을 발행한 뒤다. 그때 어댑터만 대조한다
- **임계값 튜닝** — 실시간 lane 이 돌아야 실측이 나온다. spec 의 열린 질문 넷이 그것이다
- **eval 규칙의 상한 공백** — `rule_no_invented_actions` 와 `rule_no_missing_actions` 가 `_wants_actions` 로 배타적이라 할 일이 있는 케이스에 상한이 없다. **현재 회의 종료 lane 의 구멍이고 이 이슈와 무관하다.** 아직 이슈 번호가 없다
- **프로젝트 브랜치 이름 정정** — `pro-33/realtime-meeting-context` 가 원격에 남아 있다. 이 plan 의 base 는 `pro-33/회의-중-맥락-연결` 이고, 옛 브랜치는 지워야 한다
