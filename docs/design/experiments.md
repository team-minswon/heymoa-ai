# 실험을 돌리는 자리

제품 코드를 직접 불러 조건 둘을 나란히 재고, 무엇을 어떤 조건에서 쟀는지를 남깁니다.
설계 근거는 docs 레포의 PRO-46 spec(APP-559·APP-560·APP-561)에 있습니다. 여기는 무엇이 어디 있고
어떻게 부르는지만 적습니다.

## 실험에 필요한 것은 셋

```
데이터셋 ──▶ 목 서버 ──▶ 제품 어댑터 ──▶ 제품 use case ──▶ 기록 ──▶ 채점 ──▶ 보고서
                              ▲
                          카세트(모델 응답) ◀── 계측(단가·원장·상한)
```

- **운영 사용자 데이터를 실험 입력과 벤치마크 버킷에 넣지 않습니다.** 운영 DB·그 복원본을 읽는 경로를 두지 않습니다(APP-1372).
- **데이터셋**은 최상위 `datasets/`입니다. 본문은 커밋하지 않고 카드·색인·샘플만 둡니다.
  규격은 [`datasets/README.md`](../../datasets/README.md)입니다.
- **목 서버**는 httpx transport입니다. port를 대역으로 바꾸면 서버 어댑터와 wire 파싱이
  실험에서 빠집니다. transport를 바꾸면 그 둘까지 제품 코드가 돕니다.
- **카세트**도 httpx transport입니다. `ChatOpenAI`가 http 클라이언트를 받으므로 구조화
  출력·도구 바인딩·스트리밍이 전부 제품 코드로 돕니다. 게이트웨이로 나가는 요청은 이 transport 에서
  계측이 먼저 막고, 응답의 토큰과 실비를 셉니다.

## 자리

`workflow` 마다 케이스를 읽는 법(`CASE_LOADERS`)과 한 줄씩 돌리는 adapter(`ADAPTERS`)가 있습니다(`benchmarks/experiment/adapters.py`).

| `workflow` | 케이스 | 부르는 것 | 한계 |
|---|---|---|---|
| `analysis` | 전사 세션 하나 | 이 트리에서 돌지 않습니다 | pro-34 병합으로 3섹션 분석기가 지워졌습니다. 기준 기록은 병합 전 커밋에서 뜨고, 여기서는 그 기록을 채점만 합니다. 띄우기 전 검사가 막고 보고서에 "실행 안 함"으로 나옵니다 |
| `chat` | 케이스 JSON 하나(여러 턴) | `benchmarks.chat.run.run_case`(pytest 채팅 게이트와 같은 조립) | 검색은 기본이 대역입니다. 케이스 회의록 전사(와 심은 `search_hits`)에서 질의 낱말의 2·3글자 조각이 겹치는 줄을 점수순으로 줍니다. 순위는 pgvector 가 아니라 어휘 겹침입니다. `needs_index: true` 면 아래 「실물 색인 모드」로 돕니다 |
| `live` | 전사 세션 하나를 6줄씩 자른 배치 | 제품 실시간 분류기 | 배치의 변경을 메모리 원장(`benchmarks/live/ledger.py`)에 쌓아 다음 스냅숏에 싣습니다(`live.feed_proposals`). **원장은 서버 적용 규칙의 근사**라 기록 `ledger.approximate` 와 보고서 한계에 적습니다. 워터마크·재시도·apply 왕복은 없습니다 |
| `meeting_summary` | 명제·발화를 굳힌 회의 JSON 하나(`benchmarks/meeting/cases.py`) | 제품 회의 그래프(`LangGraphMeetingGeneration`)가 SUMMARY 영역을 운영처럼 돌림 | 준비 확인은 늘 준비됨입니다. 기록 `agenda` 에 단계별 대체 사유가 실립니다 — 대체도 영역으로는 성공이라 채점 전에 이것부터 셉니다. 회의 안 관계 자리(`meeting_relation`)는 APP-922 에서 퇴역했습니다(관계는 실시간 흐름이 서버 원장에 쌓습니다) |
| `summary_loss` | 전사 세션 하나 | 실시간 분류의 누적 명제를 `MeetingInputDto`으로 옮긴 뒤 제품 관계+요약 경로 | 병합 전 `analysis` 결과를 기준선으로 가리키는 비교만 받습니다. 누적 원장은 `live`와 같은 근사입니다 |
| `project_relation` | 회의 명제·프로젝트 스냅숏·명제별 후보를 고정한 JSON 하나(`benchmarks/project/cases.py`) | 제품 `MeetingLinker.analyze_projects`의 승인 후보→조건 검증 그래프 | 후보 수집(색인·그래프)은 재지 않습니다. 강한 관계·이어짐과 실행 결과를 기록하며 옛 정답은 새 결과에 미적용입니다. 회의 입력 규칙은 회의 자리와 같은 로더를 씁니다 |
| `project_summary` | 프로젝트 분석 요청 JSON 하나 | 제품 `ProjectGenerationService` | 모델을 안 부르고 끝나는 실패(불완전한 스냅숏 등)도 운영과 같은 실패 코드로 기록합니다 |

검색만 따로 재는 자리는 없습니다. 검색 품질은 채팅의 실물 색인 모드로 잽니다.

## 실물 색인 모드

`needs_index: true` 인 채팅 실험은 전사 검색을 대역 대신 운영 코드로 돌립니다. 전용 Postgres(pgvector)에 운영
마이그레이션을 올리고, 케이스가 내놓는 말(`case_passages` — 전사 줄과 심은 `search_hits`)을 운영 색인기
(`TranscriptIndexingService` → `PgTranscriptIndex`: 같은 자르기·같은 임베딩 모델·같은 적재)로 넣은 뒤, 운영 정책 그대로
조립한 검색(운영 `build_search` 와 같은 조립, 지금은 의미 축 하나)을 채팅 runner 에 주입합니다(`benchmarks/chat/runtime/indexed_search.py`).

