# APP-595 인계 — Codex 가 이어서 진행

Claude 세션이 여기까지 구현·병합·검증했고, 남은 절차는 Codex 가 진행한다. 결정은 spec(`docs` 레포 `docs/app-595/merge-pro-34-and-evaluation` @ 0f2c5b4)과 `docs/issues/APP-595-merge-pro-34-and-evaluation/plan.md` 가 정본이고, 이 문서는 지금 상태와 남은 일만 적는다.

## 지금 상태

- 워크트리 `/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595`, 브랜치 `feat/app-595/merge-pro-34-and-evaluation`. 마지막 코드 병합은 `5817d5ae`(사람 검토 큐), 그 뒤 이 문서 커밋 하나. **push 안 함**(origin 대비 로컬 커밋 약 140개).
- 검사(`5817d5ae`): ruff·format·mypy·lint-imports(11 계약) 통과, benchmark 1476, 단위 2610(1 xfailed), replay 40, 통합·e2e 397(`TEST_POSTGRES_PORT=55441` 직렬). `pair` 는 이 병합 뒤 안 돌렸다.
- 1단계 착륙용 브랜치 `feat/app-595/merge-pro-34-into-dev` 는 0dc165d3 에서 멈춤(push 됨).
- 갈래 워크트리(`.worktrees/app-595-*` 16개, 브랜치 `wip/app-595/*`)는 모두 APP 브랜치에 merge 됐다. 지워도 된다(`git worktree remove` 뒤 `git branch -d`).

## 끝난 것(plan 단계)

| 단계 | 결과 |
|---|---|
| 1 | pro-34 → dev 병합 커밋, 채팅 대역 승인 지식 목, 계약 테스트(pro-34 docs ref 기준) |
| 벤치마크 데이터셋 | 합성 10종(실시간·회의 명제·회의 경계·승인 지식 홉·전역·격리·도구 연쇄·채팅 범위·프로젝트 요약·회의↔프로젝트 관계), 카드·색인·expect 독립 검증. store 색인 15개에 `body_sha` |
| 판정 프롬프트 | 과제 여섯 계약 마감·Codex 리뷰 4회·한국어 윤문(`judge-prompts-draft.md`, 리뷰 r1~r4, polish) |
| 6 | `benchmark` 마커(기본 실행 제외) |
| 7 | `benchmarks/settings.yml` 조정 값 이관 |
| 8 | CLI·결과 폴더·판정 루프 중복 정리 |
| 9·10 | 조건별 프롬프트 파일, manifest 재현 근거(데이터셋 지문 판 2·content_sha·body_sha 대조·served·judge_mode), 판정자 녹음 `grade --replay` |
| 11 | `benchmarks/storage/`, `storage check|upload|fetch`, 과금 전 점검, 자동 업로드, `storage.json` |
| 12 | 기준선 재사용 비교(`BaselineReference`, `report <후보>`) |
| 13 | 주장 판정(`grading/claims/`)과 규칙 층을 `grade`·발행에 연결. 자리별 선택 `grading/seats.py`, 판정 호출 경계 `grading/client.py`, 호출 전략 `cassette/calls.py`(`ModelCalls`), 기록 `rule-checks.jsonl`·`claims.jsonl`, 규칙 판정 어휘 `grading/rule_checks.py` |
| 14 | 회의 자리 셋·프로젝트 자리 둘·규칙 층 |
| 15(일부) | 실시간 원장(`benchmarks/live/ledger.py` 하나, `tests/replay` 는 어댑터) · expect 대조 |
| 16 | 판정자 검증 `grading/verification/`(주입 열하나를 실제 기록 모양에, 잡음 바닥·주입 반응·앵커 재현, 전체 상태 검증됨·부분 검증·미검증), 앵커 주석 두 모델, 사람 큐 `review-queue.jsonl`, 보고서 상태 표시 |
| 17 | `publish` 연구 보고서 발행 |
| 코드 스멜 | `review-code-smells-r1.md` 의 chat·meeting/project·core·report 정리와 후속(채팅 조립 한 벌 `build_chat_runner`, `CaseVerdict.reason`) |

