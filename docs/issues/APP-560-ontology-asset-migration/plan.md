# 실험 자산 이관 구현 순서

- 이슈: [APP-560](https://linear.app/minswon/issue/APP-560)
- spec: docs `origin/docs/app-560/ontology-asset-migration:projects/PRO-46-제품-AI-코드-기반-실험-체계-통합/spec/APP-560/spec.md` @ `8576574`
- 프로젝트 브랜치: `pro-46/제품-AI-코드-기반-실험-체계-통합` ← `dev`
- APP 브랜치: `feat/app-560/ontology-asset-migration` ← `pro-46/제품-AI-코드-기반-실험-체계-통합`
- 병합: APP → PRO 는 squash(PR 없이 `merge-worktree.sh`), PRO → `dev` 는 rebase. PRO 는 APP-561 까지 끝난 뒤에 내린다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | **어긋나지 않는다.** 서비스 간 계약을 안 건드린다. 제약이 되는 것은 import-linter 계약 셋인데, `pyproject.toml` 의 `root_packages = ["heymoa", "benchmarks"]` 라 **`scripts/` 는 계약 밖이다.** 변환 스크립트가 무엇을 import 하든 `lint-imports` 가 안 본다. mypy 는 `files = ["src", "tests", "scripts", "benchmarks"]` 라 본다. 그래서 스크립트는 `benchmarks` 의 공개면만 부르고 `heymoa` 를 직접 안 부른다 — 검사가 아니라 규율로 지킨다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 전부 이 세션에서 쟀다. ontology 17개 카드 frontmatter, `git ls-files` 로 추적 파일 수, 회의록 시리즈당 40개 표본의 대화 문서·참석자 명단·발화 수, AMI 층별 XML 수와 회의 171건, `LICENCE.txt` 의 CC BY 4.0. **회의록 첫 측정은 틀렸다** — 정규식이 대문자 약칭만 봐서 `w3ctag` 의 `dan:` 를 놓쳤고, 다시 재서 spec 을 고쳤다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `benchmarks.datasets` 를 부르는 곳은 제품 코드에 0, `benchmarks/` 안 6곳(`assembly`·`experiment/execute`·`experiment/preflight`·`server/responses`·`server/transport`·`datasets` 내부), 테스트 7파일이다. **`load_sessions` 는 이미 정규화된 `store/<이름>/{sessions,utterances}.parquet` 을 읽는다** — 그래서 형식별 파싱을 로더에 넣지 않고 변환에 둔다. 이 배치를 spec 에 반영해 `9c70960` 으로 고쳤다. DB 마이그레이션 없음 |
| 되돌리기 | 복구 비용은 얼마인가 | 파일을 더할 뿐이라 단계마다 revert 하나다. 못 되돌리는 지점은 **재배포가 막힌 본문을 커밋해 push 한 경우** 하나이고, `.gitignore` 51행 `datasets/store/` 가 유일한 방벽이다. 그래서 순서 1이 그 방벽을 먼저 검증한다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 세 개는 났다 — AMI 를 범위에 넣는다, 대화 없는 시리즈 셋도 카드를 넣는다, 화자 미해결·없음은 결함이 아니라 다뤄야 할 경우다. **우리 회의 본문을 받는 길은 일부러 안 닫았다** — ontology `curated/` 에는 텍스트가 없고 원본은 운영 RDS 라, 복사 범위를 이관 도중에 정하지 않는다(사용자 결정 C). 그 데이터셋들은 카드와 색인까지다. 회의록 라이선스도 안 났지만 확인 전까지 `redistributable: false` 라 막지 않는다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `scripts/migrate_datasets.py` | (신규) | 원본을 표준 형식으로 옮기는 진입점. 원본 경로를 인자로 받고 카드·색인·샘플·store 를 낸다 |
| `scripts/migration/ontology.py` | (신규) | frontmatter → `DatasetCard`, `curated/` → 색인, 텍스트가 추적된 외부 `raw/` → `store/` parquet |
| `scripts/migration/notes.py` | (신규) | 회의록 markdown. 화자 접두를 읽는 층과, 명단 모양 셋(표·괄호 약칭 목록·한 줄)을 차례로 보는 명단 찾기 하나 |
| `scripts/migration/notes_series.py` | (신규) | 회의록 시리즈 아홉의 고르기 규칙과 카드·색인·store |
| `scripts/migration/catalog.py` | (신규) | 카드·색인을 파일로 쓰기. `ontology.py` 에서 옮김 |
| `scripts/migration/ami.py` | (신규) | NXT stand-off. 범위 참조를 푸는 자리 하나, `words`·`segments` 발화, `abstractive` 요약, 카드·색인·store |
| `benchmarks/datasets/validate.py` | (신규) | 카드와 실물의 일치. `size`·`visibility`·`json` 샘플의 존재 |
| `benchmarks/experiment/overrides.py` | (신규) | 조건의 덮어쓰기를 배포 정책에 적용한 `Policies`. 없는 경로와 틀린 값은 `OverrideError` |
| `benchmarks/experiment/preflight.py` | 덮어쓰기가 있는 비교를 막는다 | 조건마다 덮어쓰기를 적용해 보고 실패하면 막는다 |
| `benchmarks/experiment/execute.py` | 정책 하나를 모든 조건에 넘긴다 | 조건마다 적용한 정책을 넘기고 `conditions[이름].policy_hash` 를 남긴다 |
| `docs/design/experiments.md` | 덮어쓰기가 아직 안 붙었다고 적음 | 조건마다 적용된다고 고친다 |
| `benchmarks/datasets/loading.py` | `store` parquet 과 `samples` json 을 읽는다 | **안 고친다.** 변환이 정규화해서 낸다 |
| `benchmarks/datasets/card.py` | `DatasetCard` (`extra="forbid"`) | **안 고친다.** 안 받는 필드는 `description` 으로 간다 |
| `datasets/cards/*.yaml` | 합성 하나 | 스물일곱 |
| `datasets/index/*/*.jsonl` | 합성 하나 | 스물일곱. 회의록·AMI 는 화자 상태별 건수를 든다 |
| `datasets/samples/*/*.json` | 합성 둘 | 재배포되는 데이터셋만. 막힌 것은 만들지 않는다 — 샘플은 커밋된다 |
| `datasets/README.md` | 규격. 전사와 프롬프트 둘이 원천이라 적음 | 들어온 원천 넷과 변환 명령, `store/` 예외 없음, 색인 이름 규칙, 화자 상태, 시각의 한계 |
| `docs/archive/ontology/` | (신규) | 본문 없는 실험 보고서·설정·확정 수치·규정·옛 경로 대응표와 철회표가 가리키는 legacy 보고서. 형식 그대로. 뺀 것은 README 가 든다 |
| `docs/README.md` | 문서 색인 | 아카이브 한 줄 |
| `tests/unit/benchmarks/datasets/test_validate.py` | (신규) | 검증기가 어긋난 카드를 잡는지 |
| `tests/unit/scripts/test_migration.py` | (신규) | 파서 셋의 경계 — 명단 없음, 범위 참조 미해결, 화자 표기 없음 |

`scripts/migration/` 이 폴더인 이유는 파서가 셋이고 원본마다 바뀌는 이유가 다르기 때문이다. 파일 하나에 넣으면 회의록 어댑터를 더할 때 AMI 파서를 건드리게 된다.

## 순서

### 1. 본문을 막는 방벽 검증

- 바꾸는 것: `tests/unit/benchmarks/datasets/test_store_is_ignored.py` (신규). `datasets/store/` 아래 파일이 `git check-ignore` 를 통과하는지 본다
- 검증: `uv run pytest tests/unit/benchmarks/datasets/test_store_is_ignored.py`
- 되돌리기: revert 하나
- 왜 먼저인가: 이 이슈에서 못 되돌리는 지점이 하나뿐이고 그 방벽이 `.gitignore` 한 줄이다. 뒤에 두면 본문을 만든 뒤에 방벽을 확인하게 된다

### 2. 카드 검증기

- 바꾸는 것: `benchmarks/datasets/validate.py`, `tests/unit/benchmarks/datasets/test_validate.py`. 카드의 `size` 와 색인 줄 수, `visibility` 와 색인에 든 내용의 범위, `json` 카드의 샘플 존재
- **`parquet` 카드의 본문 존재는 안 본다.** 처음엔 봤다가 뺐다. 재배포가 막힌 데이터셋은 새로 clone 한 트리에 본문이 없는 것이 정상이라 CI 가 영원히 걸리고, 통과시키려고 샘플을 만들면 실사용자 발화가 커밋된다. 본문이 없으면 `load_sessions` 가 읽을 때 막는다
- **빈 `fetch` 는 안 본다.** `DatasetCard.fetch` 가 `Field(min_length=1)` 이라 `load_card` 가 먼저 막는다. 같은 규칙이 두 벌이면 하나가 틀린 것이고, 안쪽이 보는 것을 어댑터가 다시 보지 않는다
- 색인 파일 이름은 단위가 정한다 — `unit: session` 이면 `session.jsonl`. 복수형을 만들지 않는다(`query` 가 `querys` 가 된다). 카드 필드로 두지 않는다. 파생되는 값을 필드로 들면 둘이 어긋났을 때 어느 쪽이 맞는지 다시 정해야 한다
- 검증: `uv run pytest tests/unit/benchmarks/datasets/test_validate.py`
- 되돌리기: revert 하나
- 왜 여기인가: 뒤 단계가 카드를 스물여섯 개 만든다. 판정할 것이 먼저 있어야 만들면서 확인한다

### 3. ontology 카드와 색인

- 바꾸는 것: `scripts/migrate_datasets.py`, `scripts/migration/ontology.py`, `datasets/cards/*.yaml` 17개, `datasets/index/` 17개. **샘플은 만들지 않는다** — 열다섯은 재배포가 막혔고, 되는 둘(`qmsum`·`temporal-contract`)은 세션이 아니라 샘플을 읽는 자리가 없다
- 카드 값

  | 필드 | 값 |
  |---|---|
  | `format` | 전부 `parquet`. `store/` 가 parquet 하나라서다 |
  | `access` | `aihub-sessions-8872` 만 `public`(AI Hub 에서 받음), 나머지는 `internal` |
  | `fetch` | 넷으로 갈린다. `built_from` 이 `public.*` 인 아홉은 "원본이 운영 RDS 이고 이 레포에서 받는 길은 아직 없다", 외부 공개 데이터 중 ontology `raw/` 에 텍스트가 추적된 넷은 ontology `4e2f86a` 에서 받는 명령, AI Hub 는 가입 뒤 직접, 나머지 셋은 "본문 위치 미확인". 셋은 구조가 ontology `curated/` 에 있다는 줄을 붙인다 |
  | `visibility` | `redistributable` 참이면 `full`, 거짓이면 `structure_only` |
  | `size` | frontmatter `n` |
  | `source` | `built_from` 에서 출처를 정해 문장으로. `public.*` 이면 운영 DB. ontology 의 `source` 는 `server-items-*` 에서 틀려서(`external` 인데 운영 DB) 안 믿고 `description` 에 남긴다 |
  | `collected_by` | `built_by`, 없으면 `built_from` |
  | `description` | 받는 자리가 없는 `pii`·`language`·`register`·`transcription`·`evidence`·`schema`·`speaker_coverage` |

- 색인 한 줄은 `unit_id` 하나다. 모든 `curated/` 행이 `unit_id` 를 갖고, 열여섯은 한 파일의 고유 `unit_id` 수가 `n` 과 같다
- **예외 하나.** `meetings-retraction-cases-60` 은 `labels.jsonl` 에 1차 라벨(`p=1`, 80)과 2차 판정(`p=2`, 60)이 섞여 있고 `n` 은 2차만 센다. 이 데이터셋만 `p=2` 로 거른다. 고유 수가 `n` 과 맞는 파일이 없는 데이터셋이 더 나오면 변환이 멈추고 이름을 댄다 — 조용히 첫 파일을 고르지 않는다
- 검증: `uv run python -m scripts.migrate_datasets ontology --source ../heymoa-ontology` 뒤 검증기가 17개를 통과. 대조표가 원본 frontmatter 의 필드마다 새 카드의 자리 또는 `description` 을 가리킨다
- 되돌리기: revert 하나. 본문을 안 만들었으므로 `store/` 는 비어 있다

### 4. 조건별 정책 덮어쓰기

- **APP-561 에서 옮겨 온 항목이다**(사용자 결정 — 이슈를 늘리지 않는다)
- 바꾸는 것: `benchmarks/experiment/overrides.py`(신규), `preflight.py` 의 `_comparison_problems` → 조건마다 적용해 보는 검사, `execute.py` 가 조건마다 적용한 정책을 넘기고 `conditions[이름].policy_hash` 를 남김, `tests/unit/benchmarks/experiment/test_preflight.py`·`test_execute.py`, `docs/design/experiments.md`
- 경로 규칙: 첫 조각은 `Policies` 필드, 그 뒤 dict 는 키, 목록은 `key`(없으면 `name`)가 같은 항목. **정책 모델이 `extra="forbid"` 가 아니라 모르는 키를 조용히 버리므로 경로가 있는지를 먼저 본다.** 값은 원래 모델 클래스로 다시 검증한다
- 제품 코드(`load_policies`, 정책 모델)는 안 고친다
- 검증: `uv run pytest tests/unit/benchmarks/experiment/ -q`. 오타 경로가 띄우기 전에 막히고, `effort: huge` 가 제품 검증으로 막히고, 유효한 덮어쓰기의 비교 실험이 검사를 통과한다. 실행 기록에서 기준선과 후보의 `policy_hash` 가 다르다
- 되돌리기: revert 하나

### 5. ontology 본문

- 바꾸는 것: `scripts/migration/ontology.py` 에 외부 공개 데이터 중 ontology `raw/` 에 텍스트가 추적된 넷 → `store/<이름>/*.parquet`. 세션인 `hf-meetingbank-sessions-100` 은 `_from_store` 가 읽는 `sessions.parquet`·`utterances.parquet` 모양으로 낸다. **우리 회의 전사는 `store/` 를 안 만든다**(사용자 결정 C). `store/` 에서 커밋하는 것은 없다
- **사용자가 C 의 이 부분을 뒤집었다(순서 11 도중).** 원본에 있는 것을 전부 store 에 쓴다 — 모든 데이터셋의 `curated/`·`raw/`(이 기계에 있을 때)·qrels 를 모양 그대로, 발화 텍스트가 있으면 세션 모양으로도. 원본의 `ended_at_ms` 가 있으면 끝 시각으로 쓴다. **카드의 받는 길은 그대로 미정이다** — 팀이 운영 발화를 받는 경로가 정해진 것이 아니라 이 기계의 추적 안 되는 store 가 찬 것이다. `meetings-sessions-88` 과 AI Hub 는 이 기계에도 본문이 없어 `curated/` 만 선다
- **원본 발화 번호(`line_no`·`sequence`)는 `source_sequence` 로 따로 남긴다.** qrels·라벨이 원본 번호로 발화를 가리키는데, 원본 세션이 회의 중간부터의 발췌라(`line_no 4`·`sequence 68` 에서 시작) 전사 좌표만 남기면 qmsum qrels 의 9.3%·elitr-en 의 5.6% 가 다른 발화를 가리켰다. **전사 좌표 `sequence` 는 1 부터 빈틈 없이 매긴다** — 원본 번호를 좌표로 쓰면 실시간 스냅숏의 연속 번호 불변식에 걸린다(교차 리뷰 5회차). `TranscriptSession` 이 만들 때 연속을 검사한다. 한 세션 안에서 원본 번호가 겹치면 멈춘다
- **전사가 없는 데이터셋은 띄우기 전에 막는다.** store 에 `sessions.parquet` 이 없고 샘플도 없으면 `load_sessions` 가 읽을 것이 없다. 검사가 카드만 보면 결과 폴더를 연 뒤에 pyarrow 오류로 멈춘다. store 와 샘플 중 무엇을 읽을지는 `session_origin` 하나가 정하고 로더와 검사가 같이 쓴다
- 검증: ontology 가 있는 기계에서 `load_sessions` 가 `hf-meetingbank-sessions-100` 을 `Origin.STORE` 로 읽고 `SessionSet.complete` 가 참. `git status` 에 `store/` 가 안 보인다
- 되돌리기: revert 하나

### 6. 회의록 공통 층과 시리즈 어댑터

- 바꾸는 것: `scripts/migration/notes.py`, `tests/unit/scripts/test_migration.py`. 화자 접두를 읽는 층과 참석자 명단을 찾는 층
- **시리즈별 어댑터를 두지 않는다.** 명단 모양이 셋(표·괄호 약칭 목록·한 줄)이고 같은 시리즈 안에서도 해에 따라 바뀐다. 시리즈마다 짜면 한 시리즈 안의 모양 변화를 놓치므로 셋을 차례로 보는 것 하나로 둔다
- 사람이 아닌 접두(`Presenter`·`Note`·`Action Item`·화상 회의 채팅)는 시리즈마다 60개 표본에서 센 접두에서 뽑은 목록으로 거른다
- 빈 줄이 발화를 끝낸다. 화자 없는 다음 문단을 앞 화자에게 붙이지 않는다
- 검증: `uv run pytest tests/unit/scripts/test_migration.py`. 시리즈마다 색인 한 건을 열어 화자 상태 건수가 표본 실측과 같은 자릿수인지 사람이 본다
- 되돌리기: revert 하나
- 주의: 명단을 **찾은 척하고 틀리게 찾는 것**은 검사가 못 잡는다. 그래서 사람이 한 건씩 본다

### 7. 회의록 아홉의 카드와 색인

- 바꾸는 것: `scripts/migration/notes_series.py`(신규), 카드·색인 쓰기를 `ontology.py` 에서 `scripts/migration/catalog.py` 로 옮김, `migrate_datasets.py` 에 `notes` 하위 명령, `datasets/cards/*.yaml` 9개, `datasets/index/` 9개, `store/` 세션(추적 안 함)
- **회의로 세는 파일은 시리즈마다 폴더와 이름 규칙으로 고른다.** 안건·운영 문서·제안서 첨부가 섞여 있다. w3ctag 의 `raw-minutes/` 가 연도 폴더 minutes 와 같은 날짜를 담은 것은 뺀다 — 같은 회의가 두 번 들어가면 회의 간 연결이 틀리게 잡힌다. 정리본인 연도 폴더 쪽을 남긴다. 날짜는 파일 이름 형식이 넷이라(`2016-03-29`·`29-03-2016`·`MM-DD-주제`·`MM-장소/DD`) 넷을 다 읽어 맞춘다. 이름에 날짜가 없는 멜버른 대면 회의(`2016/01-mel/minutes-day1~3`)는 머리의 참석자 줄로 같은 회의임을 확인했다. 뺀 것은 8건이다 ethereum-pm 은 AllCoreDevs EL·CL 만 넣는다
- 라이선스: openjs-cpc 는 MIT 라 `redistributable: true`, tc39-ecma402 는 Ecma IPR 정책이라 재배포 조건 미확인으로 거짓, 나머지는 라이선스 파일이 없어 거짓. `access` 는 전부 `public`, `fetch` 는 clone·고정 커밋·이 변환 명령
- 색인 필드는 `utterance_count`·`named`·`labeled`·`speaker_state`·`roster_size`·`content_sha`. **`utterances` 로 부르면 검증기가 본문으로 본다**
- 발화가 없는 회의록은 색인에만 있고 store 세션에는 없다(세션은 발화가 하나 이상). 카드 크기와 store 세션 수가 다를 수 있다
- 대화가 사실상 없는 시리즈는 `tc39-proposals` 하나다. spec 은 셋이라 적었는데 첫 측정 정규식이 `* James:` 처럼 글머리표로 시작하는 화자를 못 잡았다 — 마감 때 spec 을 고친다
- 검증: 검증기가 9개를 통과. `tc39-proposals` 가 발화 0 으로 선다. 회의록 한 시리즈가 `load_sessions` 로 복원된다. ontology 변환을 다시 돌려 `datasets/` 에 diff 가 없다(카드·색인 쓰기를 옮긴 것의 확인)
- 되돌리기: revert 하나

### 8. AMI 범위 참조와 전사

- 바꾸는 것: `scripts/migration/ami.py`. 범위 참조(`words.xml#id(a)..id(b)`)를 푸는 자리, `words`·`segments` → `TranscriptSession`
- 발화 하나는 세그먼트 하나다. 글자는 범위 안의 `w` 만 잇고(`vocalsound`·`disfmarker`·`gap` 은 뺀다) 구두점(`punc="true"`)은 앞 단어에 붙인다. 채널(`A`~`D`)을 가로질러 시작 시각순으로 번호를 붙인다. 소리만 있는 세그먼트는 발화가 아니다
- 풀지 못한 참조(없는 파일·없는 id)는 버리지 않고 센다. 일부만 빠지면 결과가 그럴듯해 보여 알아채지 못한다
- 검증: 171 회의 전부를 읽어 풀지 못한 참조가 0 이다. 회의 하나가 `TranscriptSession` 과 `restore.to_transcript` 를 지난다. **`SpokenLine.finalized_after_ms` 는 세그먼트의 실제 끝 시각이다.** 다만 `restore.to_transcript` 가 겹치지 않는 순서를 만들려고 끝을 `max(실제 끝, 앞 발화의 끝)` 로 잡아서, 채널이 겹쳐 말한 발화는 제품이 받는 `Transcript` 에서 끝이 밀린다(ES2002a 에서 236 중 86). `restore` 의 설계이고 이 이슈는 고치지 않는다 — AMI 로 시각·겹침을 재는 실험은 이 경로로 못 한다
- 되돌리기: revert 하나

### 9. AMI 참조 항목과 카드

- 바꾸는 것: `scripts/migration/ami.py` 에 요약 읽기와 카드·색인·store, `migrate_datasets.py` 에 `ami` 하위 명령, `datasets/cards/ami-meetings-171.yaml`, 색인
- **요약이 있는 회의는 171 중 142 다.** 29 회의는 요약이 없고 색인의 `has_summary` 가 가른다. 절은 `abstract`·`actions`·`decisions`·`problems` 넷이고 넷 다 싣는다 — `problems` 는 우리 분석에 대응하는 섹션이 없다
- **요약 문장은 글자를 직접 담고 본문을 범위로 가리키지 않는다.** 그래서 "안 풀린 참조 0건" 은 이 층에 해당하지 않는다. 참조 풀기는 순서 8 에서 words·segments 로 끝났다. 요약 문장과 근거 발화의 연결은 `extractive` 층이라 이 이슈는 읽지 않는다
- CC BY 4.0 이라 `visibility: full` 이고 색인에 요약 글자를 싣는다. 카드의 `source` 가 출처를 밝힌다. 풀지 못한 범위 참조가 있으면 변환이 멈춘다
- 검증: 검증기가 카드를 통과. 요약이 있는 회의 142·없는 29, 절별 문장 1,199·306·694·450. `load_sessions` 가 171 세션을 본문에서 읽고 `complete` 가 참
- 되돌리기: revert 하나

### 10. 과거 회차 아카이브

- 바꾸는 것: `docs/archive/ontology/` 에 `experiments/`·`NUMBERS.md`·`REGULATIONS.md`·`MAPPING.md`·`legacy-experiments/`·`README.md`, `docs/README.md` 색인 한 줄
- **`experiments/` 를 폴더째 옮기지 않는다.** 추적 파일 113 중 55 에 운영 회의 발화나 재배포가 막힌 외부 본문이 들어 있다(`artifacts/*.jsonl`·`samples/`·재생 기록·전사 대조 페이지). 커밋하면 이력에서 지워도 남는다. 본문을 담는 필드에 긴 문자열이 있거나 데이터 파일에 긴 한국어 문장이 20개를 넘으면 뺀다. 뺀 목록은 아카이브 README 가 든다
- 남은 보고서와 확정 수치·규정 문서의 한국어 조각을 실제 회의 전사와 대조해 일치 0건을 확인한다. 대조 기준에 없는 원본(`meetings-sessions-88` 전체·운영 DB 명제 내용·AI Hub)이 있다는 한계를 README 에 적는다
- 실험 코드 `code/*.py` 는 옮기지 않는다. ruff 에 제외 설정이 없어 `ruff check .` 가 옛 코드를 검사한다. 원본에 그대로 있다
- **철회표가 가리키는 v43~v60 은 `legacy/work/experiments/` 에 있다.** PRD 가 `legacy/` 를 뺐지만 이 열둘은 회차마다 본문 없는 보고서 한 장(3~7KB)이라 `legacy-experiments/` 로 옮긴다. 그래야 철회표의 수마다 회차 기록이 아카이브에 있다
- 검증: 철회표가 가리키는 회차 17개 전부가 아카이브에 있다. 옮긴 파일에 본문 필드가 없고 실제 발화 대조가 0건이다. `ruff check .` 가 통과한다
- 되돌리기: revert 하나

### 11. 규격 문서

- 바꾸는 것: `datasets/README.md` 를 실제 들어온 것에 맞춘다 — 원천 넷(ontology·공개 회의록·AMI·합성)과 변환 명령 셋, `store/` 에 예외 없음, 재배포가 막힌 데이터셋은 샘플 없음, 색인 파일 이름 규칙과 색인에 쓰면 안 되는 필드 이름, 화자 상태 셋, 시각이 없거나 밀리는 데이터셋
- **순서 5 가 qrels 를 빠뜨렸다.** ontology 의 qrels 세 벌은 `raw/` 가 아니라 옆의 `qrels/` 에 있어서 변환이 안 봤다. `store.write_qrels` 로 `store/<이름>/qrels.parquet` 을 만든다
- `.dockerignore` 에 `datasets/store` 를 더한다. Dockerfile 이 COPY 하지는 않지만 로컬 빌드의 컨텍스트로 운영 발화가 올라가지 않게 한다
- ontology `datasets/schemas/*.json`(curated 행의 필드 정의)은 아카이브에 넣는다. 본문이 없고 store 의 열 뜻을 읽을 때 필요하다
- 검증: 세 문서의 링크와 명령이 실제로 있다. qrels 세 벌이 store 에 줄 수 그대로 선다. `uv run ruff format --check .`
- 되돌리기: revert 하나

## 마지막 관문

11단계 뒤 검증 전문을 통째로 한 번.

```
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

`tests/unit/presentation/test_contract.py` 의 실패 둘은 이 브랜치 전부터 `dev` 에서 실패하던 것이다. 그 둘 말고 실패가 있으면 이 브랜치가 만든 것이다.

그리고 셋을 손으로 확인한다.

1. `git log --all --stat -- 'datasets/store/**'` 이 아무것도 안 낸다. 재배포가 막힌 본문이 이력에 없다는 뜻이다
2. ontology 를 checkout 하지 않은 상태에서 카드 스물일곱을 열거하고 각각의 출처·접근 방법·재배포 가능 여부가 읽힌다
3. 본문이 없는 기계에서 실험 하나가 샘플로 물러서고 기록의 `dataset_origin` 이 `samples` 로 남는다

`MOA_USES_PR=true` 라 PR CI 가 한 번 더 돌지만, **1은 CI 가 안 본다.** 사람이 본다.

## 안 하는 것

- 실험의 `variable` 과 덮어쓰기 대상의 일치 검사. 실제로 생기면 그때 넣는다

- AMI 주석 층 여섯(`dialogueActs`·`argumentation`·`extractive`·`topics`·`namedEntities`·`decision`). 카드와 색인에 있다는 사실만 남긴다. 어느 지표가 쓸지 정해질 때 그 지표와 함께 읽는다
- AMI 주석 어휘를 ontology `DialogueAct` 에 맺는 것. 이름이 겹칠 뿐 정의가 같은지 확인한 적이 없다
- 루브릭·판정 수집 도구·단가·예산 — APP-561
- ontology `legacy/` 2.0G 와 `data/` DB 덤프
- 회의록 라이선스 확정과 `store/` 전달 경로 결정. 카드가 빈 채로 들어가고 검증기가 표시한다
- `benchmarks/datasets/loading.py`·`card.py` 수정. 변환이 정규화해서 내므로 고칠 것이 없다