| 무엇 | 규칙 |
|---|---|
| DB | `BENCHMARK_INDEX_DATABASE_URL`. 개발 DB 를 주지 않습니다. 없으면 띄우기 전 검사가 막습니다. 채팅이 아닌 자리도 막습니다 |
| 회의록 id | 케이스 id 를 그대로 넣지 않고 (id·본문·임베딩 모델·자르기 크기)의 해시로 바꿔 넣습니다. 케이스마다 같은 id 에 다른 본문을 싣기 때문입니다. 검색 결과는 케이스의 id 로 되돌립니다 |
| 캐시 | 그 해시 id 의 행이 이미 있으면 다시 넣지 않습니다. 같은 회의록은 케이스·조건·회차를 건너 한 번만 임베딩합니다 |
| 임베딩 호출 | 전사·질의 임베딩 모두 그 조건의 카세트 transport 를 지납니다. 녹음이면 카세트에 남아 재생이 과금 없이 같은 벡터를 받습니다. 원장에는 제품 호출로 적힙니다 |
| 재현 | 같은 색인·같은 질의면 같은 결과입니다. 질의 임베딩도 재생되므로 재생 회차는 녹음 회차와 같은 순위를 봅니다 |
| 기록 | `search_double` 이 `real-index-v1:<운영 레인>`(예: `real-index-v1:vector`), `search_index` 에 조건마다 임베딩 모델과 색인 지문. 대역 회차와 비교하면 선언 밖 차이로 나옵니다 |

**색인만 먼저 채웁니다.** 실험이 케이스마다 색인을 채우며 돌 수도 있지만, 그러면 임베딩을 사려고 채팅 모델까지 부릅니다.
`index` 명령은 임베딩만 부릅니다. 녹음으로 한 번 채우면 DB 를 지운 뒤에도 `--mode replay` 로 과금 없이 다시 채웁니다.

```bash
BENCHMARK_INDEX_DATABASE_URL=postgresql+psycopg://heymoa:heymoa@localhost:55512/heymoa_ai_test \
  uv run python -m benchmarks index <정의.yaml> --mode record --paid   # 정의에 needs_index·max_usd
BENCHMARK_INDEX_DATABASE_URL=... uv run python -m benchmarks run <정의.yaml>       # 재생이면 과금 없음
```

명제 색인(`candidate_index`)은 채우지 않습니다. 채팅 runner 가 아직 명제 검색 도구를 받지 않아 채워도 읽는 쪽이 없습니다.
조건이 임베딩 모델이나 자르기 크기를 덮어쓰면 `index` 명령은 배포 정책 기준으로만 채우므로, 그 조건은 실험 중에 다시 임베딩합니다.

## 실험 한 번

**돌리기 전에 데이터셋 본문을 이관합니다.** `datasets/store/` 는 커밋되지 않아서 `exp/<실험-이름>`
워크트리를 새로 파면 비어 있습니다. 비어 있으면 샘플이 있는 데이터셋은 샘플로 물러서 다른 표본을
재고, 샘플이 없는 데이터셋은 띄우기 전 검사가 "읽을 전사가 없습니다" 로 막습니다. 실험이 쓰는
데이터셋 카드의 `fetch` 가 원본을 받는 법을 적고, 이관 명령은
[`datasets/README.md`](../../datasets/README.md) 에 있습니다.

```bash
uv run python -m scripts.migrate_datasets ontology --source <heymoa-ontology 체크아웃>
uv run python -m scripts.migrate_datasets notes --source <회의록 clone 들의 부모 폴더>
uv run python -m scripts.migrate_datasets ami --source <AMI manual 폴더>
```

필요한 명령만 돌립니다. 같은 기계에 이미 만든 store 가 있으면 그 폴더를 복사해도 됩니다. 우리 회의
전사는 운영 DB 에서 뽑은 원본(ontology `raw/`)이 있는 기계에서만 store 가 섭니다. 돌린 뒤
`manifest.json` 의 `dataset_origin` 이 `store` 인지 봅니다 — `samples` 면 본문을 안 읽은 것입니다.

```bash
uv run python -m benchmarks run benchmarks/experiment/examples/live-prompt.yaml \
  --mode record --paid --results <레포 밖 폴더>
```

종료 코드가 0이 아니면 안 떴거나 실패로 끝난 것입니다. 2는 띄우기 전 검사에 걸린 것이고
1은 기대만큼 안 나온 것입니다. **미커밋 변경이 있으면 안 뜹니다** — 기록의 코드 커밋이
아무것도 안 가리키게 되기 때문입니다. 같은 이유로 결과 폴더를 레포 안에 두면 앞 실험의 기록이
미커밋 변경이 되어 다음 실험이 안 뜹니다. 연달아 돌릴 때는 `--results` 를 레포 밖에 둡니다.

정의의 `max_cases` 는 데이터셋 앞에서부터 N개만 돌립니다. 1·2·4 개로 동작을 확인하는 스모크
테스트에 씁니다.

**조정 값은 [`benchmarks/settings.yml`](../../benchmarks/settings.yml) 이 정본입니다.** 기본 경로·단가 스냅숏·표본 하한·판정자
모델과 제한 시간·판정자 검증 문턱·실시간 배치와 맥락 줄 수·채팅 승인 상한이 있고, 키마다 바꿀 이유를 적었습니다.
다른 파일은 `python -m benchmarks --settings <yml> <명령>` 으로 주고, 명령에 명시한 플래그(`--results`·`--judge-model` 등)가
설정을 덮습니다. 모르는 키가 있으면 명령이 exit 2 로 안 뜹니다. 정의의 `criteria.n_min` 이 표본 하한보다 낮으면 띄우기 전 검사가 막습니다.

**실험을 돌리는 데는 Linear 이슈를 안 팝니다** (CLAUDE.md). 브랜치는 `exp/<실험-이름>`입니다.
정의에는 번호가 없고, 몇 번째 실험인지는 실행이 결과 폴더에 붙입니다 — 정의 파일을 돌려쓰는
일이 흔해서 번호를 정의에 박으면 이름과 실제 순서가 어긋납니다.

## 유형 셋

전부에 판정 기준을 요구하면 한 번 돌려 보는 일을 못 하고, 아무것도 요구하지 않으면 판정에
쓸 실험이 근거 없이 섭니다. 정의에 유형을 적게 합니다.

| `kind` | 조건 | 판정 기준 | 무엇에 |
|---|---|---|---|
| `probe` | 하나로도 | 없어도 됨 | 탐색. 판정에 쓰지 않습니다 |
| `baseline` | 하나 | 없어도 됨 | 기준선 측정 |
| `comparison` | 둘 이상, 또는 하나와 `baseline` | 필수 | 비교. `baseline` 은 아래 「기준선 재사용 비교」 |

## 조건별 프롬프트

벤치마크는 늘 레포 프롬프트로 돈다. 조립이 제품 container 를 거치지 않고 `StaticPrompts(정책의 프롬프트)` 를 직접
세우므로 운영 DB 의 활성 버전이 원천이 되지 않는다(`pyproject.toml` 의 import-linter 계약 「실험은 운영 프롬프트 원천을 모른다」가 그 구조를 고정한다).