## 남은 일(순서대로)

1. **3차 정리(순차)**
   - `benchmarks/cli.py`(코드 397줄)·`benchmarks/experiment/adapters.py`(307줄)를 명령별·workflow 별 모듈로 나누고 등록부만 남긴다. CLI 는 핸들러마다 예외 경계(없는 정의·깨진 `--notes` 가 traceback 대신 exit 2). `grading/run.py`(285줄)도 본다.
   - 판정 호출 조립 두 벌: `benchmarks/review/annotation.py` 의 주석 클라이언트 조립·구조화 출력 파싱이 `grading/client.py`·`grading/run.py` 의 `judging()` 과 같은 일을 한다. 한 경계로 합친다.
   - 이름 일괄: 남은 형용사·분사 메서드, 가져가는 곳 없는 `__all__`, `Loaded`·`execute.py` 같은 역할 명사 아닌 이름, lane 파일 이름 `checks`/`rules`·`case`/`cases` 통일, `grading/subjects.py` 에 남은 chat·live·analysis 판정 단위를 lane 폴더로, `tests/unit/benchmarks/experiment/test_baseline_reuse.py` 가 다른 테스트 모듈에서 도우미 import.
   - 기계 측정 다시: 파일 250·함수 30·폴더 8 초과는 쪼개거나 이유 한 줄.
2. **원장 규칙 근거 정리**
   - 판 올림(CREATE·AMEND·CORRECT·RETRACT·RESOLVE·REAFFIRM)과 낡은 판 거절은 PRO-34 서버 계약(`docs` `origin/docs/pro-34/specs:contracts/specs/openapi3-server.yml`)이 근거다.
   - 낳은 위치(`createdSequence`)·마지막 근거 위치(`lastEvidenceSequence`)·`aiSemanticRevisionCount`·한 실행의 같은 대상 거절은 계약·PRO-34 spec 문서에 정의가 없어 서버 코드가 근거다. 서버 pro-34 브랜치(`origin/pro-34/회의-결과-확정과-프로젝트-연결`)는 dev 에 병합되지 않았지만 해당 규칙 파일(Retract/Resolve/Reaffirm/Amend Operation, LedgerPlanContext, ProposalQueryDaoImpl)은 dev 와 같음을 확인했다.
   - 할 일: (a) `ledger.py` docstring·테스트 인용을 서버 `origin/dev` 에서 pro-34 브랜치로 고친다, (b) 네 규칙을 PRO-34 서버 계약 description 에 넣는 docs 변경은 사용자·서버 담당 확인 뒤에 한다.
