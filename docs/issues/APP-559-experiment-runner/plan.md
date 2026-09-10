# 제품 AI 코드 위의 실험 실행 체계 — 구현 순서

- 이슈: [APP-559](https://linear.app/minswon/issue/APP-559)
- spec: docs `docs/app-559/experiment-runner:projects/PRO-46-제품-AI-코드-기반-실험-체계-통합/spec/APP-559/spec.md` @ `202f7a4`
- 프로젝트 브랜치: `pro-46/제품-AI-코드-기반-실험-체계-통합` ← `dev`
- APP 브랜치: `feat/app-559/experiment-runner` ← `pro-46/제품-AI-코드-기반-실험-체계-통합`
- 병합: APP → PRO는 squash(PR, 검사 넷 통과 뒤). PRO → dev는 rebase(560·561이 다 들어온 뒤 한 번)
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## 실험에 필요한 것은 넷이다

원천 데이터는 **전사**와 **사용자 프롬프트** 둘이고, 나머지 입력(스냅숏·명제·승인 항목·노트 맥락)은 그 둘에서 파생되거나 앞 단계의 산출이다. 모델을 부르는 자리 아홉은 전부 `port(DTO) -> 결과` 한 모양이라, 입력을 복원할 수 있으면 cycle 재생 없이 호출 하나를 독립으로 잰다. `tests/replay/` 를 옮기지 않는 이유가 이것이다.

```mermaid
flowchart LR
    D["데이터셋<br/>전사 · 프롬프트 · 관계"] --> M["목 서버<br/>계약대로 응답"]
    M --> H["제품 어댑터<br/>`HttpLiveClient` · `HttpContextSource`"]
    H --> P["제품 use case<br/>렌더 · 파싱 · 검증 그대로"]
    C["카세트<br/>모델 고정 응답"] --> P
    V["벡터 저장소<br/>텍스트 해시 → 임베딩"] --> I["인덱스<br/>실물 pgvector"]
    I --> P
    P --> R["실험 기록<br/>records · manifest"]
```

넷을 이렇게 가른다.

| 필요한 것 | 어디에 | 왜 그 자리인가 |
|---|---|---|
| 데이터셋 | 최상위 `datasets/` | 코드가 아니다. 본문은 크고 라이선스가 걸려 커밋하지 않는다 |
| 목 서버 | httpx `MockTransport` | port 를 대역으로 바꾸면 서버 어댑터와 wire 파싱이 실험에서 빠진다. transport 를 바꾸면 그 둘까지 제품 코드가 돈다 |
| 카세트 | httpx transport. `ChatOpenAI` 의 `http_async_client` 자리 | 렌더·파싱·출력 검증뿐 아니라 LangChain 과 SDK 의 스트리밍·구조화 출력 경로까지 제품 코드가 돈다 |
| 벡터와 인덱스 | 벡터는 Parquet, 인덱스는 testcontainers 의 실물 Postgres | 순위 합치기(`FusedSearch`)는 파이썬이지만 표면형 대조가 `pg_trgm` 이라 파이썬으로 재현하면 순위가 달라진다. `docs/llmops/eval.md` 가 같은 판단을 이미 내렸다 |

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 목 서버는 `infrastructure/server/schemas/` 의 pydantic 본문으로 응답을 만들어 계약을 지키는 쪽이고 새 경로를 만들지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 지금 실행기(`tests/replay/cli.py`)로 한 번 돌려 기록에 남는 필드를 확인했다. 조건은 분류기·임계 둘·커밋 해시뿐이고 프롬프트·정책·데이터셋·비용·채점이 없다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 서버 어댑터 넷이 전부 `httpx.AsyncClient` 를 주입받는다. 대역은 `tests/doubles/` 에 열둘 있고 `assembly.py` 가 조립을 이미 한다. 순위 합치기는 `FusedSearch`(파이썬), 각 축은 Postgres 다. 마이그레이션은 없다 |
| 되돌리기 | 복구 비용은 얼마인가 | 파일을 더할 뿐이고 제품 코드와 기존 테스트를 건드리지 않는다. 못 되돌리는 것은 유료 실행 비용뿐이고 임베딩은 한 번 만들면 실험마다 재사용한다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 결과 디렉터리는 번호를 실행이 붙인다. 임베딩 카세트 키는 모델 slug 와 텍스트 sha256 이다. 게이트웨이 실비 필드는 `usage.py` 의 이름 목록에 없어 녹음 실행 한 번으로 확인하고 그 전까지 비운다 |

## 기존 모듈을 그대로 쓰는 자리

새로 만들지 않는다. 이 표에 없는 것만 만든다.

| 필요한 것 | 쓰는 것 |
|---|---|
| 서버 응답 본문 | `infrastructure/server/schemas/` 의 `SuccessResponse`·`NoteContextBody`·live 본문들 |
| httpx 대역 | `httpx.MockTransport`. 통합 테스트 열 곳이 쓰는 방식 |
| port 대역과 조립 | `tests/doubles/ports.py` 아홉, `assembly.py` 의 `assembled()`, `_FixedRegistry` |
| 모델 클라이언트 조립 | `ModelRegistry`, `models.build`, `ClientOptions.cache_key` |
| 자리별 조립 | `container/lanes.py` 의 `build_analysis`·`build_chat`, `build_live_context_classifier` |
| 검색 순위 합치기 | `FusedSearch`. 손대지 않는다 |
| 인덱스 어댑터 | `PgTranscriptIndex`, `PgProposalIndex`, `PgVectorSearch`. 컨테이너 위에서 그대로 |
| 컨테이너 | `testcontainers`. dev 그룹에 이미 있다 |
| 정책 로딩 | `load_policies`, `Policies.call_sites`, `PolicyFiles` |
| 프롬프트 | `StaticPrompts`. 실험에서 Langfuse fetch 는 끈다 |
| 토큰 집계 | `GatewayUsage`, `usage.normalize` |
| 모델 호출 관측 | `LiveClassifierObserver` port |
| 토크나이저 버전 | `TiktokenCodec.version` |
| judge 와 집계 | `judges.py`, `live_context/_judge_contract.py`, `_quality/` (APP-561 에서) |

## 데이터셋 표준

노드 다섯과 엣지 넷의 그래프다. 회의 간 연결과 프로젝트 간 연결이 엣지로 들어와야 관계 실험의 입력과 정답이 같은 곳에서 나온다.

| 노드 | 무엇 | | 엣지 | 잇는 것 | 어휘 |
|---|---|---|---|---|---|
| `session` | 전사 세션 | | `citation` | proposal → utterance | `CitationRole` 다섯 |
| `utterance` | 발화 | | `meeting_link` | proposal → proposal | `MeetingRelationKind` 일곱 |
| `proposal` | 명제 | | `project_link` | approved → approved | `ProjectRelationKind` 일곱 |
| `approved` | 승인 항목 | | `membership` | session → project | 순서 |
| `project` | 프로젝트 | | | | |

```
datasets/
├── README.md                     규격과 수집 방법
├── cards/<이름>.yaml             출처·라이선스·단위·크기·해시·공개 수준
├── index/<이름>/*.jsonl          세션 메타와 관계 정답. 사람이 리뷰에서 읽는다
├── samples/<이름>/*.json         공개 가능한 소수. 단위 테스트가 쓴다
└── store/<이름>/                 gitignore
    ├── sessions.parquet
    ├── utterances/…              파티션
    ├── proposals.parquet · meeting_links.parquet · project_links.parquet
    └── vectors/<모델>@<차원>/
        ├── meta.yaml             모델·차원·게이트웨이·생성 시각·텍스트 수·토큰·비용·토크나이저 버전
        └── chunks.parquet        text_sha, vector
```

커밋하는 것은 카드·색인·샘플이고 본문은 store 에 둔다. 색인이 있으면 데이터가 없는 사람도 무엇이 있는지 알고, 실험이 어느 표본을 썼는지 `content_sha` 로 대조된다. 카드의 공개 수준이 `structure_only` 면 명제 내용과 관계 사유는 색인에서 빠지고 식별자와 종류만 남는다 — AIHub·YouTube 가 그쪽이고 합성 데이터셋은 전부 커밋한다.

저장은 Parquet 이다. 8,872 세션이 SQLite 로 약 220MB 인데 zstd Parquet 으로 50~70MB 이고, 컬럼형이라 발화 텍스트만 읽는 것이 빠르며, 외부 데이터셋이 이미 Parquet 인 경우가 많아 변환이 한 단계 줄어든다. `pyarrow` 를 `benchmarks` 의존 그룹에만 넣어 제품 이미지에서 뺀다.

벡터는 모델과 차원이 디렉터리 이름에 들어간다. 다른 모델로 만든 벡터를 집어 쓰는 일이 구조로 막힌다. `meta.yaml` 이 어느 환경에서 언제 만들었고 얼마가 들었는지 답한다. 없는 텍스트를 만나면 record 모드에서 계산해 넣고 replay 모드에서는 실패한다.

## 건드리는 것

```
benchmarks/
├── __main__.py · cli.py       진입점과 하위 명령
├── datasets/ card · loading · restore
├── server/   responses · transport
├── vectors/  store · embeddings          채점을 붙일 때 더한다
├── index.py                              선별 색인 자리. 지금은 스냅숏이 대신한다
├── assembly.py
├── cassette/ store · transport · registry
├── experiment/ definition · preflight · manifest · recording · execute · examples/
```

이름은 `writing-code.md` 의 관습표를 따른다. port 는 역할 명사(`Cassette`), 구현은 기술 접두사(`FileCassette`·`PgBenchIndex`), 조립은 `build_`, I/O 읽기는 `load_`, 예외를 던지는 검사는 `require_`, 기록은 `record_`, 판정은 `is_`·`has_`, 변환은 `to_`·`from_` 이다.

어휘 충돌을 이렇게 푼다. 실험 하나는 `Experiment` 이고 폴더는 `experiment/` 다 — 제품에서 `run` 은 시도(`MeetingRun`·`run_key`)라 겹친다. 다만 manifest 의 JSON 키는 ontology 자산과 대조해야 하므로 `run` 을 유지한다. 지표는 `Metric` 이다 — `TextMeasure`·`TiktokenMeasure` 가 이미 있다. `harness` 라는 이름은 안 쓴다 — 최상위 `harness/` 가 작업 규칙 문서다.

`benchmarks` 가 `tests` 를 import 하면 테스트를 고칠 때 실험이 깨진다. 계약으로 막고, 대역이 필요한 자리는 `benchmarks` 가 같은 port 를 제 자리에서 구현한다. `tests/replay/`·`tests/doubles/`·`tests/evaluation/` 은 건드리지 않는다.

## 순서

### 1. `benchmarks/` 패키지 뼈대와 검사 편입 — 완료

`0ef6a163`. ruff·mypy·import-linter 에 `benchmarks` 를 편입하고 의존 방향 계약 둘을 걸었다.

### 2. 데이터셋 규격과 로더

- 바꾸는 것: `pyproject.toml` 에 `benchmarks` 의존 그룹(`pyarrow`)과 `default-groups`, import-linter 에 `benchmarks → tests` 금지. `datasets/README.md`, 합성 전사 카드 하나와 색인·샘플 둘. `benchmarks/datasets/card.py`(`DatasetCard`)·`loading.py`(`load_sessions`·`load_prompts`)·`restore.py`(`to_transcript`). `.gitignore` 에 `datasets/store/`
- 검증: `uv run pytest tests/unit/benchmarks/datasets -m "not eval and not pair" && uv run lint-imports --cache-dir .cache/import-linter && uv run mypy` — 샘플이 로드되고 카드의 크기와 실물 수가 맞는 것, 전사가 `Transcript` 로 복원되는 것, 필드가 빠진 줄이 거부되는 것, store 가 없으면 샘플로 폴백하고 무엇을 읽었는지 남는 것
- 되돌리기: revert 하나

### 3. 목 서버

- 바꾸는 것: `benchmarks/server/responses.py`(전사 → 스냅숏 본문·노트 맥락 본문), `transport.py`(`build_transport`). 응답은 제품 스키마로 만들고 봉투는 `SuccessResponse` 다
- 검증: `uv run pytest tests/unit/benchmarks/server -m "not eval and not pair"` — 목 transport 를 단 `HttpLiveClient` 가 스냅숏을 읽어 `LiveSnapshot` 이 서는 것, 없는 경로가 404 로 끝나는 것
- 되돌리기: revert 하나

### 4. 대역을 끼운 조립

- 바꾸는 것: `benchmarks/assembly.py`. 목 transport·대역 port·모델 레지스트리를 받아 제품 빌더로 자리를 조립한다
- 검증: `uv run pytest tests/unit/benchmarks/test_assembly.py -m "not eval and not pair"` — 조립이 제품과 같은 타입을 내는 것, `GATEWAY_API_KEY` 없이 서는 것, DB·Valkey 를 안 여는 것
- 되돌리기: revert 하나

### 5. 카세트 record·replay 왕복

**모델을 감싸지 않고 httpx 층에 둔다.** `ChatOpenAI` 가 `http_async_client` 를 받으므로 그
자리를 바꾸면 `with_structured_output`·`bind_tools`·`streaming`·Responses API 가 전부 제품
코드로 돈다. 모델 클래스를 감싸면 `_agenerate` 와 `_astream` 중 어느 쪽이 불리는지, 구조화
출력이 binding 을 어떻게 뚫는지를 우리가 흉내 내야 하고, 그 흉내가 어긋나는 날 실험은
통과하는데 배포는 다르게 돈다. 목 서버를 transport 에 둔 것과 같은 이유다.

- 바꾸는 것: `cassette/store.py`(port `Cassette`·`FileCassette`·모드 셋. 키는 요청의
  method·경로·본문 sha256 이라 프롬프트·스키마·도구가 전부 들어간다), `cassette/transport.py`
  (record 는 안쪽으로 보내고 저장, replay 는 저장된 것을 내고 없으면 `CassetteMissError`),
  `cassette/registry.py`(`CassetteRegistry`. `ModelRegistry` 를 상속해 `build` 에 카세트
  클라이언트를 넘긴다). 임베딩도 같은 클라이언트를 쓰므로 파일이 따로 필요 없다
- 검증: `uv run pytest tests/unit/benchmarks/cassette -m "not eval and not pair"` — 4단계 조립
  위에서 전사 하나로 분석 섹션을 record 로 돌리고 같은 입력을 replay 로 돌려 결과가 같은지,
  replay 에서 안쪽 transport 가 0번 불린 것, miss 가 예외인 것
- 되돌리기: revert 하나

### 6. 벡터 저장과 인덱스 적재 — APP-561 로 옮김

**지금 쓰는 곳이 없다.** 조립이 임베딩을 안 넘기고 선별 색인이 의미 축을 안 재므로 이 이슈의
어느 경로도 임베딩을 부르지 않는다. 벡터 저장과 실물 인덱스는 검색과 선별이 판정 대상일 때
값을 하고, 그것은 [APP-561](https://linear.app/minswon/issue/APP-561) 이다. 먼저 만들면 쓰는
곳 없이 testcontainers 의존과 코드가 쌓인다.

남기는 것은 실험 정의의 검사 하나다. 검색이 걸린 실험인데 벡터가 없으면 띄우기 전에 막는다
(7단계). 그 자리가 있으면 나중에 벡터 저장을 더할 때 실행기를 안 고쳐도 된다.

### 7. 실험 정의와 띄우기 전 검사

- 바꾸는 것: `experiment/definition.py`, `experiment/preflight.py`. 정의는 유형(탐색·기준선·비교)을 적고 유형마다 요구가 다르다 — 비교만 조건 둘 이상과 판정 기준을 요구한다. 검사는 여섯이다. 미커밋 변경, 데이터셋 카드 실물, 재생이면 카세트 존재, 검색이 걸리면 막기, 실행기에 없는 자리 막기, 게이트웨이로 나가는 모드 막기
- 검증: `uv run pytest tests/unit/benchmarks/rounds -m "not eval and not pair"` — 각 조건이 거부되는 테스트
- 되돌리기: revert 하나

### 8. manifest 와 결과 디렉터리

- 바꾸는 것: `experiment/manifest.py`(ontology `Manifest` 필드에 workflow·mode·정책 hash·카세트 hash·데이터셋 출처·실패·중단을 더한다), `experiment/recording.py`. 정책 hash 는 **주입한 정책 값**의 sha256 이다 — 배포 파일을 읽으면 값을 바꿔 넣고 돌린 실험이 배포와 같은 지문을 갖는다
- 검증: `uv run pytest tests/unit/benchmarks/rounds -m "not eval and not pair"` — manifest 왕복, `ok` 판정, 실패 케이스도 기록에 남는 것
- 되돌리기: revert 하나

### 9. 단가와 예산 — APP-561 로 옮김

**한 번 만들었다가 걷어냈다.** 교차 리뷰 두 회차가 같은 자리에서만 결함을 냈다 — 재실행이
상한을 새로 받고, 단가를 모르는 모델이 응답을 받은 뒤에야 걸리고, 상한을 넘긴 지출이
기록에서 사라졌다. 고칠 때마다 새 구멍이 나오는 것은 이 이슈가 감당할 범위가 아니라는
신호다. 경위는 `9959aa56`·`cc263514` 에 있고 되살릴 때 그것을 읽는다.

**비용은 네 항이다.** 캐시 읽은 만큼을 입력에서 빼고, 읽기는 캐시 단가로, 쓰기는 입력의
배수로, 거기에 출력을 더한다. 캐시가 제품 비용의 지배 변수라 한 항으로 뭉개면 조건을 비교할
수 없다 — 실측에서 캐시 읽기가 81.9% 였다가 3% 까지 떨어진 적이 있고, 프롬프트를 흔드는
실험은 슬롯을 앞으로 옮기는 것만으로 그 뒤를 통째로 놓친다.

**배치 API 를 쓰지 않는다.** 실시간 lane 은 앞 cycle 의 원장이 다음 입력이고 검색도 앞
단계 결과를 받는다. 순차 의존이 있는 것을 묶을 수 없고, 배치는 게이트웨이를 안 지나며
캐시 할인도 없어 제품 비용 구조와도 다르다.

이것이 없는 동안 **게이트웨이로 나가는 모드를 띄우기 전에 막는다.** 모드 하나로 실제 요청이
나가는데 쓴 값을 세는 자리가 없으면, 얼마가 나갔는지도 안 남은 채 과금된다. 그래서 지금은
카세트를 살 수 없고 재생만 돈다. 제품 경로가 카세트를 지나는지는 목 게이트웨이를 쓰는
`test_analysis_roundtrip.py` 가 확인한다 — 거기서는 나가는 곳이 가짜라 돈이 안 든다.

재생 실행의 캐시 지표는 녹음 때의 값이다. 재생은 호출을 안 하므로 실측이 아니고,
manifest 의 모드가 그것을 가른다.

### 10. 실행기와 CLI

- 바꾸는 것: `experiment/execute.py`, `cli.py`·`__main__.py`(`run` 하나). 게이트웨이로 나가는 모드는 9단계가 빠지면서 통째로 막았다
- 검증: `GATEWAY_API_KEY= uv run python -m benchmarks run <정의>` 가 결과 디렉터리를 만들고, 두 번 돌린 `records.jsonl` 이 `cmp` 로 같음. 카세트를 지우면 실패 종료. 파일 하나를 고친 뒤 실행하면 거부
- 되돌리기: revert 하나

### 11. 문서

- 바꾸는 것: `docs/design/experiments.md`, `docs/README.md` 색인 한 줄
- 검증: `uv run ruff format --check .` 와 색인 링크 확인

## 마지막 관문

11단계 뒤 검증 전문을 통째로 한 번. 그리고 넷을 손으로 확인한다.

1. `GATEWAY_API_KEY` 를 비운 채 10단계 명령을 돌리면 **띄우기 전 검사가 "재생할 카세트가
   없습니다" 로 막는다**(exit 2). 9단계를 걷어내면서 게이트웨이로 나가는 모드를 막았고,
   그래서 카세트를 살 수가 없다. 제품 경로가 카세트를 지나는지는 목 게이트웨이를 쓰는
   `tests/unit/benchmarks/cassette/test_analysis_roundtrip.py` 가 대신 본다.
2. `uv sync --frozen --no-dev --no-group benchmarks` 뒤 `python -c "import heymoa.main"` 이 선다.
3. `lint-imports` 가 `benchmarks` 계약 셋을 통과한다.
4. 기존 테스트가 하나도 안 깨진다. `tests/unit/presentation/test_contract.py` 둘은 이
   브랜치 전부터 `dev` 에서 실패하던 것이다.

PR 을 `pro-46/제품-AI-코드-기반-실험-체계-통합` 으로 연다 — [#157](https://github.com/team-minswon/heymoa-ai/pull/157).

## 안 하는 것

- 단가·예산 원장과 게이트웨이로 나가는 실행 — APP-561. 9단계를 보라
- AIHub·YouTube 수집 스크립트와 실제 적재 — APP-560. 이 이슈는 규격·로더·합성 예시까지다
- qrels 와 사람 판정 수집 — APP-560
- 루브릭 등급 체계·judge 검증·비교 보고서 — APP-561
- 자리별 케이스와 루브릭 — APP-561
- `tests/replay/` 이동 — 세션을 끝까지 굴리는 자리다. 레인 계층 실험이 필요해지면 별도 이슈로 본다
- `tests/doubles/`·`tests/evaluation/` 이동 — 테스트가 계속 쓴다
- 녹음 실행으로 게이트웨이 실비 필드 확인 — 유료라 사용자가 명시할 때