조건마다 프롬프트를 바꾸는 길은 둘이다.

```yaml
conditions:
  - name: baseline
  - name: candidate
    prompts:
      live/context: prompts/live-v2.md        # 정의 파일 옆 경로. 파일 내용이 그 이름의 프롬프트다
  - name: short
    overrides:
      prompt_fallbacks.live/context: 짧은 지시  # 인라인 덮어쓰기
```

같은 이름을 둘 다 주거나, 파일이 없거나 비었거나 정의 폴더 밖이거나, 정책에 없는 프롬프트 이름이면 띄우기 전 검사가 막는다(exit 2).
`manifest.json` 의 `prompt_hashes` 가 조건마다 실제로 주입한 프롬프트의 지문이고, `prompt_sources` 가 이름마다
원천(`file:<경로>`·`inline`·`policy`)이다. 파일로 바꾼 조건도 선언된 차이로 센다.

## 모드 셋

| `mode` | 모델 호출 | 카세트 | 과금 |
|---|---|---|---|
| `replay` | 안 함 | 읽음. 없으면 실패 | 없음. 토큰은 녹음 당시 값을 셉니다 |
| `record` | 함 | 씀 | 있음 |
| `live` | 함 | 안 씀 | 있음 |

**게이트웨이로 나가는 모드는 사람의 승인과 상한이 있어야 뜹니다.** `--paid` 를 주고 정의에
`max_usd` 를 적습니다. 조건이 쓰는 모델이 단가표에 없어도 띄우기 전 검사가 막습니다.

**카세트는 실험끼리 나눠 씁니다.** 키가 요청 본문이라 같은 프롬프트에 같은 입력이면 실험이
달라도 같은 키입니다. 실험마다 갈라 담으면 실험을 새로 만들 때마다 기준선을 다시 삽니다.

## 예산

| 무엇 | 어디 | 규칙 |
|---|---|---|
| 단가 | `benchmarks/budget/pricing-snapshot-<확인일>.yaml` | 게이트웨이 endpoint 목록의 단가를 확인일로 동결합니다. 모델마다 갈 수 있는 endpoint 중 최고가를 적습니다. 새로 확인하면 파일을 더하고 `benchmarks/settings.yml` 의 `pricing.snapshot` 을 옮깁니다 |
| 원장 | `$XDG_DATA_HOME/heymoa/benchmarks/ledger.jsonl`(`--ledger`) | 기계 하나에 하나이고 호출마다 한 줄을 더하기만 합니다. 거절하지 않습니다. 원장에 쓸 수 없으면(디렉터리·부모가 파일·권한 없음) 첫 요청 전에 막습니다 |
| 상한 | 정의의 `max_usd`, 채점·검증의 `--max-usd` | **실험 이름**마다 원장 전체에 걸립니다. 같은 이름으로 다시 돌리면 잔액만 씁니다. 채점은 `<이름>:grade`, 검증은 `<이름>:verify` 로 따로 셉니다 |

- **잔액은 실비로 셉니다.** 호출마다 응답의 실비를 쓰고, 실비가 안 실린 호출(옛 원장 줄 포함)만 추정 USD 로
  셉니다. 요청 전에 단가표(단가 없는 모델 거절)와 잔액을 보고, 잔액이 없으면 요청을 안 보내고
  실행을 멈춰 `stopped_by` 에 남깁니다. 동시에 나간 호출은 각자 잔액을 보고 나가서 상한을 조금 넘을
  수 있고, 넘긴 값은 `overspent_usd` 에 남습니다.
- **보고서의 비용은 실비가 정본입니다.** 게이트웨이가 응답 사용량의 `cost` 에 싣는 값입니다. 추정은
  최고가라 실비보다 큽니다(스모크 실행에서 모든 자리가 2배).
- 사용량을 못 읽은 호출은 결측으로 세고, 비용을 0 으로 적지 않습니다. 과금 실행이면 잔액을 셀 수 없어 거기서
  멈추고 `stopped_by` 에 남깁니다. 요청이 나간 뒤 응답을 기다리거나 본문을 읽다 실패한 호출도 같습니다(연결조차 못 한 호출은 뺍니다). 원장에 그런 줄이 남은 실험 이름은
  다시 돌려도 막히니 이름을 바꿔 돌립니다.

## 채점·검증·보고서

```bash
uv run python -m benchmarks grade <결과 폴더> --paid --max-usd 0.50
uv run python -m benchmarks grade <결과 폴더> --replay          # 녹음에서 과금 없이 다시 채점
uv run python -m benchmarks grade <결과 폴더> --judge-source codex   # Codex 판정자. 과금 승인 없이 뜸
uv run python -m benchmarks grade <결과 폴더> --judge-source decisions --judge-model typesafe/jev-1.14 --paid --max-usd 0.10  # 결정 모델 등급 판정자
uv run python -m benchmarks grade <결과 폴더> ... --grades-only                      # 주장 판정을 건너뛰고 등급만
uv run python -m benchmarks grade <결과 폴더> ... --claims-sample 20 [--claims-seed 0]  # 주장 판정은 케이스 표본으로만
uv run python -m benchmarks rules <결과 폴더>                   # 규칙 층만 다시 판정. 판정자를 안 부름
uv run python -m benchmarks verify-judge <결과 폴더> --paid --max-usd 0.50 [--anchors <jsonl>]
uv run python -m benchmarks report <기준선 폴더> <후보 폴더> [--notes <yaml>]
uv run python -m benchmarks report <후보 폴더> [--results <결과 자리>]   # 후보 정의가 가리킨 기준선
uv run python -m benchmarks paired --baseline <폴더>... --candidate <폴더>...  # 회차 여럿의 짝 비교
uv run python -m benchmarks judge-agreement <판정자 A 폴더> <판정자 B 폴더>    # 같은 기록의 두 계열 일치
```

- **판정자 출처**는 설정 `judge_source`(`gateway`·`codex`·`decisions`)나 `--judge-source` 로 고릅니다. `codex` 면 등급·주장 판정자 둘 다
  `codex_judge` 모델(기본 `gpt-5.6-sol`, 제품 luna 와 다른 모델)로 `codex exec` 를 부르고 과금되지 않습니다. 그래서 `grade` 는
  `--paid`·`--max-usd` 없이 뜨고, 게이트웨이를 아예 만들지 않아 게이트웨이로 나가려는 요청은 막습니다(`judge_mode` 는 `live`).
  게이트웨이 주석 모델을 섞는 `verify-judge` 는 지금처럼 과금 승인이 필요합니다. 원장·녹음을 안 지나
  `--replay` 로 다시 채점할 수 없고, 채점 요약의 `judge_model` 이 codex 모델이라 검증도 같은 출처로 돌려야 합니다.