3. **15단계 나머지**: 요약 손실 짝비교(과제 5) 연결 — 연결점은 주장 판정의 `_ClaimJudging.judge_row`. 누적 원장 → `MeetingInput` 다리.
4. **보고서가 뺄 지표를 실제로 빼기**: 부분 검증·미검증이면 `JUDGED_MEASURES`(`report/measures/quality.py`)를 나열만 하고 관측 표 판정에서는 빼지 않는다.
5. **18단계 문서**: `docs/design/experiments.md`·`docs/README.md`·`CLAUDE.md` 가 코드와 맞는지 한 번 대조.
6. **19단계 관문**: 아래 검사 전부 + 통합/e2e(`TEST_POSTGRES_PORT=55441`, 직렬) + `uv run pytest -m "pair and not eval"`(heymoa-ai:local 이미지 재빌드 필요). 그다음 피어 리뷰(Codex 작성분은 Claude 가 리뷰).
7. **착륙(사용자 확인 필요)**: docs main 에 `openapi3-ai.yml` 미러 → 1단계 merge-commit PR(dev) → 2단계 squash PR. push 여부도 사용자 확인.
8. **3단계 exp/*(과금, 사용자 승인·`max_usd`)**: `storage check` → 작은 record 스모크 → 기준선 실행·채점·판정자 검증 → 업로드 → `publish` → 사람 큐 → 사용자 검토. store 데이터셋 15개는 지문이 판 2 로 바뀌어 이전 기준선을 다시 떠야 한다. 스모크에서 볼 것:
   - 판정자 모델(gemini)이 주장 판정 도구 스키마(nullable enum·minItems)를 받는가.
   - 주석 모델 `openai/gpt-5.1-codex` 가 게이트웨이로 구조화 출력을 받는가(codex 이름은 Responses API 로 나가고 테스트 대역은 Chat Completions 만 받아 미확인).
   - 관계 종류 렌더 문장이 바뀌었으니 관계 판정 eval 을 한 번 돈다.

## 알려진 한계

- 질의·발화 단위 store 데이터셋 넷(elitr 둘·qmsum·meetings-retraction-cases-60)은 `body_sha` 대조가 안 된다(`dataset_body_check: unverified`).
- 실시간 원장은 서버 거절 검사 일부(인용 역할·위치·중복, 내용 길이, RESOLVE 답 개수·종류)를 다시 돌리지 않고 명제 id 가 해시다 — `ledger.approximate`, 끝 상태 판정은 `needs_judge`.
- 정보 손실(요약 손실)은 기준 요약이 있는 데이터셋(AMI)에서만 계산되고, 합성·한국어 데이터셋에는 참조가 없다.
- 주장 판정 예산 키가 판정자와 같고, 주석 호출도 원장에 판정자 역할로 적힌다(역할을 나누려면 `budget/ledger.py`).
- 채점이 중단되면 `claims.jsonl` 은 채워 넣지 않는다(다시 채점).
- 판정자 검증은 spec 의 셋(잡음 바닥·주입 반응·앵커 재현)뿐이다. 문구·산출 불변성과 분해 고정 검증은 없고, 잡음 바닥은 평균 차이라 등급이 서로 뒤바뀌면 0 으로 본다.
- 번복 주입은 해당 없음으로 남는다. `meetings-retraction-cases-60` 라벨을 읽는 로더가 없고, 사람 큐의 불확실도 번복 데이터셋 `ambiguous` 라벨이 아니라 주석 이유의 표시다.
- 주입이 바꾸지 않은 단위도 같은 줄 안이면 다시 불려 비용이 든다(비교에는 안 넣음).
- eval·과금 호출은 한 번도 돌리지 않았다.

## 지키는 것

- 규칙: `harness/v005-2026-08-19/rules/writing-code.md`(이름·배치·상수 대 설정·크기·공개면). 조정 값은 `benchmarks/settings.yml`, 코드에 기본값 없음.
- 검사:
  ```bash
  uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter
  uv run pytest -m "benchmark and not eval" -q -p no:cacheprovider
  DOCS_CONTRACT_REF=origin/docs/pro-34/specs uv run pytest tests/unit -q -n auto -p no:cacheprovider
  uv run pytest tests/replay -m "not eval" -q -p no:cacheprovider
  TEST_POSTGRES_PORT=55441 uv run pytest tests/integration tests/e2e -m "not eval" -q -p no:cacheprovider
  ```
  `-m` 에는 반드시 `not eval`(빠지면 과금 eval 이 돈다). 통합·e2e 는 `-n` 금지.
- 커밋: 경로 지정(`git add -A` 금지), 제목 한글 명사형, 본문 존댓말.
- 벤치마크는 `heymoa.infrastructure.container` 를 import 하지 않는다(`tests/unit/benchmarks/test_prompt_origin.py` 가드 — 컨테이너가 Langfuse 프롬프트 원천을 고른다). 공용 조립은 lane 옆 builder(`build_chat_runner`)나 application(`MeetingGeneration.from_policy`)에 둔다.
- `datasets/store` 본문·실제 회의 텍스트는 커밋하지 않는다. `toolCredentials` 는 LangGraph `context=` 로만, 자격 증명은 manifest·보고서·로그에 남기지 않는다.
- 결과 버킷 객체는 지울 수 없다. 실제 버킷에는 `storage check` 외 시험 업로드 금지. 과금 호출·push·PR·docs main 변경은 사용자 확인 뒤에만.
- zsh 에서 `$FILES` 는 단어로 안 나뉜다(경로를 직접 적거나 bash). `/tmp` 쿼터가 차면 Bash 가 조용해진다.
