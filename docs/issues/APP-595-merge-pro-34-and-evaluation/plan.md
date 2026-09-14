# pro-34 병합과 LLM 판단 평가 체계 — 구현 순서

- 이슈: [APP-595](https://linear.app/minswon/issue/APP-595)
- spec: docs `docs/app-595/merge-pro-34-and-evaluation:projects/PRO-34-회의-결과-확정과-프로젝트-연결/spec/APP-595/spec.md` @ `0f2c5b4`
- 프로젝트 브랜치: `pro-34/meeting-results-project-links` ← `dev`
- APP 브랜치: `feat/app-595/merge-pro-34-and-evaluation` ← `pro-34/meeting-results-project-links`
- 병합: **1단계는 사용자 결정으로 규칙의 예외다.** APP 브랜치 → `dev` PR 을 merge commit 으로 내린다(`dev` 를 merge 한 이력을 살려야 `pro-34` 의 APP 별 squash 커밋이 `dev` 에 그대로 남는다). 병합 뒤 `pro-34` 를 `dev` 로 fast-forward 해 브랜치를 남긴다. **2단계**는 같은 APP 브랜치를 `dev` 위로 rebase 한 뒤 APP → `dev` PR 을 squash 로 내린다(`MOA_ISSUE_MERGE`). 두 PR 모두 `MOA_VERIFY` 전문과 짝 검사를 통과한 뒤다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## 사용자 요구사항과 최종 목표

**최종 목표: 사용자가 평가 결과를 직접 확인하고 검토할 수 있는 상태까지 구현·실행·테스트한다.** 과금이 드는 실행도 순차로 허용받았다(실험 정의의 `max_usd` 안에서).

| 무리 | 요구사항 |
|---|---|
| 코드 | 레포 규칙(`harness/current/rules/writing-code.md`)에 맞게 구현·정리한다. 관련 코드의 중복·문제는 이슈를 만들지 않고 함께 고친다. 공통화·표준화·모듈화·분리를 최대한 한다. 이름은 규칙의 이름 절을 따른다 |
| 설정 | 조정 가능한 값은 yml 설정으로 커스텀할 수 있게 하고, 코드 상수는 최소화한다. 기계마다 다른 값은 `.env` 환경변수로 받고 README 에 적는다 |
| 평가 | LLM 판단 지표를 둔다: 정보 손실(전체 전사 요약 대비), 관계 타당성, 환각. LLM-as-a-Judge 와 정량 지표로 루브릭을 보강하고 다른 벤치마크를 더한다. 과금 벤치마크는 운영 흐름에 맞춘 객관적 모듈·루브릭이다. AI 로직만 잰다(전사·녹음 품질은 대상 아님). 데이터셋은 라이선스로 거르지 않는다 |
| 판정 프롬프트 | LLM-as-a-Judge 프롬프트(등급·주장 분해·주장 라벨·짝비교·앵커 주석)는 **외부 자료로 프롬프트 엔지니어링 핵심을 확인하고, Codex 피어 리뷰와 한국어 윤문을 거친 뒤에** 확정한다. 초안만으로 실행 코드에 넣지 않는다 |
| 데이터셋 확장 | 데이터셋은 단일 케이스 → 작은 표본 → 벤치마크 규모로 점진적으로 넓혀 실험하고 확정한다. lane 마다 데이터셋 선정을 검토해 근거와 함께 남긴다. **벤치마크할 수 있는 데이터셋을 실패 케이스별로 최대한 많이 만든다** — lane 마다 재려는 실패 유형(번복·화자 미상·잡담 섞임·다중 안건·언급만 된 사람·기한 표현 등)을 목록으로 두고, 유형마다 보유 데이터에서 잘라낸 케이스와 합성 케이스(프롬프트를 쓴 쪽이 아닌 Codex 의뢰)를 채운다 |
| 사람 검토 | 사람이 검토할 수 있되 검토 영역은 최소화한다(모델 두 계열의 불일치·경계 사례만) |
| 프롬프트 | Langfuse 가 아니라 레포 프롬프트로 돈다. 조건마다 프롬프트를 커스텀 조정해 평가를 비교한다 |
| 실험 운영 | 벤치마크 실행은 연구·보고서용 `exp/*` 브랜치의 일이고 이슈 PR 의 짝 검사·리뷰에 기본 포함하지 않는다. 비교는 `dev`↔`exp`·`exp`↔`exp` 브랜치 사이에서 하고 대조군은 다시 돌리지 않고 재사용해 보고서를 쓴다. 보고서는 별도 squash 머지로 dev 에 들어간다 |
| 재현·보고서 | 실험은 재현 가능해야 한다. 재현 커버리지를 모두 강제하지는 않지만 보고서에 관련 근거가 담긴다. 보고서는 `docs/reports/` 에 타임스탬프가 붙은 연구 자료로 출력·결과물·평가 지표·실험군을 담는다 |
| 결과 보관 | 결과 데이터는 AWS S3 에 SSO 로 접근해 저장한다. 버킷은 terraform 없이 직접 만들고(완료), 클라이언트가 직접 접근한다. 접근 권한·클라이언트 설정·`.env` 적재·로그인 세션 확인 절차를 검증한 뒤 구현한다. 실험 데이터는 가능한 한 영구 보존한다. AI lane 별로 쌓이고 기록되는 구조다 |
| 병합 | `pro-34` → `dev` 는 merge commit, `pro-34` 브랜치는 남긴다 |

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 새 계약 변경은 없다. docs `contracts/README.md` owner 표에서 `openapi3-ai.yml` 이 heymoa-ai 수기 계약임을 확인했다. `dev` 에서 `tests/unit/presentation/test_contract.py` 두 검사가 PRO-34 스키마 미구현으로 실패하는 것을 확인했고, 병합 결과에서 다시 돌려 갈리는 자리를 판정한다(1단계 3) |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 충돌 7건은 `pro-34` 에 `origin/dev` 모의 병합으로 확인. 데이터셋 표는 이 기계 `datasets/store/` parquet 을 pyarrow 로 읽어 확인. 결과 버킷 설정은 aws CLI 로 만든 뒤 `get-bucket-versioning`·`get-public-access-block`·`get-bucket-encryption`·`get-bucket-policy-status` 와 삭제 거부 시험으로 확인. spec 이 값을 적지 않은 것(`max_usd`·구간·큐 상한)은 설정 yml 기본값을 두고 스모크·첫 기준선에서 정한다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 지워진 분석기를 쓰는 곳: `benchmarks/assembly.py`·`benchmarks/experiment/adapters.py`·`tests/unit/benchmarks/test_assembly.py`·`tests/evaluation/conftest.py`. 구형 분석 결과 모양에 기대는 곳: `benchmarks/grading/{run,subjects,verification}.py`·`benchmarks/report/metrics.py`·`benchmarks/experiment/examples/analysis-*.yaml`·`tests/unit/benchmarks/experiment/test_{definition,execute}.py`·`scripts/register_datasets.py`. `hits()` 호출자: `agent/chatbot/context/retrievers/corrective.py`·`tools/transcripts.py`. 채팅 대역: `benchmarks/chat/{run,doubles,case}.py`. 마이그레이션은 없다(벤치마크는 DB 를 안 쓴다). import-linter 계약 셋(`pyproject.toml` benchmarks)은 그대로 둔다 |
| 되돌리기 | 복구 비용은 얼마인가 | 1단계는 merge commit revert 한 번. 2단계는 squash 커밋 revert 한 번. **결과 버킷의 객체는 정책상 지울 수 없다** — 단위 테스트는 S3 대역만 쓰고, 실제 업로드는 과금 스모크(3단계)부터 한다. `.env` 는 로컬 파일이다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 버킷 적용·SCP: aws CLI 로 생성 성공(해결). 프로필 이름: `.env` `BENCHMARK_AWS_PROFILE`(해결). 스냅숏 단위: 데이터셋 폴더 전체를 데이터셋 지문 키로(여기서 정함). 픽스처 여섯: `tests/fixtures/meeting_analysis/smoke/` 의 고정 명제로 회의 분석 스모크 카드를 둔다(여기서 정함). 남은 것 — `max_usd`(스모크 뒤), 주장 라벨 판정자 모델(설정 기본은 현 판정자, 앵커 재현으로 확인), 해석 구간(첫 기준선 뒤), 번복 라벨 분포·provider 필드(해당 단계에서 확인), AIHub 본문(사용자) |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| 충돌 7건 (spec 「두 브랜치가 갈렸다」) | `dev`·`pro-34` 가 각자 고침 | 1단계 1 의 해소 규칙대로 합침 |
| `benchmarks/assembly.py`·`benchmarks/experiment/adapters.py` | 구형 분석기 조립·분석 자리 | 구형 분석 자리를 걷어내고, 2단계에서 회의 분석 자리들로 대체 |
| `benchmarks/chat/{run,doubles,case}.py` | 승인 지식·그래프 의존 없음 | `ToolDeps` 에 knowledge·graph, 대역에 `_workspace_notes`·승인 지식 응답, `EVAL_NOTE_ID` 는 `case.py` 한 곳 |
| `src/heymoa/infrastructure/rendering/transcripts.py` | 두 쪽이 다르게 고친 `hits()` | 번호표 `hits(found, references)` + `_one_line` |
| `pyproject.toml`·`tests/conftest.py` | 벤치마크 단위 테스트가 기본 실행에 들어감 | `benchmark` 마커 자동 부여, `addopts` 에서 제외 |
| `benchmarks/settings.yml`·`benchmarks/settings.py` | (신규) | 조정 값의 정본 yml 과 그것을 읽는 설정 모델. 기계별 값은 `BenchmarkEnv`(`.env`) |
| `benchmarks/cli.py` | 명령 넷, `main` 56줄, 인자·예산 조립 중복 | 명령마다 `_add_*`, 판정자 공통 인자·예산 조립 한 곳, 새 명령(`storage`·`publish`) |
| `benchmarks/experiment/recording.py` | 결과 폴더 파일 이름이 네 모듈에 문자열로 흩어짐 | `ExperimentFolder` 가 파일 경로를 한 곳에서 준다 |
| `benchmarks/experiment/definition.py` | 조정 상수·조건 둘 이상만 비교 | 설정에서 하한, 조건별 프롬프트 파일, 기준선 결과 참조 |
| `benchmarks/experiment/{execute,manifest,preflight}.py` | 프롬프트 원천·데이터셋 지문 없음 | 프롬프트 원천 검사·기록, 케이스 `content_sha`·데이터셋 지문, 보관 점검, 끝난 뒤 업로드 |
| `benchmarks/storage/` | (신규) | lane 별 키 배치(`layout.py`), SSO 세션·버킷 점검(`session.py`), boto3 결과 저장소(`s3.py`) |
| `benchmarks/grading/` | 등급만, 판정자 녹음 없음, 파일 두 개가 250줄 선 근처 | 주장 라벨 판정, 채점 녹음, 주입 추가, `verification.py` 를 앵커·주입·잡음 바닥으로 분리 |
| `benchmarks/report/` | 등급 기반 지표, 자리 같은 두 폴더 비교 | 주장 지표·관계 지표, 기준선 참조 비교·선언 밖 차이, `metrics.py` 분리 |
| `benchmarks/publish/` | (신규) | `docs/reports/<lane>/<시각>-<실험>/` 발행, 본문 예시 차단, 재현 절 |
| `benchmarks/review/` | (신규) | 두 계열 주석 모델 앵커 초안과 사람 큐 |
| `benchmarks/grading/rubrics/*.yaml` | 셋이 `executed: false`, `project-change` 가 사라진 `UpdateOutput` 기준 | 실행 자리로, pro-34 `MeetingProjectRelation`·`TaskChange` 기준으로 고침, 요약 문장 루브릭 추가 |
| `datasets/cards/` | 회의 분석 명제 픽스처 카드 없음 | 고정 명제 픽스처 카드 |
| `.env.example`·`README.md`·`CLAUDE.md`·`docs/design/experiments.md`·`docs/README.md`·`harness/current/rules/docs-layout.md`·`docs/llmops/eval.md`·`docs/design/agent-graphs.md` | 병합 전 설명 | 환경변수·보관·발행·exp 규칙·lane 구조 |

배치 판단: `benchmarks/` 는 제품 레이어 밖의 실험 패키지라 레이어 폴더를 따르지 않고 기능 폴더(`experiment`·`grading`·`report`)를 유지한다. 새 폴더는 같은 개념의 파일이 셋일 때만 만든다(`storage`·`publish`·`review`). 벤치마크는 제품 import-linter 계약(`benchmarks` 는 `tests` 를 모른다)을 지킨다.

## 순서

### 1단계 — 병합 (`dev` 착륙 1)

#### 1. 계획 문서

- 바꾸는 것: 이 파일
- 검증: `git log --oneline -1`
- 되돌리기: 이 커밋 revert

#### 2. `dev` 병합과 충돌 해소

- 바꾸는 것: `git merge origin/dev`. 해소 규칙 — `benchmarks/chat/case.py`(dev 이동 + pro-34 `EVAL_NOTE_ID`), `scripts/register_datasets.py`(dev 경로 + pro-34 analysis-golden 삭제), `rendering/transcripts.py`(pro-34 시그니처 + `_one_line`), `tests/evaluation/README.md`(두 쪽 설명 합침), `tests/evaluation/chatbot/harness.py`(dev 삭제 수용, 추가분은 3 에서 옮김), `tests/evaluation/chatbot/rules.py`(dev import + 두 `rule_search_hit` 중 도구 요약 건수 판정 유지), `tests/evaluation/conftest.py`(dev import + pro-34 분석기 fixture 삭제). 구형 분석 자리(`AnalysisAdapter`·`Subjects.analyzer`·분석 채점·주입·지표·예시 정의·그 테스트)를 걷어내고 보고서에 "실행 안 함" 사유를 둔다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest tests/unit -q`
- 되돌리기: merge commit revert

#### 3. 채팅 벤치마크 의존 이식과 계약 대조

- 바꾸는 것: `benchmarks/chat/run.py` `ToolDeps` 에 knowledge·graph(넘겨받은 정책 사용), `doubles.py` 에 `_workspace_notes` 와 승인 지식·그래프 응답, `EVAL_NOTE_ID` 한 곳. 계약 테스트 두 파일을 돌려 갈리는 자리를 판정해 고친다
- 검증: `uv run pytest tests/unit/benchmarks/chat tests/unit/presentation/test_contract.py tests/unit/application/live/test_contract.py -q`
- 되돌리기: 커밋 revert

#### 4. 병합으로 낡은 레포 문서

- 바꾸는 것: `docs/README.md`, `docs/design/agent-graphs.md`, `docs/llmops/eval.md`, `docs/design/experiments.md`(분석 자리 사유)
- 검증: 문서 링크 경로를 `ls` 로 확인
- 되돌리기: 커밋 revert

#### 5. 1단계 관문과 착륙

- 바꾸는 것: 없음(검증·PR)
- 검증: `MOA_VERIFY` 전문 + `uv run ruff format --check .` + `uv run pytest -m "pair and not eval"`(`heymoa-app:local` 이미지)
- 되돌리기: PR 을 닫는다

### 2단계 — 평가 코드 (`dev` 착륙 2)

#### 6. 벤치마크 테스트를 기본 실행에서 분리

- 바꾸는 것: `tests/conftest.py` 가 `tests/unit/benchmarks` 에 `benchmark` 마커, `pyproject.toml` 마커 선언·`addopts` 제외
- 검증: `uv run pytest --collect-only -q | grep -c benchmarks`(0) · `uv run pytest -m "benchmark and not eval" -q`
- 되돌리기: 커밋 revert

#### 7. 설정 yml 과 상수 정리

- 바꾸는 것: `benchmarks/settings.yml`·`settings.py`(판정자 모델·제한 시간, 표본 하한, 판정자 검증 문턱, 실시간 배치·맥락 줄 수, 채팅 승인 상한, 기본 경로, 단가 스냅숏). 상수를 설정 참조로 바꾸고 CLI 에 `--settings`. 지금 쓰는 곳이 있는 값만 옮긴다 — 보관 키 접두사와 `BenchmarkEnv`(`BENCHMARK_AWS_PROFILE`·`BENCHMARK_AWS_REGION`·`BENCHMARK_RESULTS_BUCKET`)는 11단계, 주석 모델·사람 큐 경계·상한은 16단계가 더한다. 기본 구간(`INITIAL_BANDS`)은 커밋된 구간 파일 이름이고 정의 검증이 그 이름과 비교하므로 상수로 둔다. 실시간 배치 줄 수는 제품 정책에 같은 뜻의 값이 없어(제품은 시간·토큰 문턱으로 자르고 `max_batch_lines` 는 출력 스키마 상한) 설정에 둔다
- 검증: `uv run pytest -m "benchmark and not eval" tests/unit/benchmarks -q` + 설정의 모르는 키 거절 테스트
- 되돌리기: 커밋 revert

#### 8. CLI·결과 폴더·판정 루프 중복 정리

- 바꾸는 것: `cli.py` 명령별 조립 함수·판정자 공통 인자·예산 조립 한 곳, 결과 폴더 파일 경로를 `ExperimentFolder` 로, `Row`·`Gateway` 별칭 한 곳, `_grade_rows` 루프 하나, 쓰지 않는 `__all__` 정리, 형용사·분사 메서드 이름 정리
- 검증: `uv run pytest -m "benchmark and not eval" -q && uv run mypy`
- 되돌리기: 커밋 revert

#### 9. 프롬프트 원천과 조건별 프롬프트 파일

- 바꾸는 것: `Condition.prompts`(이름 → 정의 옆 파일), 띄우기 전 검사가 Langfuse 원천 거절, manifest 프롬프트 원천
- 검증: 두 조건 다른 파일 → 조건별 해시가 다름, Langfuse 원천 → exit 2 테스트
- 되돌리기: 커밋 revert

#### 10. 재현 근거

- 바꾸는 것: manifest 에 케이스 `content_sha`·데이터셋 지문·판정자 녹음 여부·응답 모델·provider, 채점 판정자 호출 녹음, 판정자 검증 잡음 바닥은 녹음 우회
- 검증: 재채점이 녹음에서 같은 등급을 내는 단위 테스트
- 되돌리기: 커밋 revert

#### 11. 결과 보관

- 바꾸는 것: `benchmarks/storage/`(lane 별 키, SSO 세션·버킷 점검, boto3 저장소, 업로드·받기), `BenchmarkEnv`(`BENCHMARK_AWS_PROFILE`·`BENCHMARK_AWS_REGION`·`BENCHMARK_RESULTS_BUCKET`)와 `.env.example` 의 같은 세 키(`tests/unit/infrastructure/config/test_settings.py` 가 읽는 곳 없는 키를 막으므로 읽는 쪽과 함께 넣고 그 테스트의 키 목록에 등록), CLI `storage check|upload|fetch`, 실행·채점·검증·발행 끝의 자동 업로드, 띄우기 전 보관 점검
- 검증: S3 대역 왕복 테스트, 세션 만료 → exit 2 테스트, 자격 증명 비노출 테스트. 실제 버킷에는 `storage check` 만(쓰기 없음)
- 되돌리기: 커밋 revert

#### 12. 브랜치 사이 비교와 기준선 재사용

- 바꾸는 것: 정의의 기준선 결과 참조, 비교 실험 한 조건 허용, 보고서의 데이터셋 지문 대조·선언 밖 차이
- 검증: 기준선 조건을 부르지 않고 보고서가 나오는 테스트, 지문 다른 두 결과 거절 테스트
- 되돌리기: 커밋 revert

#### 13. 주장 단위 판정과 LLM 판단 지표

- 바꾸는 것: 주장 분해·라벨 판정자(한국어 프롬프트, 설정의 모델), 정보 손실·환각·관계 지표, `metrics.py` 분리
- 검증: 녹음 픽스처로 지표 계산 테스트, 셀 수 없는 지표 결측 행 테스트
- 되돌리기: 커밋 revert

#### 14. 회의 분석 자리들

- 바꾸는 것: 고정 명제 픽스처 카드, RELATIONS·EVALUATION·SUMMARY 자리(`MeetingGeneration` 이 쓰는 생성기와 순수 선별 함수를 운영과 같은 순서로), 회의 → 프로젝트 관계 판정 자리(`synthetic-meeting-project-relation-cases-26`, 후보는 케이스 고정), 프로젝트 개념 요약 자리(`POST /project-analyses` 의 생성기, `synthetic-project-summary-cases-24`), 루브릭 셋 실행과 `project-change` 갱신, 요약 문장 루브릭, 규칙 층(관계 종류 `accepts`·인용 범위·revision, 각 데이터셋 `expect/` 대조)
- 검증: 카세트 재생으로 자리 테스트
- 되돌리기: 커밋 revert

#### 15. 실시간 명제 누적과 요약 손실 비교

- 바꾸는 것: 실시간 자리가 적용 결과를 메모리 원장에 쌓아 다음 스냅숏에 싣고(적용 규칙은 heymoa-server 에만 있어 근사이며 그 사실을 보고서 한계에 적는다), 그 원장으로 회의 분석 입력을 만든다. 요약 손실 비교(기준 요약 주장 대 명제 요약)
- 검증: 합성 결과 폴더로 손실률·원인 분해 테스트
- 되돌리기: 커밋 revert

#### 16. 실패 주입 추가와 앵커·사람 큐

- 바꾸는 것: 주입 일곱(spec), 두 계열 주석 모델 앵커 초안, 불일치·경계·`ambiguous` 만 담는 사람 큐, `verification.py` 분리
- 검증: 큐 선별 테스트, 주입 적용 테스트
- 되돌리기: 커밋 revert

#### 17. 연구 보고서 발행

- 바꾸는 것: `publish` 명령, `docs/reports/<lane>/<시각>-<실험>/`, 본문 예시 차단, 재현 절, 모델 초안 해석 표시
- 검증: 같은 결과 폴더 → 같은 바이트, 재배포 불가 본문 차단 테스트
- 되돌리기: 커밋 revert

#### 18. 문서와 환경변수

- 바꾸는 것: `.env.example`·`README.md` 환경변수 절, `CLAUDE.md` exp 규칙, `docs/design/experiments.md`(보관·세션 확인 절차·발행·lane), `docs/README.md`, `harness/current/rules/docs-layout.md`
- 검증: 문서 경로 확인
- 되돌리기: 커밋 revert

#### 19. 2단계 관문과 착륙

- 검증: `MOA_VERIFY` 전문 + `uv run ruff format --check .` + `uv run pytest -m "benchmark and not eval"` + 짝 검사
- 되돌리기: PR 을 닫는다

### 3단계 — 실행과 검토 준비 (`exp/*`, 이슈 완료 기준 아님)

#### 20. 스모크와 기준선

- 바꾸는 것: `exp/*` 브랜치에서 `storage check` → `max_cases` 작은 `record` 스모크(과금, `max_usd`) → 회의당 실비로 `max_usd` 확정 → 기준선 실행·채점·판정자 검증 → 버킷 업로드
- 검증: 종료 코드, 버킷 lane 색인 객체 존재
- 되돌리기: 결과는 지우지 않는다(영구 보존)

#### 21. 사용자 검토 지점

- 바꾸는 것: 보고서 발행, 사람 큐 파일, 검토 요청
- 검증: `docs/reports/<lane>/…/report.md` 가 열리고 사람 큐에 불일치 건만 있음

## 마지막 관문

1단계와 2단계 PR 직전에 각각 한 번, `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 전문과 `uv run ruff format --check .`, `uv run pytest -m "pair and not eval"` 를 돈다. 2단계는 `uv run pytest -m "benchmark and not eval"` 도 돈다. 이 레포는 PR 을 쓰지만 CI 가 pytest 를 돌리지 않으므로(`.github/workflows` 는 이미지·배포뿐) 이 관문이 사실상 유일한 테스트 관문이다.

## 안 하는 것

- PRO-48 검색·위임 실험(E1·E2·E5)
- 전사·화자 분리·음성 품질 평가
- heymoa-infra terraform 적용(사용자가 terraform 대신 aws CLI 직접 생성을 택했다. 로컬 브랜치 `feat/benchmarks-results-bucket` 은 쓰지 않는다)
- heymoa-server·heymoa-web 변경
- 제품 레이어의 폴더 재배치