- `decisions` 면 등급 판정자만 `judge.model`(`--judge-model`)의 결정 모델로 게이트웨이 `/api/alpha/decisions` 를 부릅니다.
  등급은 자리 기준선 다섯 줄을 `score` 로 물어 기대 점수를 반올림하고(최빈값은 5 로 몰립니다), 고칠 곳과 루브릭의 따로 묻는
  칸은 `choice` 로 묻습니다. 이유 칸은 고정 문구입니다. 주장 판정자는 게이트웨이 그대로이고, 원장·녹음·`--replay` 를 그대로 지납니다.

- **채점**은 성공한 케이스를 판정 단위(분석 항목·채팅 턴·실시간 배치)로 풀어 판정자가 1~5 등급·고칠 곳
  태그·이유를 냅니다. 루브릭과 판정자 지시 문장은 실행 정의의 `language` 로 고른 `benchmarks/grading/resources/<언어>/` 입니다. 주장 판정의 분해·라벨·포함 지시문도 같은 언어로 고르고(관계·짝비교는 한국어판뿐), 영어 회의 요약은 sol·Sonnet 두 계열의 핵심 이해 판정(`resources/en/understanding/`)을 `understanding.jsonl` 에 더 남깁니다. 판정을 못 한 단위도 한 줄로
  남아 결측으로 셉니다. 상한에 걸린 뒤의 단위는 판정자를 안 부르고 멈춘 이유를 적은 결측이고, 취소나 판정자 조립 실패로 멈춰도 남은 단위를 결측으로 적습니다. 판정한
  단위가 하나도 없으면 exit 1 이고, 다시 채점하면 앞 요약·검증(`grading.json`·`verification.json`)을 먼저 지우고, 어떻게 끝나든(취소·판정자 조립 실패 포함) 이번 실행의 요약을 남깁니다.
  판정자 응답은 결과 폴더의 `judge-cassettes/` 에 녹음하고, `--replay` 는 그 녹음으로 과금 없이 같은 등급을 다시 냅니다(녹음이 없으면 앞 채점을 지우기 전에 exit 2).
- **규칙 층**은 채점이 판정자를 세우기 전에 모든 케이스(실패 포함)에 자리의 규칙 층(`benchmarks/grading/seats.py`)을
  돌려 `rule-checks.jsonl` 에 판정마다 한 줄(`condition·case_id·rule·unit·verdict·reason·needs_judge`)을 씁니다. 모델을
  부르지 않아 `--replay` 에서도 다시 씁니다. 규칙 층이 줄 하나를 못 읽으면 그 줄만 미적용이고, `needs_judge` 인 판정은 통과로 세지 않습니다.
  `rules` 는 이 규칙 층만 다시 돌려 `rule-checks.jsonl` 을 새로 쓰고 등급·주장 판정은 건드리지 않습니다 — 규칙을 더한 뒤
  이미 채점한 폴더에 과금 없이 반영하는 길입니다.
- **채팅의 주 지표는 정답 회수율·거짓 부재율**입니다(`benchmarks/chat/answers.py`). 등급은 근거에 충실한 「없습니다」에도
  높게 줘서, 긴 회의 스모크(v3) 26턴 중 14턴이 정답을 놓쳤는데 등급 평균이 4.81 이었습니다. 규칙 층이 턴마다
  `recall`(`must_mention` 그룹마다 하나 — 그룹 안 OR·그룹 사이 AND — 와 금지어·금지 정규식 없음),
  `false_absence`(정답을 놓친 채 부재 표현), `false_presence`(`signals_unknown` 턴에서 부재를 말하지 않음)를 남기고,
  보고서는 이 셋을 등급보다 앞에 둡니다. 등급 평균은 채팅에서 보조 지표입니다. 기대가 없는 턴은 분모에서 빠지고, 실패한 턴은 결측입니다.
- **주장 판정**은 등급 판정 뒤 같은 계측·녹음·상한으로 설정의 `claim_judge` 를 불러 `claims.jsonl` 에 과제 호출마다 한 줄
  (`condition·case_id·unit_id·task·role·claim_id·claim·outcome·reason·output·raw·cited·recovered_by_proposal`)을
  씁니다. 판정자를 부르지
  않은 단위(빈 요약의 빠짐·규칙 위반·정의 버전 불일치의 입력 불충분·계산 불가)와 형식·검사를 어긴 답의 원문도 한 줄입니다.

  `--grades-only` 는 주장 판정을 부르지 않고, `--claims-sample N` 은 케이스 id 를 정렬한 뒤 `--claims-seed` 로 N 개를 뽑아
  그 케이스만 주장 판정합니다(모든 조건·회차가 같은 시드면 같은 케이스). 건너뛴 케이스는 `claims.jsonl` 에 줄을 남기지 않고
  `grading.json` 의 `claims.skipped_cases`·`claims.sample` 에만 적어 결측으로 세지 않습니다. 보고서는 등급만 채점한 폴더에 주장
  지표 행을 세우지 않고, 표본 폴더의 주장 지표에는 건너뛴 케이스 수를 사유로 붙입니다. 후보 채점(후보 정의가 묶인 실행)은
  모든 케이스의 주장 판정을 요구해 두 옵션을 거절합니다(exit 2).

  | 자리 | 과제 |
  |---|---|
  | `chat`·`live` | 분해(1) → 라벨(2): 주장 헛것률·라벨 분포·인용 정확도 |
  | `meeting_summary` | 분해·라벨, 그리고 기준 요약 분해·라벨 → 뒷받침된 기준 주장의 포함(3): 정보 손실률 |
  | `summary_loss` | `meeting_summary` 과제 + 병합 전 전체 전사 요약과 누적 명제 요약의 순서 교환 짝비교(5): 손실 원인·요약 선호·순서 일관성 |
  | `project_relation` | 규칙 층(허용 방향·인용 범위·PROPOSED 인용)을 통과한 관계의 타당성(4) |
  | `analysis`·`project_summary` | 부르지 않음. 옛 자리이거나, 과제 2 의 근거 범위 문장이 승인 지식을 정의하지 않음 |

  기준 요약은 데이터셋 색인의 참조 절(`abstract`·`actions`·`decisions`, `benchmarks/datasets/references.py`)입니다. 정보 손실은
  참조가 있는 AMI에서만 계산하고, 합성·한국어 데이터셋에는 계산 불가 사유를 남깁니다. `summary_loss`의 짝비교(5)는
  후보 정의가 가리킨 `analysis` 결과의 전체 전사 요약과 누적 명제 요약을 순서 바꿔 두 번 판정합니다.
