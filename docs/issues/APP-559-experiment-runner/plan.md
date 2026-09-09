# 제품 AI 코드 위의 실험 실행 체계 — 구현 순서

- 이슈: [APP-559](https://linear.app/minswon/issue/APP-559)
- spec: docs `docs/app-559/experiment-runner:projects/PRO-46-제품-AI-코드-기반-실험-체계-통합/spec/APP-559/spec.md` @ `202f7a4`
- 프로젝트 브랜치: `pro-46/제품-AI-코드-기반-실험-체계-통합` ← `dev`
- APP 브랜치: `feat/app-559/experiment-runner` ← `pro-46/제품-AI-코드-기반-실험-체계-통합`
- 병합: APP → PRO는 squash(PR, 검사 넷 통과 뒤). PRO → dev는 rebase(560·561이 다 들어온 뒤 한 번)
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## 실험에 필요한 것은 셋이다

원천 데이터는 둘뿐이다. **전사**와 **사용자 프롬프트**다. 나머지 입력(스냅숏·명제·승인 항목·노트 맥락)은 전부 그 둘에서 파생되거나 앞 단계의 산출이다.

모델을 부르는 자리 아홉은 전부 같은 모양이다. port 하나가 DTO 하나를 받아 결과 하나를 낸다.

```
ContextClassifier.classify(snapshot: LiveSnapshot) -> ClassificationResult
TranscriptAnalyzer.analyze(transcript: Transcript) -> AnalysisResult
```

그래서 필요한 것은 셋이다. **데이터셋을 표준 형식으로 저장하고 불러오는 것**, **서버를 부르는 자리를 계약대로 흉내 내는 것**, **모델 응답을 고정하는 것**이다. 전사 세션을 cycle 로 재생하는 것은 실시간 lane 을 끝까지 굴릴 때만 필요하므로 `tests/replay/` 를 옮기지 않는다.

```mermaid
flowchart LR
    T["전사 데이터셋"] --> M["목 서버<br/>계약대로 응답"]
    U["프롬프트 데이터셋"] --> M
    M --> H["제품 어댑터<br/>`HttpLiveClient` · `HttpContextSource`"]
    H --> P["제품 use case<br/>렌더·파싱·검증 그대로"]
    C["카세트<br/>모델 고정 응답"] --> P
    P --> R["회차 기록<br/>records · manifest"]
```

목 서버를 httpx `MockTransport` 층에 두는 이유가 이것이다. port 를 대역으로 바꾸면 서버 어댑터와 wire 스키마 파싱이 실험에서 빠지는데, transport 를 바꾸면 그 둘까지 제품 코드가 돈다. 통합 테스트 열 곳이 이미 같은 방식을 쓴다.

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 목 서버는 `infrastructure/server/schemas/` 의 pydantic 본문으로 응답을 만들므로 계약을 지키는 쪽이고 새 경로를 만들지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 지금 실행기(`tests/replay/cli.py`)로 회차를 한 번 돌려 기록에 남는 필드를 확인했다. 조건은 팔·분류기·임계 둘·커밋 해시뿐이고 프롬프트·정책·데이터셋·비용·채점이 없다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 서버 어댑터는 `HttpLiveClient`·`HttpContextSource`·`HttpProposalChangeFeed`·`HttpAnalysisNotifier` 넷이고 전부 `httpx.AsyncClient` 를 주입받는다. 대역은 `tests/doubles/` 에 열둘 있고 `assembly.py` 의 `assembled()` 가 조립을 이미 한다. 마이그레이션은 없다 |
| 되돌리기 | 복구 비용은 얼마인가 | 파일을 더할 뿐이고 제품 코드와 기존 테스트를 건드리지 않는다. 못 되돌리는 것은 유료 실행 비용뿐이다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 회차 디렉터리 이름은 ontology 규칙을 따른다. 임베딩 카세트 키는 모델 slug 와 입력 텍스트 sha256 이다. 게이트웨이 실비 필드는 `usage.py` 의 이름 목록에 없어 record 회차 한 번으로 확인하고 그 전까지 비운다 |

## 기존 모듈을 그대로 쓰는 자리

새로 만들지 않는다. 이 표에 없는 것만 만든다.

| 필요한 것 | 쓰는 것 |
|---|---|
| 서버 응답 본문 | `infrastructure/server/schemas/` 의 `SuccessResponse`·`NoteContextBody`·live 본문들 |
| httpx 대역 | `httpx.MockTransport`. `tests/factories/policies.transport` 와 같은 방식 |
| port 대역과 조립 | `tests/doubles/ports.py` 아홉, `assembly.py` 의 `assembled()`, `_FixedRegistry` |
| 모델 클라이언트 조립 | `ModelRegistry`, `models.build`, `ClientOptions.cache_key` |
| 자리별 조립 | `container/lanes.py` 의 `build_analysis`·`build_chat`, `build_live_context_classifier` |
| 정책 로딩 | `load_policies`, `Policies.call_sites`, `PolicyFiles` |
| 프롬프트 | `StaticPrompts`. 회차에서 Langfuse fetch 는 끈다 |
| 토큰 집계 | `GatewayUsage`, `usage.normalize` |
| 모델 호출 관측 | `LiveClassifierObserver` port |
| 토크나이저 판 | `TiktokenCodec.version` |
| 케이스 로딩 관례 | `analysis/loading.py`, `chatbot/loading.py`, `_case_contract/loading.py` |
| judge 와 집계 | `judges.py`, `live_context/_judge_contract.py`, `_quality/` (APP-561 에서) |

## 데이터셋 표준

데이터는 코드가 아니므로 최상위 `datasets/` 에 둔다. 종류는 둘이고 이름은 `<출처>-<단위>-<크기>` 다. 회차 번호나 팔 이름을 데이터셋 이름에 넣지 않는다.

```
datasets/
├── README.md                     규격
├── transcripts/<이름>/
│   ├── card.md                   YAML frontmatter 가 메타다
│   ├── sessions.jsonl            비식별 전사. 커밋한다
│   └── raw/                      원문. gitignore
└── prompts/<이름>/
    ├── card.md
    └── prompts.jsonl             사용자 질문과 기대
```

카드가 정본이다. 회차 정의가 가리키는 이름과 카드의 단위·크기가 어긋나면 preflight 가 막는다.

전사 한 줄은 세션 하나다. 발화마다 `sequence`·`speaker`·`text`·`finalized_after_ms` 를 든다. 화자가 없으면 `speaker` 는 `null` 이다 — 실측에서 세션 절반이 그렇다. 프롬프트 한 줄은 대화 하나다. `profile`·`scope`·`turns` 를 들고 턴마다 `user` 와 `expect` 가 있다.

두 데이터셋이 어느 자리를 먹이는지는 이렇다.

| 자리 | 무엇에서 |
|---|---|
| 분석 세 섹션 | 전사 하나 → `Transcript` |
| 실시간 분류 | 전사 하나 → 목 서버 스냅숏 응답 → `LiveSnapshot` |
| 회의 관계·평가 | 전사 + 앞 단계 산출 |
| 프로젝트 분석 | 전사 + 목 서버 승인 항목 응답 |
| 채팅 | 프롬프트 + 목 서버 노트 맥락 응답(전사에서 만든다) |
| 검색 | 전사에서 만든 색인 + 프롬프트 |

## 건드리는 것

```
benchmarks/
├── __main__.py · cli.py       진입점과 하위 명령
├── datasets/ card · loading · restore       데이터셋 → 제품 DTO
├── server/   responses · transport          목 서버
├── assembly.py                              대역을 끼운 제품 조립
├── cassette/ store · chat_model · embeddings · registry
├── rounds/   definition · preflight · manifest · recording · execute
└── budget/   pricing · ledger
```

이름은 `writing-code.md` 의 관습표를 따른다. port 는 역할 명사(`Cassette`), 구현은 기술 접두사(`FileCassette`), 조립은 `build_`, I/O 읽기는 `load_`, 예외를 던지는 검사는 `require_`, 기록은 `record_`, 판정은 `is_`·`has_`, 변환은 `to_`·`from_` 이다.

어휘 충돌 셋을 이렇게 푼다. 회차는 `Round` 다 — 제품에서 `run` 은 시도(`MeetingRun`·`run_key`)라 겹친다. 다만 manifest 의 JSON 키는 ontology 자산과 대조해야 하므로 `run` 을 유지한다. 지표는 `Metric` 이다 — `TextMeasure`·`TiktokenMeasure` 가 이미 있다. `harness` 라는 이름은 안 쓴다 — 최상위 `harness/` 가 작업 규칙 문서다.

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `pyproject.toml` | 1단계에서 `benchmarks` 를 검사에 편입했다 | import-linter 계약에 `benchmarks → tests` 금지를 더한다 |
| `datasets/README.md` 와 예시 둘 | (신규) | 규격과 전사·프롬프트 예시 데이터셋 각 하나 |
| `benchmarks/datasets/card.py` | (신규) | `DatasetCard`. frontmatter 를 읽고 단위·크기를 든다 |
| `benchmarks/datasets/loading.py` | (신규) | `load_transcripts`·`load_prompts`. JSONL 을 `Session`·`Conversation` 으로 |
| `benchmarks/datasets/restore.py` | (신규) | `to_transcript`. 전사 → 제품 DTO. 서버를 안 거치는 자리용 |
| `benchmarks/server/responses.py` | (신규) | 전사·프롬프트에서 서버 응답 본문을 만든다. `infrastructure/server/schemas/` 의 pydantic 을 그대로 쓴다 |
| `benchmarks/server/transport.py` | (신규) | `build_transport`. 경로별로 위 응답을 내는 `MockTransport` |
| `benchmarks/assembly.py` | (신규) | `build_bench`. 목 transport·대역 port·카세트 레지스트리를 끼운 제품 조립 |
| `benchmarks/cassette/store.py` | (신규) | port `Cassette` 와 `FileCassette`. 모드 셋 |
| `benchmarks/cassette/chat_model.py` | (신규) | `CassetteChatModel`. `bind_tools`·`with_structured_output` 을 안쪽에 위임하고 결과를 다시 감싼다 |
| `benchmarks/cassette/embeddings.py` | (신규) | `CassetteEmbeddings` |
| `benchmarks/cassette/registry.py` | (신규) | `CassetteRegistry`. `_FixedRegistry` 와 같은 자리이고 응답을 디스크에서 읽는다 |
| `benchmarks/rounds/definition.py` | (신규) | `Round`·`Arm`·`Prereg`. yaml 한 장 |
| `benchmarks/rounds/preflight.py` | (신규) | `require_ready` |
| `benchmarks/rounds/manifest.py` | (신규) | `Manifest` 와 코드 revision 읽기 |
| `benchmarks/rounds/recording.py` | (신규) | `RoundDirectory` |
| `benchmarks/rounds/execute.py` | (신규) | `run_round` |
| `benchmarks/budget/pricing.py` · 스냅숏 yaml | (신규) | `Pricing` 과 USD 환산 |
| `benchmarks/budget/ledger.py` | (신규) | `BudgetLedger` |
| `tests/replay/` · `tests/doubles/` · `tests/evaluation/` | 재생·대역·평가 게이트 | **건드리지 않는다** |
| `tests/unit/benchmarks/` | (신규) | 새 모듈의 단위 테스트 |
| `docs/design/experiments.md` · `docs/README.md` | 없음 / 문서 색인 | 데이터셋 규격·회차 디렉터리·모드·예산을 한 장으로. 색인에 한 줄 |

`benchmarks` 가 `tests` 를 import 하면 테스트를 고칠 때 회차가 깨진다. 계약으로 막고, 대역이 필요한 자리는 `benchmarks` 가 같은 port 를 제 자리에서 구현한다.

## 순서

### 1. `benchmarks/` 패키지 뼈대와 검사 편입 — 완료

`0ef6a163`. ruff·mypy·import-linter 에 `benchmarks` 를 편입하고 의존 방향 계약 둘을 걸었다.

### 2. 데이터셋 규격과 로더

- 바꾸는 것: `datasets/README.md`, 전사 예시 하나와 프롬프트 예시 하나. `benchmarks/datasets/card.py`·`loading.py`·`restore.py`. `.gitignore` 에 `datasets/*/*/raw/`
- 검증: `uv run pytest tests/unit/benchmarks/datasets -m "not eval and not pair"` — 예시 둘이 로드되고 카드의 크기와 실물 줄 수가 맞는 것, 전사가 `Transcript` 로 복원되는 것, 필드가 빠진 줄이 거부되는 것
- 되돌리기: revert 하나

### 3. 목 서버

- 바꾸는 것: `benchmarks/server/responses.py`(전사 → 스냅숏 본문·노트 맥락 본문), `transport.py`(`build_transport`). 응답은 제품 스키마로 만들고 봉투는 `SuccessResponse` 다
- 검증: `uv run pytest tests/unit/benchmarks/server -m "not eval and not pair"` — 목 transport 를 단 `HttpLiveClient` 가 스냅숏을 읽어 `LiveSnapshot` 이 서는 것, 없는 경로가 404 로 끝나는 것, 봉투가 계약과 같은 것
- 되돌리기: revert 하나

### 4. 대역을 끼운 조립

- 바꾸는 것: `benchmarks/assembly.py`. 목 transport·대역 port·모델 레지스트리를 받아 제품 빌더로 자리를 조립한다. import-linter 에 `benchmarks → tests` 금지를 더한다
- 검증: `uv run pytest tests/unit/benchmarks/test_assembly.py -m "not eval and not pair"` — 조립이 제품과 같은 타입을 내는 것, `LLM_API_KEY` 없이 조립이 서는 것, DB·Valkey 를 안 여는 것
- 되돌리기: revert 하나

### 5. 카세트 record·replay 왕복

- 바꾸는 것: `cassette/store.py`(키는 `ClientOptions.cache_key` + 메시지 직렬화 + 요청을 바꾸는 bind 인자의 sha256), `chat_model.py`, `embeddings.py`, `registry.py`. replay 에서 없는 키는 `CassetteMissError` 다. 이 단계가 가장 위험하다 — 제품이 `with_structured_output`·`bind_tools`·`streaming=True` 를 쓰므로 감싼 모델이 셋을 통과시켜야 한다
- 검증: `uv run pytest tests/unit/benchmarks/cassette -m "not eval and not pair"` — 4단계 조립 위에서 전사 하나로 분석 섹션을 record 로 돌리고 같은 입력을 replay 로 돌려 결과가 같은지, replay 에서 안쪽 모델이 0번 불린 것, miss 가 예외인 것
- 되돌리기: revert 하나. 막히면 spec 의 카세트 경계를 다시 본다

### 6. 회차 정의와 사전등록 검사

- 바꾸는 것: `rounds/definition.py`, `rounds/preflight.py`. 사전등록 필수 필드는 ontology `compose.py` 의 `REQUIRED_PREREG` 와 같은 일곱이다. 미커밋 변경은 `git status --porcelain`, 팔 둘 이상, 축 하나, 데이터셋 카드 실물, replay 면 카세트 존재, 유료면 상한. 정의 예시 하나를 `benchmarks/rounds/examples/` 에
- 검증: `uv run pytest tests/unit/benchmarks/rounds -m "not eval and not pair"` — 필수 필드 누락·표본 하한 미달·팔 하나·더러운 트리·없는 데이터셋이 각각 거부되는 테스트
- 되돌리기: revert 하나

### 7. manifest 와 회차 디렉터리

- 바꾸는 것: `rounds/manifest.py`(ontology `Manifest` 필드에 workflow·mode·정책 hash·카세트 hash·단가 hash·실패·중단·토큰 다섯 종·USD 를 더한다), `rounds/recording.py`. 프롬프트 hash 는 `StaticPrompts` 가 읽는 yml 의 키별 sha256, 정책 hash 는 `PolicyFiles` 필드가 가리키는 파일들의 sha256 이다 — 파일 이름을 코드에 나열하지 않는다
- 검증: `uv run pytest tests/unit/benchmarks/rounds -m "not eval and not pair"` — manifest 왕복, `ok` 판정, 실패 케이스도 기록에 한 줄 남는 것
- 되돌리기: revert 하나

### 8. 단가와 예산 원장

- 바꾸는 것: `budget/pricing.py`, `pricing-snapshot-2026-08-26.yaml`(`as_of`·`source_url` 포함), `budget/ledger.py`. 단가 파일 sha256 이 manifest 의 `pricing_hash` 다
- 검증: `uv run pytest tests/unit/benchmarks/budget -m "not eval and not pair"` — 환산이 손계산과 같음, 상한 초과 예약 거부, 같은 회차 재예약은 같은 값이면 통과
- 되돌리기: revert 하나

### 9. 실행기와 CLI

- 바꾸는 것: `rounds/execute.py`(정의 읽기 → preflight → 디렉터리 열기 → 예산 예약 → 팔마다 데이터셋을 먹여 실행 → 기록 → manifest 마감), `cli.py`·`__main__.py`(`run`·`replay`·`ledger`). 유료 실행은 정의의 플래그와 실행 인자 둘 다 있어야 시작한다
- 검증: `LLM_API_KEY= uv run python -m benchmarks run benchmarks/rounds/examples/<정의>.yaml --mode replay` 가 회차 디렉터리를 만들고, 두 번 돌린 `records.jsonl` 이 `cmp` 로 같음. 카세트를 지우고 다시 돌리면 실패 종료. 파일 하나를 고친 뒤 실행하면 거부
- 되돌리기: revert 하나

### 10. 문서

- 바꾸는 것: `docs/design/experiments.md`, `docs/README.md` 색인 한 줄
- 검증: `uv run ruff format --check .` 와 색인 링크 확인
- 되돌리기: revert 하나

## 마지막 관문

10단계 뒤 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 통째로 한 번. 그리고 spec 성공 기준 넷을 손으로 확인한다.

1. `LLM_API_KEY` 를 비운 채 9단계 명령이 통과한다.
2. `benchmarks` 가 제품 import 경로에 없다.
3. `lint-imports` 가 `benchmarks` 계약 셋을 통과한다.
4. 기존 테스트가 하나도 안 깨진다 — 이 이슈는 `tests/` 를 건드리지 않는다.

PR 을 `pro-46/제품-AI-코드-기반-실험-체계-통합` 으로 연다. 제목은 `[APP-559] 제품 AI 코드 위의 실험 실행 체계`.

## 안 하는 것

- 실물 데이터셋 수집과 ontology 회차 이관 — APP-560. 이 이슈는 규격과 로더까지만 하고 데이터는 예시 둘이다
- qrels 와 사람 판정 수집 — APP-560
- 루브릭 등급 체계·judge 검증·비교 보고서 — APP-561
- workflow 별 케이스와 루브릭 — APP-571~575
- `tests/replay/` 이동 — 세션을 끝까지 굴리는 자리다. 레인 계층 실험이 필요해지면 별도 이슈로 본다
- `tests/doubles/`·`tests/evaluation/` 이동 — 테스트가 계속 쓴다
- record 회차로 게이트웨이 실비 필드 확인 — 유료라 사용자가 명시할 때
- 실험 dependency group — 새 의존이 없다
