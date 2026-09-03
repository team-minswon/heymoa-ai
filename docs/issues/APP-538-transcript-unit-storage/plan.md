# 전사 단위 저장 구조 분리와 후보 근거 원문 렌더 — 구현 순서

- 이슈: [APP-538](https://linear.app/minswon/issue/APP-538)
- spec: docs `docs/app-538/transcript-unit-storage:projects/PRO-45-실시간-맥락-역할-경계-정리/spec/APP-538/spec.md` @ `4a54e08`
- 프로젝트 브랜치: `pro-45/실시간-맥락-역할-경계-정리` ← `dev`
- APP 브랜치: `feat/app-538/transcript-unit-storage` ← `pro-45/실시간-맥락-역할-경계-정리`
- 병합: APP → PRO 는 squash, PRO → dev 는 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | **어긋나지 않는다.** `contracts/README.md` 의 owner 표에서 `openapi3-server.yml` 이 heymoa-server 의 빌드 생성물임을 확인했다. 이 이슈는 wire 를 안 건드린다. 세그먼트 식별자와 sequence 는 스냅샷 응답에서 온 값을 그대로 저장할 뿐이라 형식을 우리가 정하지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | **갈린다.** 정정 60건 중 42건은 **이슈 본문이 인용한 값이고 원자료가 이 레포에 없다.** 내가 직접 센 것은 따로다 — `candidate_index` 컬럼별 읽는 SELECT(`kind`·`close_reason`·`evidence` 가 0), `metadata` 키별 읽는 곳(`chunk_index`·`run_key` 가 0), `note_id` 폭 불일치(한 표만 32), `embedding` 을 만지는 질의 자리. 주기 여유는 **못 쟀다** — Prometheus 에 `heymoa_live_context_stage_duration`·`model_duration` 시계열이 없고 `cycle_total` 이 258 에서 멈춰 있다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | **21개다.** src 12 · 테스트 9. 아래 「건드리는 것」에 전부 적었다. 마이그레이션은 `0010` 이 다음 번호다 |
| 되돌리기 | 복구 비용은 얼마인가 | 역마이그레이션 하나다. 옮기는 값이 전부 기존 컬럼과 `metadata` 에서 나오고 새 구조가 그것을 잃지 않는다. **다만 `downgrade` 가 실제로 값을 되돌리는지는 아직 안 봤다** — 1단계의 검증이 그것이다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 넷 중 **둘은 답이 났다** — 후보 색인에도 임베딩 모델을 남기고, 표 이름을 계약 어휘에 맞춘다. 남은 둘(근거 개수, 예산 배분)은 원장이 채워진 뒤 정하기로 했고 이번 구현을 막지 않는다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `migrations/versions/0010_*.py` | (신규) | 표 하나 신설, 컬럼 승격·삭제·개명. `downgrade` 가 값을 되돌린다 |
| `persistence/search/rows.py` | `TranscriptUnitRow`·`CandidateIndexRow` 두 클래스가 한 파일 | 표가 셋이 되므로 **파일을 나눈다.** 클래스 하나에 파일 하나 |
| `persistence/search/units.py` | 배치를 한 행으로 넣는 SQL | 발화 행을 같이 넣는다. 검색면은 발화에서 파생 |
| `application/services/live_dispatch/execution.py` | `BatchUnit` 을 조립하며 짝을 버린다 | 발화 목록을 그대로 싣는다 |
| `application/interfaces/transcript_units.py` | `BatchUnit` 이 `segment_ids`·`text` 를 따로 받음 | 발화 목록 하나로 받는다 |
| `domain/entities/transcript.py` | 커터가 본문만 모음 | 발화 짝을 같이 들고 나온다 |
| `domain/value_objects/transcript_chunk.py` | `index`·`text`·`start_ms` | 발화 목록이 붙는다 |
| `persistence/search/index.py` | 조각을 넣고 커버리지를 배열로 판정 | 발화 행을 넣고 커버리지를 자식 표로 판정 |
| `persistence/search/trgm.py`·`vector.py` | `metadata->>'start_ms'` 를 행마다 캐스팅 | 컬럼을 읽는다 |
| `persistence/search/context_index.py` | 후보 색인 12칸을 쓰고 읽음 | 7칸. `evidence` 병합 SQL 과 밀림 대조가 사라진다 |
| `application/interfaces/context_index.py` | `IndexedCandidate` 가 색인에서 온 축을 담음 | 식별자 축이 스냅샷에서 온다 |
| `agent/live/inputs/retrieve.py` | 색인이 밀렸는지 대조해 후보를 뺀다 | 대조가 사라진다. 색인이 모르는 후보도 식별자 축으로 순위에 선다. 순위 조인 키는 `ordinal` 그대로다 — cycle 안에서 유일하다 |
| `agent/live/graph.py` | `retrieve → invoke-model` | 사이에 근거 원문 조회가 하나 든다 |
| `agent/live/inputs/render.py` | 후보를 `content` 로만 보냄 | 다듬은 내용과 원문을 라벨로 갈라 보낸다 |
| `persistence/search/legacy.py` | 기동 시 옛 표 따라잡기 | **삭제.** 되돌리는 조건이 이 재편이다 |
| `infrastructure/container/__init__.py` | 기동에서 `copy_legacy_chunks` 호출 | 호출 제거 |
| `persistence/live_context/rows.py` | 시도 원장 11칸 | `metadata` 추가, `snapshot_key`·`payload_hash` 는 **이번에 안 지운다**(APP-545 뒤) |
| 테스트 9개 | 옛 스키마를 세움 | 새 스키마로. 목록은 단계마다 |

`rows.py` 를 나누는 것이 배치 결정이다. 표가 셋이 되는데 한 파일에 두면 이번 이슈가 고치려는 것을 그대로 반복한다.

## 순서

각 단계가 커밋 하나이고, 그 diff 를 사람이 읽고 다음으로 넘어간다.

### 1. 마이그레이션과 행 모델 분리

- 바꾸는 것: `0010` 마이그레이션. `rows.py` 를 표별 파일로 나눈다 — 덩어리 · 세그먼트 · 후보 색인. 매핑 클래스의 접미사를 `Row` 에서 `Record` 로 바꾼다(`Entity` 는 `domain/entities/` 와 부딪힌다)
- **후보 색인은 여기서 안 건드린다.** 칸을 지우면 질의가 없어진 칸을 읽어 5단계까지 깨진 채로 간다 — 줄이는 것과 질의를 옮기는 것은 같은 단계여야 한다
- **`metadata` 키를 지우지 않는다.** 컬럼으로 복사만 한다. 읽는 쪽은 4단계에서 옮겨가므로 그 전에 지우면 옛 행의 시각이 0 으로 나온다
- `chunk_index` 는 승격이 아니라 삭제 대상이다. 읽는 곳이 0 이라 컬럼을 만들지 않는다. `run_key` 는 8단계가 쓰므로 컬럼으로 올린다
- 새 상수: 없다. 식별자 폭은 기존 세 표의 값을 따른다
- 검증: `uv run pytest tests/integration/test_migrations.py` · `uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 이 커밋만 revert 하면 원상복구된다. **`downgrade` 를 실제로 한 번 돌려 값이 돌아오는지 본다** — 여기서 안 보면 뒤 단계에서 못 되돌린다

### 2. 배치 기록이 발화 단위를 남긴다

- 바꾸는 것: `BatchUnit` 이 발화 목록을 받는다. `units.py` 가 발화 행을 같이 넣고 검색면을 그 목록에서 만든다. `execution.py` 는 `snapshot.batch` 를 그대로 싣는다
- 새 상수: 없다. 잇는 문자는 기존 값을 그대로 쓰되 **정본을 한 곳에 둔다** — 지금 두 lane 이 다른 문자를 쓰고 그것이 APP-544 의 원인이다
- 검증: `uv run pytest tests/integration/test_transcript_units.py tests/unit/application/live/dispatch/test_unit_record.py`
- 되돌리기: 된다. 읽는 쪽이 아직 안 바뀌어 옛 경로가 살아 있다

### 3. 분석 커터도 발화 단위를 남긴다

- 바꾸는 것: `Transcript.chunks` 가 발화 짝을 들고 나온다. `TranscriptChunk` 에 발화 목록이 붙고 `index.py` 가 그것을 넣는다. 분석 lane 세그먼트에는 sequence 가 없어 그 자리는 빈다
- 새 상수: 없다
- 검증: `uv run pytest tests/unit/domain -k transcript` · `uv run pytest tests/integration/test_embeddings.py`
- 되돌리기: 된다

### 4. 읽는 쪽을 새 컬럼으로

- 바꾸는 것: 두 검색 레인이 `start_ms` 컬럼을 읽는다. 커버리지 판정이 자식 표를 본다. **그 판정이 옮겨간 뒤 `segment_ids` 배열을 지운다** — 정본이 둘인 기간이 2~3단계뿐이다
- 실제로는 두 커밋이 됐다. 레인과 판정 이전은 1·3단계 커밋에 실렸고, 배열 삭제(`0012`)는 5단계 뒤에 따로 갔다. 5단계가 먼저 착수돼 있어 순서를 바꿨다. **2026-09-03 codex 리뷰(P1)로 `0012` 와 `0011` 의 사본 칸 삭제를 이 배포에서 뺐다** — `deploy.sh` 가 컨테이너 교체 전에 upgrade 를 돌리고 실패하면 앱만 되돌려서, 같은 배포에서 지우면 옛 앱이 없는 칸을 읽는다. 이번 배포는 기본값만 주고, 삭제는 다음 배포의 후속 마이그레이션(APP-522 와 같은 자리)으로 간다
- 새 상수: 없다
- 검증: `uv run pytest tests/integration/test_trigram_search.py tests/unit/infrastructure/persistence`
- 되돌리기: 된다. 여기까지가 저장 구조 재편이고 동작은 그대로여야 한다. **같은 질의가 이전과 같은 결과를 내는지 이 단계에서 대조한다**

### 5. 후보 색인 축소

- 바꾸는 것: 마이그레이션으로 후보 색인을 7칸으로 줄인다. **6칸이 아니다** — `created_sequence` 는 `units.py` 의 배치 삽입이 후보를 역방향으로 잇는 키라, 스냅샷이 같은 값을 실어 와도 그 자리엔 스냅샷이 없다. 같은 단계에서 `context_index.py` 의 안 읽는 칸과 스냅샷이 실어 오는 칸을 지운다. `evidence` 병합 SQL 과 `_fresh` 의 밀림 대조가 같이 사라진다. 식별자 축은 스냅샷 값으로 잰다
- **개명은 안 한다.** 이 줄은 원래 표 이름을 `proposal` 로 바꾼다고 적혀 있었는데, spec 이 정한 것은 "계약 어휘에 맞춘다"이고 어휘의 정본은 계약이다. `docs` origin/main 의 `contracts/specs/openapi3-ai.yml` 에 `candidate` 가 15회, `proposal` 은 0회다. 지금 이름이 이미 계약 어휘다
- 새 상수: 없다
- 검증: `uv run pytest tests/integration/test_context_index.py tests/unit/infrastructure/agent/live`
- 되돌리기: 된다

### 6. 옛 임베딩 표 따라잡기 제거

- 바꾸는 것: `legacy.py` 와 기동 호출을 지운다. `test_legacy_backfill.py` 도 같이
- 새 상수: 없다
- 검증: `uv run pytest tests/integration -k "not legacy"`
- 되돌리기: 된다

### 7. 근거 원문 조회와 렌더 — **이 이슈에서 뺀다**

2026-09-02 에 사용자와 정해 실시간 lane 표준화 이슈로 넘겼고, **2026-09-03 에 그 자리를 [APP-545](https://linear.app/minswon/issue/APP-545) 가 받은 것으로 정했다.** 545 브랜치의 `application/dto/live/` 표준 타입(`Utterance`·`Proposal`·`Citation`·`Change`)과 선별 명제의 `said`, `CitationRole.REFERENCES` 가 이 단계의 산출물이다. 모델 입력을 `발화·명제·선별 명제` 표준으로 다시 짜는 자리에서 근거 원문(`said`)이 같이 실리고, 서버 APP-543 이 연 `REFERENCES` 인용으로 창 밖 발화를 가리킨다. 여기서 옛 모양(`heads`·`items` 평행 튜플) 위에 붙이면 그 이슈가 다시 뜯는다. 아래는 넘긴 시점의 기록이다.


- 바꾸는 것: `retrieve` 와 `invoke-model` 사이에 조회가 하나 든다. 선별을 통과한 후보에만 돈다. `render.py` 가 다듬은 내용과 원문을 라벨로 가른다
- 새 상수: **후보당 실을 근거 개수.** 값을 코드에 박지 않고 정책으로 뺀다 — 원장이 채워진 뒤 정한다. 정책에 자리를 만들고 초기값은 보수적으로 둔다
- 검증: `uv run pytest tests/unit/infrastructure/agent/live/test_render.py` · `uv run pytest -m "not eval and not integration and not e2e"`
- 되돌리기: 된다. 출력 스키마를 안 건드리므로 프롬프트 캐시가 유지된다

### 8. 시도 원장에 최소 지표 — **이 이슈에서 뺀다**

같은 날 같은 이유로 넘겼고, **2026-09-03 에 [APP-540](https://linear.app/minswon/issue/APP-540) 으로 보내기로 정했다.** APP-545 는 모델 입력 표준까지만 받았고 원장 지표는 안 했다. 원장에 남길 것이 "선별 목록" 이 아니라 모델 입력의 번호 표(줄·슬롯·근거의 id 순서 전체)로 넓어졌고, 그 모양은 표준화 이슈가 정한다. 아래는 넘긴 시점의 기록이다.


- 바꾸는 것: `live_context_attempts` 에 `metadata` 컬럼. 모델 · 프롬프트 · 모델 호출 시간 · 전체 시간 · 선별 목록 · 제외 수를 남긴다
- 새 상수: 없다
- 검증: `uv run pytest tests/integration/test_live_context_persistence.py`
- 되돌리기: 된다. 이 단계가 빠져도 앞의 일곱은 선다 — **시간이 모자라면 여기를 잘라 APP-540 으로 보낸다**

## 마지막 관문

여섯 단계가 끝난 뒤 한 번 통째로 돈다. **2026-09-02 부터 `tests/unit/infrastructure/server/test_server_contract.py` 3건은 이 브랜치와 무관하게 빨갛다** — docs `origin/main` 에 APP-543 계약 미러(#50)가 병합돼 경로 이름이 바뀌었고, 그것을 따라가는 것은 APP-545 다.

```
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

레지스트리의 `MOA_VERIFY` 전문이다. `CLAUDE.md` 의 「검사 넷」은 여기에 `uv run ruff format --check .` 를 하나 더 적고 있다 — **두 정본이 갈려 있고 이 이슈가 고칠 대상은 아니다.** 넓은 쪽을 돌린다.

PR 을 쓰는 레포라 마지막 관문이 유일한 관문은 아니다. 다만 `pair` 검사는 `heymoa-app:local` 이미지가 있어야 돌고, 이 이슈는 계약을 안 건드리므로 필수는 아니다.

## 안 하는 것

- **`snapshot_key`·`payload_hash` 삭제.** 계약에서 사라지는 것은 맞지만 APP-545 와 그 후속이 받는다. 여기서 지우면 서버 배포 전에 복구 경로가 끊긴다
- **표면형 축을 발화 단위로 내리기.** 재기 전에 안 바꾼다 (spec 범위 밖)
- **희소 벡터 자리.** 저장 타입도 생산자도 없다
- **챗봇 검색 문맥 확장.** [APP-544](https://linear.app/minswon/issue/APP-544) 가 붙는 증상을 먼저 뗀다
- **옛 행 백필.** 배포 뒤 시작한 회의는 온전하다
- **주기 여유 측정.** 8단계가 원장을 채우면 그 값으로 잰다. 이번 이슈가 재지 않는다