- **판정자 검증**은 녹음을 재생하지도 덮지도 않고 판정자를 실제로 다시 부릅니다. 채점한 폴더에서 잡음 바닥(같은 단위를 다시 채점한 차이), 제품 실패 주입에 대한
  반응, 앵커 재현을 봅니다. 주입은 `benchmarks/grading/verification/injections.py` 의 목록 전부를 모든 자리에 넣고, 판정자에게 보이는 산출이 실제로 바뀐 단위만 원래 채점과 비교합니다.
  넣을 자리가 없는 주입은 해당 없음이고 통과로 세지 않습니다. gate 를 겨냥한 주입(출처 없는 범위 밖 노트·판 혼합)은 등급 하락이 아니라
  그 칸이 참으로 뒤집힌 비율(`verification.gate_flip_share`)과 그 95% Wilson 하한(`gate_flip_lower`)으로 반응을 가리고, 음성 대조는
  gate 가 `gate_false_alarm` 넘게 뒤집히면 헛반응으로 실패입니다. 검증마다 통과 조건이 따로이고(잡음 바닥은 천장 안, 넣은 주입마다 반응, 앵커 전부 재현) 전체 상태는
  셋입니다 — 모두 실행해 모두 통과하면 **검증됨**, 모두 실행했는데 일부 실패하면 **부분 검증**(실패한 검증을 적고 판정자 지표를 채택 판단에서 뺍니다), 하나라도
  실행하지 않았거나 멈췄으면 **미검증**입니다. 검증됨이 아니면 exit 1 입니다. `state` 가 없는 옛 `verification.json` 은 통과였어도 미검증으로 읽습니다.
  앵커는 `--anchors` 로 주거나, 안 주면 설정 `annotation.models` 의 두 계열이 후보(`annotation.candidates` 개, 조건·케이스 순)를 따로 매겨 같은 등급이고 불확실 표시가 없는 것만 확정해
  `anchors.jsonl` 에 남깁니다(이유는 모델 초안 표시). 판정자는 앵커를 만드는 데 들어가지 않고, 두 주석 모델의 단가가 없으면 뜨지 않습니다(exit 2).
  두 주석의 일치(exact·±1·이차 가중 κ·결측률)는 `verification.json` 의 `agreement` 에, 사람이 볼 단위(갈린 것·1·5 경계·불확실 표시·주입을 못 잡은 단위, `review_queue.max_items` 까지)는 `review-queue.jsonl` 에 씁니다. 채점한 판정자와 다른 모델로는 검증하지 않고, 요약이 없거나 판정자를 알 수 없는 폴더도 검증하지 않습니다(exit 2). 다시 채점하면 됩니다. 다시 검증하면 앞 결과를 먼저 지우고, 어떻게 끝나든 이번 결과를 남깁니다(멈추거나 중단된 검증은 미검증).
- **gate** 는 판정자가 참·거짓·해당 없음 중 하나를 냅니다. 보고서는 해당 없음을 분모에서 빼고 결측과 따로 셉니다.
- **짝 비교**(`paired`)는 기준선·조건 회차 폴더 여럿의 케이스 정답 회수율·거짓 부재율(규칙 층 턴 판정 비율의 회차 중앙값)을 앞에,
  케이스 등급(보조)과 턴당 도구 왕복을 뒤에 두고 양측 정확 부호 검정으로, 정답 놓침·거짓 부재·gate 를 턴 McNemar(불일치 10 쌍 미만은 방향만)로
  맞대고(조건 우세는 지표의 좋은 방향 기준입니다 — 회수율·등급은 높을수록, 거짓 부재·왕복은 적을수록), 폴더마다 턴당 왕복·거절·서버 조회·리트리버(`transcripts.search`) 호출을 냅니다.
  조건이 둘 이상인 폴더는 거절합니다(exit 2). 회의 요약 폴더끼리는 회의 정보 손실률·근거 없는 주장 비율(회의마다 회차 중앙값, 판정 빠짐이 있는 회의는 그 회차에서 뺌)을 앞에, 등급(보조)을 뒤에 둡니다.
  회의 요약이 아닌 폴더나 주장 판정이 없는 폴더가 섞이면 거절합니다(exit 2).
- **보고서**는 결과 폴더 둘만 읽고 모델을 안 부릅니다. 같은 입력이면 같은 보고서입니다. 재생과
  게이트웨이 실행을 섞으면 거절하고, 회의 요약은 층 0 에 대체 발생 수·버린 해석 항목 수를 기록의 `agenda` 에서 채점 없이 세며, 표본 하한 아래는 구간을 적용하지 않으며(상대 구간은 기준선도 하한을 넘어야 합니다), 주의 구간에 원인이
  적히지 않으면 미해석입니다. 구간은 후보 정의의 `bands`(기본 `bands-initial.yaml`)를 씁니다 — 결과 보기 전에
  정의에 적으므로 실행 폴더의 정의 스냅숏이 사전등록입니다. 초기값이 아니면 `bands_reason` 이 있어야 뜨고, 보고서
  머리에 구간·바꾼 이유·판정자 검증 상태가 실리고, 판정자 검증 절에 잡음 바닥·앵커·주입별 반응(못 잡음 포함)이 실립니다. 검증됨이 아니면 판정자 등급 기반 지표는 관측 판정 표에서 빠지고 규칙·실행 지표만 남습니다. 보고서를 못 만들면 같은 이름의 앞 보고서를 지웁니다. 지연 p95 셋은 결측입니다. 녹음 transport 가 응답 전체를 받은 뒤 넘겨 채팅 첫 토큰 시각이 밀리고, 분석 섹션·실시간 cycle 지연은 표본이 기록에 없습니다. 표본 하한은 관측 수(케이스·판정 단위)로 봅니다.

## 결과 보관

결과 버킷(`BENCHMARK_*`, README 「벤치마크 결과 보관」)에 AWS SSO 로 올린다. 버킷 객체는 지울 수 없다.

로그인 세션 확인은 셋이다. ① `aws sts get-caller-identity --profile <프로필>` ② 만료면 `aws sso login --profile <프로필>`
③ `storage check` 가 같은 프로필로 호출자 역할(계정은 끝 네 자리만)과 버킷 접근(`head-bucket`)을 출력한다. 버킷에 쓰지 않는다.

