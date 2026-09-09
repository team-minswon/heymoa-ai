# 제품 AI 코드 위의 실험 실행 체계 — 구현 순서

- 이슈: [APP-559](https://linear.app/minswon/issue/APP-559)
- spec: docs `docs/app-559/experiment-runner:projects/PRO-46-제품-AI-코드-기반-실험-체계-통합/spec/APP-559/spec.md` @ `202f7a4`
- 프로젝트 브랜치: `pro-46/제품-AI-코드-기반-실험-체계-통합` ← `dev`
- APP 브랜치: `feat/app-559/experiment-runner` ← `pro-46/제품-AI-코드-기반-실험-체계-통합`
- 병합: APP → PRO는 squash(PR, 검사 넷 통과 뒤). PRO → dev는 rebase(560·561이 다 들어온 뒤 한 번)
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. `benchmarks/`는 `contracts/specs/*.yml`이 정하는 경로·스키마를 하나도 만들지 않고, 제품 use case를 안에서 부를 뿐이다. `openapi3-ai.yml`·`asyncapi-server-ai.yml`은 손대지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec의 수치는 `tests/replay/` 코드 줄 수(`wc -l`로 2,150)뿐이다. 그 밖의 값은 코드 심볼(`GatewayUsage`, `Manifest.ok`)을 가리키고 옮겨 적지 않았다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `tests.replay`를 import하는 곳은 `tests/replay/` 안(cli→session→ledger)과 `tests/replay/test_*.py`뿐이다. `cli.py`가 `tests/doubles/ports.SnapshotShortlistIndex`를 쓴다. `ModelRegistry.chat_model`은 `container/__init__.py`의 `_assemble`, `tests/replay/cli.py`, `tests/evaluation/conftest.py`가 부르고 제품 코드는 안 바꾼다. 마이그레이션 없음. 검사 설정 세 곳(`[tool.mypy].files`, `[tool.ruff].src`, `[tool.importlinter].root_packages`)이 `benchmarks/`를 모르므로 1단계에서 편입한다 |
| 되돌리기 | 복구 비용은 얼마인가 | 파일과 패키지를 더할 뿐이다. DB·계약·제품 코드 변경 없음. `tests/replay` 이동은 ontology가 고정 커밋 `4e2f86a`로 부르던 경로에 영향이 없다. 못 되돌리는 것은 유료 실행 비용뿐이고 replay·fake만으로 검사 넷이 돈다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 셋 중 둘은 이 plan이 정한다. 게이트웨이 실비 필드는 코드 어디에도 없어(`usage.py`의 이름 목록·테스트 픽스처에 `cost` 없음) record 회차 1건을 돌린 뒤 원시 응답으로 확인하는 절차로 남기고 그 전까지 실비 열은 "미확인"이다. 회차 디렉터리 이름은 ontology 규칙(`vNNN-YYYY-MM-DD-<workflow>-<slug>`)을 따른다. 임베딩 카세트 키는 모델 slug와 입력 텍스트 sha256이다 |

spec 검토 중 하나를 고쳤다. 진입점을 `project.scripts`에 등록하면 `benchmarks`를 wheel 패키지에 넣어야 해서(`[tool.hatch.build.targets.wheel].packages`가 `src/heymoa`뿐) 제품 이미지에 실험 코드가 들어간다. spec `202f7a4`가 `python -m benchmarks`로 정정했다.

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `pyproject.toml` | mypy·ruff·import-linter가 `src`·`tests`·`scripts`만 본다 | `benchmarks`를 셋에 편입. import-linter 계약 둘 추가(`benchmarks` → `heymoa.presentation`·`heymoa.main` 금지, `heymoa` → `benchmarks` 금지). 새 의존 없음 |
| `benchmarks/__init__.py` · `__main__.py` · `cli.py` | (신규) | `python -m benchmarks run|replay|ledger` 진입점 |
| `benchmarks/runs/definition.py` | (신규) | 회차 정의 yaml을 읽는 pydantic 모델. run·workflow·axis·arms(오버라이드)·dataset·mode·prereg·paid |
| `benchmarks/runs/preflight.py` | (신규) | 띄우기 전 검사. 사전등록 필수 필드·미커밋 변경·팔 존재·데이터셋 실물·단위·카세트 존재(replay)·정책 오버라이드 검증·유료 플래그 |
| `benchmarks/runs/manifest.py` | (신규) | ontology `Manifest` 필드를 상위 호환으로 잇고 workflow·mode·정책 hash·카세트 hash·단가 hash·실패 건수·토큰 5종·USD를 더한 dataclass. 회차 디렉터리에 씀 |
| `benchmarks/runs/recording.py` | (신규) | 회차 디렉터리 만들기, `records.jsonl` 한 줄 쓰기, 정의 스냅숏 저장 |
| `benchmarks/cassette/store.py` | (신규) | 키(sha256) → 응답 JSON 파일. record·replay·live 모드 enum |
| `benchmarks/cassette/chat_model.py` | (신규) | `BaseChatModel`을 감싸 `_agenerate`·`_astream`을 카세트로 돌리는 모델. `bind_tools`·`with_structured_output`은 안쪽에 위임하고 결과 runnable 안의 호출을 다시 감싼다 |
| `benchmarks/cassette/embeddings.py` | (신규) | `Embeddings`를 같은 방식으로 감싼다 |
| `benchmarks/cassette/registry.py` | (신규) | `ModelRegistry`를 상속해 `chat_model`이 감싼 모델을 돌려주는 `CassetteRegistry` |
| `benchmarks/budget/pricing.py` · `pricing-snapshot-2026-08-26.yaml` | (신규) | 단가 스냅숏 로더와 `GatewayUsage` → USD 환산. 스냅숏 값은 ontology `conf/research/pricing-snapshot-2026-08-26-luna.yaml`을 날짜·출처 URL과 함께 그대로 가져온다 |
| `benchmarks/budget/ledger.py` | (신규) | 회차 상한 예약·실비 기록·초과 판정. `benchmarks/experiments/ledger.json`에 저장 |
| `benchmarks/workflows/adapter.py` | (신규) | adapter Protocol: 케이스 하나를 받아 기록 한 줄을 돌려준다. 조립은 `container`의 builder로 |
| `benchmarks/workflows/live.py` | (신규) | 실시간 분류 adapter. `tests/replay/cli.py`의 `_one`·`_live_classifier`·`LiveUsage`·기록 함수들을 옮기고 팔 오버라이드를 `build_live_context_classifier`의 kwargs로 잇는다 |
| `benchmarks/live/session.py` · `ledger.py` · `normal_form.py` | `tests/replay/`에 있다. 테스트가 아니라 cycle 정의와 원장 참조 구현이다 | 그대로 옮긴다. import 경로만 바뀐다 |
| `tests/replay/cli.py` | 실시간 lane replay CLI, 757줄 | 삭제. `benchmarks/workflows/live.py`와 `python -m benchmarks run`이 대체한다 |
| `tests/replay/test_session.py` · `test_ledger.py` · `test_normal_form.py` | `tests/replay`의 단위 테스트 | `tests/unit/benchmarks/live/`로 옮긴다. import 경로만 바뀐다 |
| `tests/unit/benchmarks/` | (신규) | definition·preflight·manifest·cassette·pricing·ledger·live adapter 단위 테스트 |
| `benchmarks/experiments/` | (신규, 회차 산출 자리) | `.gitignore`에 `benchmarks/experiments/*/cassette/`·`records.jsonl`을 넣는다. manifest·정의 스냅숏·report.md는 커밋 대상 |
| `docs/design/experiments.md` · `docs/README.md` | 없음 / 문서 색인 | 회차 정의·디렉터리·모드·예산을 한 장으로. 색인에 한 줄 |
| `tests/evaluation/README.md` | `execution.py`·`Once` 설명 | `tests/replay`가 옮겨 갔다는 한 줄 |

배치 결정 셋. `benchmarks/live/`는 cycle 정의(session·ledger·normal_form)이고 `benchmarks/workflows/live.py`는 그것을 제품 분류기에 물리는 adapter다. 둘을 한 폴더에 두면 "정의"와 "조립"이 섞인다. 카세트 registry는 `ModelRegistry` 상속이라 제품 코드를 안 고친다. 단위 테스트는 `benchmarks/` 안이 아니라 `tests/unit/benchmarks/`다. `testpaths`가 `tests`이고 `benchmarks/`를 pytest가 줍지 않아야 회차 파일이 테스트로 오인되지 않는다.

## 순서

### 1. `benchmarks/` 패키지 뼈대와 검사 편입

- 바꾸는 것: `benchmarks/__init__.py`(빈 파일), `pyproject.toml`의 mypy `files`·ruff `src`·import-linter `root_packages`에 `benchmarks` 추가, 계약 둘 추가. `.gitignore`에 회차 산출 패턴
- 검증: `uv run ruff check benchmarks && uv run mypy benchmarks && uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 이 커밋만 revert하면 원상복구

### 2. `tests/replay` 정의 셋을 `benchmarks/live/`로 이동

- 바꾸는 것: `session.py`·`ledger.py`·`normal_form.py` → `benchmarks/live/`. `cli.py`의 import를 새 경로로. 테스트 셋 → `tests/unit/benchmarks/live/`. `git mv`로 이력을 잇는다
- 검증: `uv run pytest tests/unit/benchmarks -m "not eval and not pair" && uv run mypy`
- 되돌리기: revert 하나

### 3. 회차 정의와 사전등록 검사

- 바꾸는 것: `benchmarks/runs/definition.py`(pydantic, yaml 로더), `benchmarks/runs/preflight.py`(사전등록 필수 필드는 ontology `compose.py`의 `REQUIRED_PREREG`와 같은 일곱: question·metric·unit·decision·n_min·measurable·baseline_measured. 미커밋 변경은 `git status --porcelain`, 팔 둘 이상, axis 하나, 유료면 max_usd). 데이터셋 실물·카세트 존재 검사는 5·7단계에서 붙인다. 정의 예시 하나를 `benchmarks/runs/examples/live-smoke.yaml`로
- 검증: `uv run pytest tests/unit/benchmarks/runs -m "not eval and not pair"` — 필수 필드 누락·n_min 100 미만·팔 하나·더러운 트리 각각이 거부되는 테스트
- 되돌리기: revert 하나

### 4. manifest와 회차 디렉터리 기록

- 바꾸는 것: `benchmarks/runs/manifest.py`(필드는 ontology `Manifest` 전부 + workflow·mode·policy_hash·cassette_hash·pricing_hash·failed·aborted·토큰 5종·estimated_usd·actual_usd·tokenizer_version. `ok`는 finished이고 actual==expected). `benchmarks/runs/recording.py`(디렉터리 이름 `vNNN-YYYY-MM-DD-<workflow>-<slug>`, 정의 스냅숏 `config.yaml`, `records.jsonl` append, manifest write). 프롬프트 hash는 `StaticPrompts`가 읽는 yml의 키별 sha256, 정책 hash는 `heymoa.yml`·`live.yml`·`profiles.yml`·`sections.yml`·`prompts.yml` 바이트의 sha256
- 검증: `uv run pytest tests/unit/benchmarks/runs -m "not eval and not pair"` — manifest 왕복(write→from_json), `ok` 판정, 실패 케이스도 records에 한 줄 남는 것
- 되돌리기: revert 하나

### 5. 카세트 — record·replay 왕복 spike

- 바꾸는 것: `benchmarks/cassette/store.py`(키 sha256, 파일 하나에 응답 JSON과 usage), `chat_model.py`, `embeddings.py`, `registry.py`. 키는 `ClientOptions.cache_key` + 메시지 직렬화 + 요청을 바꾸는 bind kwargs(tools·response_format·text). replay 모드에서 miss면 `CassetteMissError`. 이 단계가 가장 위험하다 — 제품이 `with_structured_output`·`bind_tools`·`streaming=True`를 쓰므로 감싼 모델이 그 셋을 통과시켜야 한다
- 검증: `uv run pytest tests/unit/benchmarks/cassette -m "not eval and not pair"` — 안쪽 모델로 `tests/doubles/models.StructuredChatModel`을 끼워 `LangGraphAnalyzer` 섹션 하나를 record로 돌리고, 같은 입력을 replay로 돌려 `AnalysisResult`가 같은지. replay에서 안쪽 모델이 0번 불린 것. miss가 예외인 것. 임베딩도 같은 왕복
- 되돌리기: revert 하나. 이 단계가 막히면 spec의 카세트 경계를 다시 본다 — 그때는 plan을 멈추고 ③ 댓글

### 6. 단가 스냅숏과 예산 원장

- 바꾸는 것: `benchmarks/budget/pricing.py`(스냅숏 yaml 로더, `GatewayUsage` × 단가 → Decimal USD, 캐시 읽기·쓰기 배수 반영), `pricing-snapshot-2026-08-26.yaml`(ontology 값 그대로, `as_of`·`source_url` 포함), `ledger.py`(reserve·record_usage·초과 시 `BudgetExceeded`, json 저장). 단가 파일 sha256이 manifest의 `pricing_hash`
- 검증: `uv run pytest tests/unit/benchmarks/budget -m "not eval and not pair"` — 환산값이 손으로 계산한 값과 같음, 상한 초과 예약 거부, 같은 run 재예약은 같은 값이면 통과
- 되돌리기: revert 하나

### 7. adapter 인터페이스와 실시간 분류 adapter

- 바꾸는 것: `benchmarks/workflows/adapter.py`(Protocol과 `Record` dataclass), `benchmarks/workflows/live.py`(`cli.py`의 `_one`·`_live_classifier`·`LiveUsage`·`_summary`·`_delta_rows`·`_cycle_rows`·`_segment_rows`·`_shortlist_rows`·`_drop_rows` 이동. `ModelRegistry` 자리에 `CassetteRegistry`. 팔 오버라이드는 정의의 `overrides`(effort·shortlist_items·window_tokens·embeddings)를 `build_live_context_classifier` kwargs로). `tests/replay/cli.py` 삭제. 데이터셋 실물 검사(세션 JSONL 경로 존재)를 preflight에 추가
- 검증: `uv run pytest tests/unit/benchmarks/workflows -m "not eval and not pair"` — fake 분류기로 합성 세션 둘을 돌려 기록 한 줄의 키가 아래 대응표와 같음. `grep -rn "tests.replay" src tests scripts benchmarks`가 0건
- 되돌리기: revert 하나

`cli.py`가 내던 필드와 새 adapter의 자리. 누락이 없어야 ontology 채점기(`live/reports.py`)가 같은 모양을 읽는다.

| `cli.py` 필드 | 새 자리 |
|---|---|
| `session` `arm` `classifier` `tokenThreshold` `timeThresholdSeconds` `utterances` | `records.jsonl` 각 줄. 그대로 |
| `cycles` `gates` `batchTokens` `windowTokensOffered` `candidatesBefore` `emitted` `dropped` `dropReasons` `shortlists` `segments` `cycleRows` `cycleMsSamples` `emptyCycles` `detection` `batchLines` `channels` `ledgerViolations` `errors` | `records.jsonl` 각 줄. 그대로 |
| `deltas` `drops` `finalCandidates` | `records.jsonl` 각 줄. 그대로 |
| `heymoaAi.head` `heymoaAi.dirtyPaths` | manifest `code_rev`·`code_dirty`. 각 줄에는 `run` 이름만 |
| usage 줄의 `calls` `modelMsSamples` `errors` `inputTokens` `outputTokens` `cacheReadTokens` `cacheWriteTokens` `reasoningTokens` `modelMs` `byCall` | `records.jsonl` 마지막 줄(`record: usage`)에 그대로 두고, 합계는 manifest 토큰 필드에도 |
| usage 줄의 `effort` `embeddings` `shortlistItems` `windowTokens` | manifest `arms[<팔>].overrides` |
| usage 줄의 `embeddingQueryMsSamples` | usage 줄에 그대로 |
| (없던 것) | manifest `mode`·`cassette_hash`·`estimated_usd`·`actual_usd`(미확인이면 null) |

### 8. 실행기와 CLI

- 바꾸는 것: `benchmarks/runs/execute.py`(정의 읽기 → preflight → 회차 디렉터리 열기 → 예산 예약(유료) → 팔마다 adapter 실행 → 기록 → manifest 마감), `benchmarks/cli.py`·`__main__.py`(`run <정의>` `replay <회차>` `ledger`). 유료 실행은 정의의 `paid.enabled`와 인자 `--paid` 둘 다 있어야 시작
- 검증: `LLM_API_KEY= uv run python -m benchmarks run benchmarks/runs/examples/live-smoke.yaml --mode replay` 가 fake 분류기 카세트로 회차 디렉터리를 만들고, 두 번 돌린 `records.jsonl`이 `cmp`로 같음. 카세트를 지우고 다시 돌리면 실패 종료. `git stash` 없이 파일 하나 고친 뒤 실행하면 거부
- 되돌리기: revert 하나

### 9. 문서

- 바꾸는 것: `docs/design/experiments.md`(회차 정의·디렉터리·모드 셋·예산·대응표 링크), `docs/README.md` 색인 한 줄, `tests/evaluation/README.md`에 `tests/replay` 이동 한 줄
- 검증: `uv run ruff format --check .` 와 색인 링크가 실제 파일을 가리키는지 눈으로
- 되돌리기: revert 하나

## 마지막 관문

9단계 뒤 APP 브랜치에서 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`를 통째로 한 번. 그리고 spec 성공 기준 넷을 손으로 확인한다.

1. `LLM_API_KEY`를 비운 채 8단계 명령이 통과한다.
2. 실험 dependency group 없이 `uv sync`한 뒤 `uv run python -c "import heymoa.main"`이 성립한다 — 이번 이슈는 새 의존이 없어 group 자체를 만들지 않으므로 이 확인은 `benchmarks`가 제품 import 경로에 없다는 뜻이다.
3. `uv run lint-imports`가 `benchmarks → heymoa` 한 방향 계약 둘을 통과한다.
4. 7단계 대응표에 빠진 필드가 없다.

PR을 `pro-46/제품-AI-코드-기반-실험-체계-통합`으로 연다. 제목은 `[APP-559] 제품 AI 코드 위의 실험 실행 체계`. 피어 리뷰는 `code-review` skill의 프로토콜을 따른다.

## 안 하는 것

- 데이터셋 카드·로더·판정 수집 도구, ontology 회차 이관 — APP-560
- 회의 분석·프로젝트 분석·채팅·검색 adapter, 지표, 비교 보고서, 제품 경로 대응 검증 — APP-561
- record 회차를 실제로 돌려 게이트웨이 실비 필드를 확인하는 것 — 유료라 사용자가 명시할 때. 그 전까지 `actual_usd`는 null
- 실험 dependency group — 이번 이슈에 새 의존이 없다. 첫 의존(560의 데이터 로더나 561의 judge)이 생길 때 만든다
- `tests/evaluation/*/conftest.py`의 fixture를 adapter로 옮기는 것 — 561
- `scripts/live_cycles.py`·`measure_chat_latency.py` 정리 — 그대로 둔다