```bash
uv run python -m benchmarks storage check
uv run python -m benchmarks storage upload <결과 폴더>                  # 실패한 올리기를 다시 한다
uv run python -m benchmarks storage fetch <lane> <실행> [--cassettes]   # → paths.results / paths.cassettes
uv run python -m benchmarks storage fetch --dataset <이름> <지문>       # → paths.datasets/store/<이름>/
```

- **띄우기 전 검사.** 버킷 설정이 있으면 과금 `run`(`--paid`)·`grade`(`--replay` 아님)·`verify-judge` 가 첫 모델 호출 전에
  `storage check` 와 같은 확인을 부르고, 실패하면 로그인 안내와 exit 2 로 멈춘다. 재생 실행과 `grade --replay` 는 이
  사전 확인으로 막지 않지만, 가리킨 기준선이 로컬에 없으면 아래 순서로 버킷에서 받는다.
- **자동 업로드.** `run`·`grade`·`verify-judge` 가 끝나면(멈춤·실패로 끝나도) 결과 폴더 전체(`judge-cassettes/` 포함),
  manifest `cassette_keys` 의 카세트, `store/<데이터셋>/` 스냅숏(버킷에 있는 키는 건너뜀), lane 색인 한 장
  (`lanes/<lane>/index/<started_at>-<실행>.json`)을 올린다. 키 배치는 `benchmarks/storage/layout.py`.
  모델 호출이 예외로 빠져나가 결과를 못 돌려받은 실행은 자동으로 안 올라가므로 `storage upload` 로 올린다.
- **실패.** 결과는 로컬에 남고 실패한 키와 다시 올리기 명령을 출력한다. 실험이 0 으로 끝났으면 exit 3, 이미 1 이면 1 그대로다.
  manifest 가 적은 카세트가 로컬에 없어 못 올린 것(`missing_cassettes`)도 실패로 센다. 한 묶음에서 일부가 실패해도
  올라간 객체의 키·버전은 `objects` 에 남는다.
  `storage upload` 는 실패하면 3, 결과 폴더가 아니거나 버킷 설정이 없으면 2. `storage fetch` 는 이름이 틀리거나
  받을 자리에 이미 있으면 2, 받다가 실패하면 3(반쯤 받은 폴더는 안 남긴다).
- **원격 보관 안 함.** 버킷 설정이 없으면 막지 않고 AWS 에 붙지 않으며, 결과 폴더의 `storage.json` 에 `"remote": false` 를 남긴다.
- **`storage.json`.** `remote`·`reason`·`bucket`·`lane`·`run`·`objects`(키·`version_id`)·`failed`·`missing_cassettes`·
  `dataset`(`uploaded`·`already_stored`·`failed`·`no_store`·`no_fingerprint`·`not_attempted`)·`error`·`uploaded_at`.
  자격 증명은 없다. 올리기 전에 앞 영수증을 지워 버킷에는 올라가지 않는다.

## 기준선 재사용 비교

비교는 `dev` ↔ `exp/*`, `exp/*` ↔ `exp/*` 처럼 커밋이 다른 결과 사이에서 한다. 기준선은 한 번 돌린 결과를
가리키고, 비교마다 다시 돌리지 않는다.

```yaml
kind: comparison
workflow: live
variable: prompt
conditions:
  - name: candidate            # 조건은 하나다. 기준선 조건을 다시 부르지 않는다
    prompts:
      live/context: prompts/live-v2.md
baseline:
  lane: live                   # 기준선 결과의 자리. 버킷에서 자리별로 받는다
  run: e003-live-prompt-2026-09-20-live   # 결과 폴더 이름
  code_rev: 1a2b3c4d           # 기준선 manifest 의 code_rev. 앞에서부터 일치(7자 이상)
criteria: { ... }              # 판정 기준은 이 형태에서도 필수다
```

`baseline` 은 `comparison` 만 적을 수 있고, 적으면 조건이 정확히 하나여야 한다. 폴더 번호는 브랜치마다 따로
세므로 이름만으로 가리키지 않고 커밋을 같이 적는다.

**받는 순서.** `run`·`grade`·`report <후보 폴더>` 가 아래 순서를 밟는다
(`benchmarks/report/comparison/baseline.py`). `run`·`report`는 `--results` 또는 설정의 결과 자리를 쓰고,
`grade`는 채점할 후보 폴더의 부모에서 찾는다. `grade`는 짝비교 기준선이 필요한 `summary_loss`에서만 받는다.

1. 위에서 고른 결과 자리에 `run` 이름의 폴더가 있으면 그것을 쓴다
2. 없으면 결과 버킷 `lanes/<lane>/runs/<run>/` 에서 숨은 자리로 받은 뒤 옮긴다. 받다 실패하면 반쯤 받은 폴더를 남기지 않는다
3. 버킷 설정(`BENCHMARK_RESULTS_BUCKET`)이 없는데 로컬에도 없으면 exit 2
4. 폴더의 `manifest.json` 커밋이 `code_rev` 로 시작하지 않으면 exit 2

`run` 은 결과 폴더를 열기 전에 기준선을 받아 아래 거절 조건을 먼저 본다. 돈을 쓴 뒤에 비교를 거절당하지
않게 하려는 것이다. 결과 자리를 레포 안에 두면 받은 기준선이 미커밋 변경이 되어 다음 실행이 안 뜨므로 레포 밖에 둔다.

**거절 조건.** 두 결과의 모드 부류(`replay` 대 `record`·`live`)·`dataset_fingerprint` 중 하나라도 다르면
나란히 놓지 않는다(exit 2). 자리도 같아야 하지만, `summary_loss`는 정의가 가리킨 `analysis` 기준선과의 교차 자리
비교를 허용합니다. 두 폴더를 직접 준 `report`도 후보 정의의 `baseline.lane`을 기준선 자리로 검사합니다
(`benchmarks/report/comparison/alignment.py`).

**차이 표.** 보고서 「두 결과의 차이」 절이 `code_rev`·`policy_hashes`·`prompt_hashes.<이름>`·`prompt_sources.<이름>`·
`call_sites`·`served` 중 다른 칸을 싣는다. 조건 이름은 결과마다 달라 대조에 쓰지 않고 조건마다의 값을 모은다.
후보 정의의 `variable` 이 바꿀 수 있는 칸 밖의 차이는 보고서 머리에 **선언 밖 차이** 로 표시한다.

| `variable` | 달라져도 되는 칸 |
|---|---|
| `prompt` | `prompt_hashes`·`prompt_sources` |
| `model` | `policy_hashes`·`call_sites`·`served` |
| `input`·`budget` | `policy_hashes` |
| `structure` | `policy_hashes`. 코드 구조를 바꾸면서 그 구조가 쓰는 정책 값(`context` 등)도 바꾼 비교 |

`code_rev` 차이는 브랜치 사이 비교의 전제라 표에만 싣고 선언 밖으로 세지 않는다.
## 연구 보고서 발행

```bash
uv run python -m benchmarks publish <후보 폴더> [--baseline <기준선 폴더>] [--verification <검증 폴더>] [--notes <yaml>]
```

- 결과 폴더를 읽어 `docs/reports/<lane>/<시작 시각 UTC>-<실험>/` 에 `report.md`·`definition.yaml`(기준선이 있으면
  `baseline-definition.yaml`)·조건이 덮어쓴 프롬프트(`prompts/<조건>-<이름>.md`)를 씁니다. 자리는 설정의 `paths.reports`
  이고 `--reports` 가 덮습니다. 모델을 부르지 않고 시각은 manifest 의 `started_at` 에서 와서, 같은 결과 폴더면 같은
  바이트입니다. 같은 이름으로 다시 발행하면 앞 폴더를 지우고 씁니다.
- 절은 머리·실험군과 데이터셋·지표 정의·관측·결과물·해석·판정자 검증·재현·한계입니다. manifest 는
  `ExperimentRecord` 로 읽고 비었거나 필드가 생기기 전의 기록이면 "기록 없음" 입니다. 아래 「재현 근거」 필드를
  싣습니다 — 데이터셋 지문·표본 분할은 데이터셋 절, `prompt_sources` 는 머리, `served`·`judge_served`·`judge_mode` 는
  재현 절, 관측 표는 분모 옆에 제외 수를 둡니다. 결과 폴더의 `storage.json` 이 없으면 "원격 보관 안 함", 있으면
  버킷·올린 시각·못 올린 키 수와 키마다 객체 버전을 싣고, 결과 폴더 지문에서는 뺍니다. 기록 행에
  `ledger.approximate` 가 있으면 한계에 근사 원장과 `ledger.fed`(앞 명제를 실었나)를 적습니다. 관측 절의 주장 라벨 분포와
  규칙 층 판정 수는 `claims.jsonl`·`rule-checks.jsonl` 에서 세고, 파일이 없으면 "기록 없음" 입니다. 두 파일의 지표 행은
  파일이 있는 폴더에만 서서, 비교 보고서는 두 결과가 모두 남겼을 때만 싣습니다.
- **본문 예시는 카드가 `redistributable: true` 인 데이터셋만 싣습니다.** 나머지는 판정 단위 id 와 `content_sha` 만
  싣고 산출과 판정 이유를 읽지 않습니다. 예시는 설정의 `report.example_grades` 가 고른 등급마다 첫 판정 단위 하나입니다.
- `--baseline` 을 주면 두 결과의 데이터셋 이름과 지문이 같아야 나란히 놓습니다. 지문이 한쪽이라도 없으면 막지 않고
  한계에 적습니다. 자리·모드 부류가 다르면 `report` 와 같이 거절합니다. 머리에 `report` 와 같은 차이 표(위 「차이 표」)와
  같은 규칙으로 센 "선언 밖 차이" 를 싣습니다.
- `--notes` 는 지표 → 원인입니다. 모델이 쓴 초안은 `{note: <원인>, drafted_by: <모델>}` 로 적어 "모델 초안" 으로
  표시합니다.
- exit 2 는 폴더·데이터셋을 못 읽었거나 두 결과를 나란히 놓을 수 없는 것입니다.

**착륙.** `exp/<실험-이름>` 브랜치에서 발행해 보고서 폴더를 커밋하고, 그 폴더만 별도 squash 머지로 `dev` 에
올립니다. 결과 폴더는 git 에 올리지 않습니다 — 결과 폴더 번호가 브랜치 사이에서 섞이지 않게 하고, 재배포할 수
없는 산출을 git 이력에 남기지 않으려는 것입니다.

## 남는 것

```
<결과 폴더>/e001-<이름>-<날짜>-<자리>/
├── definition.yaml     정의 스냅숏. 정의 파일이 나중에 바뀌어도 이 실험이 무엇을 물었는지 남습니다
├── manifest.json       실행 조건과 집계
├── records.jsonl       케이스별 산출. 실패도 한 줄입니다
├── rule-checks.jsonl   규칙 층 판정. 채점이 모델 없이 씁니다
├── grades.jsonl        판정 단위별 등급
├── claims.jsonl        주장 단위 판정. 판정자를 부르지 않은 단위와 실패한 답의 원문도 한 줄입니다
├── understanding.jsonl 영어 회의 요약의 핵심 이해 판정. 회의 하나가 한 줄이고 두 계열의 답과 빠짐 수가 있습니다
├── grading.json        채점의 판정자·사용량
├── judge-cassettes/    채점의 판정자 응답 녹음. --replay 가 읽습니다
├── verification.json   판정자 검증 결과
├── anchors.jsonl       두 계열 주석이 확정한 앵커. --anchors 가 읽는 모양
├── review-queue.jsonl  사람 큐. 두 계열 주석이 갈린 것·1·5 경계·불확실 표시·주입을 못 잡은 단위와 끝의 요약 줄
├── storage.json        결과 보관 영수증. 올린 키·객체 버전, 원격 보관을 안 했으면 그 사실
└── report-<기준선>.md  비교 보고서
```

### 재현 근거 (`manifest.json`)

재현 수준을 강제하지 않고, 보고서 재현 절이 아래를 근거로 싣는다. 데이터셋 지문이 달라도 실행을 막지 않는다.
다만 색인의 `content_sha` 를 그대로 믿지 않는다. 샘플에서 읽는 데이터셋은 띄우기 전 검사가 샘플 파일마다
바이트 sha256(`content_sha_of`)을 색인과 대조해, 다르거나 색인에 없는 케이스를 적어 막는다(exit 2).
store 색인의 `content_sha` 는 변환 전 원천(AMI XML·ontology 행·회의록 markdown)의 지문이라 store 파일로 다시
계산할 수 없다. 그래서 store 색인은 로더가 읽은 세션의 지문 `body_sha`(`body_sha_of`: 세션을 발화 `sequence` 순으로
둔 `model_dump(mode="json")` 의 RFC 8785 바이트 sha256)를 따로 들고, 띄우기 전 검사가 store 세션을 다시 읽어
대조한다. 어긋나거나, 색인에 `body_sha` 가 있는데 읽은 세션이 없으면 단위를 적어 막는다(exit 2). 색인에
`body_sha` 가 하나도 없으면 막지 않고 `dataset_body_check` 를 `unverified` 로 남긴다. 이관이 새로 쓰는 색인은
`body_sha` 를 싣고, 옛 색인은 `uv run python -m scripts.migrate_datasets body-sha --store <store 폴더>` 로 채운다.
단위가 세션이 아닌 색인(질의·발화 단위)은 채울 행이 없어 `unverified` 로 남는다.

| 필드 | 무엇 |
|---|---|
| `dataset_fingerprint` | 카드 이름·크기와 색인 행 `(case_id·session_id·unit_id 중 하나, content_sha)` 를 식별자 순으로 늘어놓은 JSON 의 sha256 (`benchmarks/datasets/fingerprint.py`). 색인에 `body_sha` 가 하나라도 있으면 판 2 로, JSON 에 `version: 2` 를 싣고 행을 `(식별자, content_sha, body_sha)` 로 센다 — 원천이 같아도 변환이 달라진 본문이 같은 지문을 갖지 않게 한다. `body_sha` 를 채운 데이터셋은 지문이 바뀌어 채우기 전 기준선과 나란히 놓이지 않는다 |
| `dataset_body_check` | 띄우기 전 검사가 읽은 본문을 무엇으로 대조했나. `sample_content_sha`·`store_body_sha`·`unverified`. 비었으면 필드가 생기기 전의 기록이다. 결과 보관은 `store_body_sha` 인 실행만 버킷에 이미 있는 스냅숏 키를 건너뛰고, 나머지는 스냅숏 파일을 전부 다시 올린다 |
| `case_content_shas` | 이번에 돈 케이스마다 색인의 `content_sha`. 색인에 없으면 `null` |
| `sample_split` | `name`(색인 `split` 열의 분할 이름)·`cases_sha`(돈 케이스 식별자 목록의 sha256)·`reason`. 분할 열이 없거나 여러 분할에 걸치면 `name` 이 `null` 이고 이유가 있다 |
| `prompt_hashes`·`prompt_sources` | 조건별 주입 프롬프트 지문과 원천(위 「조건별 프롬프트」) |
| `served` | 제품 호출 응답이 밝힌 실제 모델·provider. 요청한 값은 `call_sites` |
| `search_double` | 채팅 전사 검색 대역의 방식(`benchmarks/chat/runtime/search.py` 의 `SEARCH_DOUBLE`). 비면 질의와 무관하게 케이스의 고정 `search_hits` 를 주던 옛 대역이다. 실물 색인이면 `real-index-v1:<레인>` 이다. 보고서는 이 칸이 다르면 선언 밖 차이로 표시한다 |
| `search_index` | 실물 색인 회차의 조건별 임베딩 모델과 색인 지문(케이스 회의록의 해시 id 를 정렬한 목록의 sha256). 대역 회차는 비어 있다 |
| `cassette_keys` | 이 실행이 녹음·재생한 카세트 키(재생 못 한 키 제외). 결과 보관이 이 카세트만 올리고 받는다 |
| `judge_mode`·`judge_served` | 마지막 채점이 판정자를 녹음(`record`)했나 녹음에서 재생(`replay`)했나, 판정자 응답이 밝힌 실제 모델·provider |
| `claim_judge_model`·`claim_prompt_hashes` | 마지막 채점의 주장 판정자 모델과, 과제 프롬프트·무리별 관계 종류 설명(도메인 정의로 렌더한 것)의 sha256. `label` 은 파일이 아니라 그 실행의 lane 에서 렌더되는 템플릿(다른 lane 의 근거 범위 줄을 지운 것, `lane_prompt_texts`)으로 센다 — 한 lane 의 문장을 고쳐도 다른 lane 의 동결은 안 깨진다. 바뀌면 평가 버전이 다르다 |

`manifest.json`이 코드 커밋·프롬프트 해시·정책 해시·카세트 지문·데이터셋 출처·토큰·추정과 실비·
상한·조건별 모델 설정·제품 대응을 듭니다. 이것이 없으면 기록은 숫자 묶음일 뿐이고 두 실험을 나란히
놓을 때 무엇이 달랐는지 말할 수 없습니다.

**정책 해시는 배포 파일이 아니라 실제로 주입한 값을 셉니다.** 파일을 세면 값을 바꿔 넣고
돌린 실험이 배포와 같은 지문을 갖고, 그러면 조건이 다른 실험 둘이 기록에서 구분되지 않습니다.

**조건마다 덮어쓰기를 적용한 정책으로 돕니다.** 경로는 점으로 잇고(`live.context.effort`)
목록은 항목의 `key` 로 가립니다. 경로가 정책에 없거나 값이 검증을 못 넘으면 띄우기 전에 막습니다 —
정책 모델이 모르는 키를 조용히 버려서, 안 막으면 오타가 기준선과 같은 결과를 냅니다. 조건마다
실제로 주입한 정책의 지문이 기록의 `policy_hashes` 에 남습니다. 선언된 차이는 조건의 덮어쓰기를 배포 정책에 적용한 값과 실제 주입값이 같을 때만입니다. `correspondence` 가 "동작 같음"도
"선언된 차이"도 아닌 조건은 제품 동작으로 읽지 않습니다.

## 실시간 lane 은 배포 경로로만 잰다

실시간 lane 의 조건 비교는 `tests/replay/arms.py`(배포 `LiveDispatchService` 를 서버 자리 대역 위에서 그대로
돎)로만 한다. 레포 밖 하네스 `exp_run_hard.py` 는 고정 배치·필터 없음·자체 Jev 호출로 돌아 배포와 달랐고,
관계 후보 번호가 관계 사이에서 겹치는 결함까지 있어 09-28 관계 수치가 배포 경로의 값이 아니었다
(APP-600 worklog 2026-09-29). 조건은 `ARMS` 에 선언하고, 운영과 같은 조건은 `deploy-before`·`deploy-after` 다.

## 아직 없는 것

- 제품 cycle 루프(워터마크·재시도·apply 왕복)를 옮기는 실시간 adapter 와 `tests/replay/` 이동. 명제 누적은 근사 원장이 대신합니다
- 채팅 실물 색인 모드의 명제 색인, 검색 결과만 떼어 보는 채점
- 놓침률을 셀 참조 대응 판정, 도구 정확도·거절 오류율 계산
- 번복 위치 라벨(`meetings-retraction-cases-60`)을 읽는 데이터셋 로더. 없어서 `번복 전 문장으로 교체` 주입이 해당 없음입니다
- 실시간 배치의 참조 명제. 없어서 실시간 자리의 앵커 주석은 확정하지 않습니다
