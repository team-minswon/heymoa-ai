# 영어 벤치마크 부모 기반 — 구현 순서

- 이슈: [APP-1297](https://linear.app/minswon/issue/APP-1297)
- spec: docs `origin/docs/app-1297/english-benchmark:projects/PRO-66-웹-국제화/spec/APP-1297/spec.md` @ `3d767fc`
- 프로젝트 브랜치: `pro-66/웹-국제화` ← `dev`
- APP 브랜치: `feat/app-1297/english-benchmark` ← `pro-66/웹-국제화`
- 하위 APP 브랜치: APP-1300·1301·1302 는 `feat/app-1297/english-benchmark` 에서 갈라진다
- 병합: 하위 APP → 이 브랜치는 squash(PR 없음, `merge-worktree.sh`). 이 브랜치 → `pro-66/웹-국제화` 는 squash(PR 없음). `pro-66/웹-국제화` → `dev` 는 PR 을 열고 rebase. 각 단계 전 최신 base 로 rebase 하고 검증을 다시 돈다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

이 문서는 부모 브랜치가 직접 하는 일(spec 「하위 APP 브랜치로 가기 전 첫 변경」 넷)과,
하위 셋을 받아 프로젝트 브랜치로 올리기까지의 순서를 정한다. 축별 0~3단계의 순서는
하위 이슈의 plan 이 따로 갖는다.

```mermaid
flowchart LR
    S1["1 프롬프트 파일 분할<br/>ko 만, 바이트 동일"] --> S2["2 실험기의 언어 묶음<br/>지시문·판정 자원·preflight"]
    S2 --> S3["3 모델 입력 문구 통로<br/>phrases/ko.yml"]
    S2 --> S4["4 run 의 구독 학생"]
    S3 --> C["하위 APP 착수<br/>1300 → 1301, 1302"]
    S4 --> C
    C --> M["하위 셋 squash 수령"]
    M --> G["마지막 관문 → pro-66"]
```

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. `openapi3-ai.yml`(docs `origin/main @ 21fafb6`)에 언어 필드가 없고, 이 이슈는 요청 모양을 바꾸지 않는다. server 의 `users.language`(`ko`·`en`)는 사용자 API 에만 있다. 요청에 싣는 일은 APP-1299, 고르는 일은 APP-1298 이다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 키 32개는 dev `eb009a5bb` 의 `infrastructure/policies/prompts.yml` 최상위 키를 세어 맞췄다(채팅 19 · 실시간 4 · 요약 4 · 분석 5). spec 이 읽은 dev 는 `6bc99ae22` 이고 그 뒤 APP-1322·1358 이 `agenda/settle`·`live/relate_inline` 본문을 바꿨다. 분할은 본문을 옮기기만 하므로 설계에는 영향이 없다. 바이트 대조의 기준은 **분할 직전 base 의 `prompts.yml`** 이다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | spec 의 목록 여섯 곳에 더해 `infra/policies/pair.yml`(`policies.prompts: prompts.yml`)과 `.env.example` 주석이 파일 이름을 직접 적는다. `pair.yml` 을 안 고치면 짝 검사가 기동에서 실패한다. `prompt_fallbacks` 를 읽는 곳은 src 5 · benchmarks 13 · tests 40여 개다. 이 이름을 한국어 묶음으로 남겨 두면 그 읽는 곳은 바뀌지 않는다(아래 「건드리는 것」). DB 마이그레이션은 없다. `CodexRegistry` 는 지금 모든 자리에 같은 추론 강도를 쓴다. spec 은 학생을 「운영 정책의 추론 강도」로 돌리라 하므로 4단계에서 자리마다 강도를 받게 고친다 |
| 되돌리기 | 복구 비용은 얼마인가 | 1~4단계는 코드만 바뀌고 커밋 하나 revert 로 돌아간다. 1단계 뒤 배포가 나가도 DB 버전 지문이 같아 `activate_prompts` 가 새 버전을 만들지 않는다. 되돌릴 수 없는 것은 하위 이슈의 S3 업로드뿐이고 이 브랜치의 단계에는 없다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 둘 다 아직 열려 있지만 이 문서의 1~4단계를 막지 않는다. 영어 문장 품질 지표는 기준선 보고서를 본 뒤, 유료 예산과 승인 주체는 하위 이슈의 기준선 정의를 쓸 때 정한다고 spec 이 시점을 정해 두었다. 그 시점에 사용자에게 묻는다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/domain/value_objects/language.py` | (신규) | `Language` StrEnum(`ko`·`en`). 기술이 없어도 참인 어휘라 domain 이다 |
| `src/heymoa/infrastructure/policies/prompts.yml` | 키 32개 한 파일 | 지운다 |
| `src/heymoa/infrastructure/policies/prompts/ko/{live,summary,chat,analysis}.yml` | (신규) | spec 설계 1의 표대로 키를 나눈다. 본문은 그대로 옮긴다 |
| `src/heymoa/infrastructure/policies/loading.py` | `PolicyFiles.prompts` 가 파일 하나, `Policies.prompt_fallbacks` 가 묶음 하나 | `prompts` 가 폴더를 가리킨다. `load_policies(path, language=Language.KO)` 가 그 언어 폴더의 `*.yml` 을 합쳐 `prompt_fallbacks` 에 채운다. 한 언어 안의 키 중복은 읽을 때 `ValueError`. 언어 폴더가 없으면 빈 묶음이다(`prompts/en/` 은 하위 이슈가 첫 파일을 넣기 전까지 없다). `prompt_fallbacks` 는 필드 그대로라 읽는 곳 60여 개와 실험 덮어쓰기(`apply_overrides` 의 `prompt_fallbacks.<이름>`, `dataclasses.replace`)가 바뀌지 않는다 |
| `src/heymoa/infrastructure/policies/heymoa.yml`, `infra/policies/pair.yml` | `prompts: prompts.yml` | `prompts: prompts` |
| `scripts/activate_prompts.py`, `.github/workflows/deploy.yml` 주석, `.env.example` 주석 | `prompts.yml` 을 적는다 | 한국어 묶음(`prompt_fallbacks`)을 등록한다는 말로 고친다. 동작은 같다. 언어별 활성 버전은 APP-1298 이다 |
| `tests/unit/infrastructure/config/test_policies.py`, `tests/unit/infrastructure/policies/test_manifest.py`, `tests/e2e/pair/test_prompt_versions.py`, `tests/evaluation/chatbot/deployed.py` | 파일 이름이나 한 파일 구조를 가정한다 | 폴더 구조로 고친다 |
| `benchmarks/experiment/definition.py` | 언어가 없다 | `Experiment.language: Language = Language.KO`. 실험기에서 언어를 정하는 곳은 이 속성 하나다 |
| `benchmarks/languages/` | (신규) | 언어 묶음(`LanguagePack`)과 `load_language_pack(language)`. 묶음은 **모델이 읽는 글만** 든다: 생성 지시문(`load_policies(language=)` 의 `prompt_fallbacks`), 모델 입력 문구(`phrases`), 판정 자원(판정 지시 머리·루브릭·주장 판정 지시문·판정 출력 대응표), 한국어 문체 검사 적용 여부. 로그·지표 이름·보고서 문구는 언어와 무관하게 그대로 둔다. 셋째 언어는 폴더를 더하고 `Language` 값 하나를 더하는 것으로 끝난다 |
| `benchmarks/assembly.py`, `benchmarks/experiment/workflows/*.py`, `benchmarks/meeting_links/classify.py` | `StaticPrompts(policy.prompt_fallbacks)` | 묶음을 받아 `StaticPrompts(pack.prompts)` 를 세운다. 언어 값을 직접 보지 않는다. 조건별 `prompts:` 주입은 그 묶음 위에 덮는다 |
| `benchmarks/experiment/adapters.py` (`ADAPTERS`), `workflows/port.py` | 실행기 목록과 실행기 포트 | 실행기마다 자기가 `resolve` 하는 프롬프트 이름과 쓰는 루브릭을 선언한다. preflight 가 이것으로 「실행이 실제로 부르는 자원」을 안다 |
| `benchmarks/experiment/preflight.py` | 조건 파일의 이름을 한국어 묶음과 대조 | 실행기가 선언한 자원이 묶음에 없으면 막는다(exit 2). 생성 지시문과 판정 자원을 같은 규칙 하나로 본다 |
| `benchmarks/experiment/manifest.py`, `runner.py` | 지문은 한국어 묶음 기준 | manifest 에 `language` 를 적고, `prompt_hashes`·`prompt_sources` 를 묶음 기준으로 낸다 |
| `benchmarks/grading/resources/<언어>/` | 한국어 루브릭이 `grading/rubrics/`, 판정자 지시 문장과 라벨이 `judge.py`·`codex.py` 상수에 있다 | 등급 판정자(모든 축이 같이 쓰는 층)의 루브릭을 `ko/rubrics/` 로 옮기고, 지시 문장과 라벨을 `ko/judge.yaml` 로 뺀다. 영어는 같은 모양의 `en/judge.yaml` 이다. 영어 루브릭은 그것을 쓰는 하위 이슈가 넣는다(`live-batch.yaml` → 1300, `meeting-summary.yaml` → 1301, `chat-turn.yaml` → 1302). **주장 판정 층(`claims/*`, 1301)과 채팅 검증 층(`verification/*`, 1302)의 한국어는 각 하위 이슈가 같은 통로로 옮긴다** — 그 축만 쓰는 층이다. spec 은 `grading/en/` 이라 적었지만 언어를 대칭으로 두려고 자리를 바꾼다 |
| `benchmarks/grading/run.py`, `models/judge.py`, `models/codex.py`, `models/rubric.py`, `models/judge_text.py`(신규), `report/comparison/compare.py` | 자원을 모듈 경로 상수(`RUBRICS`)와 코드 문자열로 읽는다 | 실행 정의의 `language` 로 만든 `LanguagePack` 에서 루브릭·`JudgeText` 를 읽는다. 라벨이 내부 값과 같으면(한국어) 판정자 스키마는 `Judgment` 그대로라 녹음 키가 안 바뀐다. 영어 판정 출력은 `JudgeText.to_judgment` 가 같은 내부 enum 값으로 옮긴다. 영어 실행의 `korean_s1`·`korean_s2` 는 지시에서 묻지 않아 비어(`None`) 남고, 보고서가 이 칸을 세지 않아 0건이 되지 않는다 |
| `src/heymoa/infrastructure/policies/phrases/<언어>.yml`, `loading.py` | 모델 입력 문구가 렌더 코드에 한국어 문자열로 박혀 있다 | 모델이 읽는 고정 문구(입력 머리 등)를 언어별 `phrases/<언어>.yml` 로 빼고 `Policies.phrases` 로 읽는다. 지시문 폴더(`prompts/`)에 두지 않는 것은 그 폴더가 DB 프롬프트 버전으로 등록되기 때문이다. 첫 사용처는 실시간 안건과 회의 뒤 확정이 함께 쓰는 `agents/agendas/model_io.py` 의 렌더(`전사:`·`요약:`·`앞서 정한 안건:`·`(완료)`·`(없음)`)다. 축마다 남은 문구는 하위 이슈가 같은 통로로 옮긴다 |
| `benchmarks/meeting_links/codex.py`, `benchmarks/experiment/runner.py` | `CodexRegistry` 는 회의 간 연결 실험만 쓰고 추론 강도가 하나다 | `run` 이 정의의 학생 경로로 `CodexRegistry` 를 고를 수 있게 한다. 자리(spec)마다 운영 정책의 추론 강도를 쓴다 |

`Policies` 에 언어별 묶음 필드를 더하지 않고 「언어 하나를 골라 읽은 정책」을 만드는 것이 이 표의
유일한 배치 판단이다. 묶음 필드를 더하면 실험 덮어쓰기가 고치는 `prompt_fallbacks` 와 갈라져 같은
본문이 두 벌이 된다. 이름 정리는 운영이 언어별 묶음을 읽게 되는 APP-1298 에서 한다.

## 순서

### 1. 한국어 프롬프트의 언어별·축별 파일 분할

- 바꾸는 것: `Language`, `prompts/ko/*.yml` 네 파일, `loading.py`, 두 manifest, 위 표의 `prompts.yml` 을 적는 곳과 테스트
- 검증:
  - `git show <base>:src/heymoa/infrastructure/policies/prompts.yml` 을 읽은 dict 와 `load_policies().prompt_fallbacks` 가 같다(키 집합과 본문 바이트). 단위 테스트 하나로 남기지 않고 이 단계에서 한 번 돌린다 — base 가 지나가면 대조할 원본이 없다
  - 키 중복·빈 언어 폴더 단위 테스트
  - `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -m "not eval and not integration and not e2e and not benchmark"`
  - `uv run pytest -m "pair and not eval"` — `heymoa-app:local` 이미지가 있어야 한다. 없으면 실패로 보고 통과로 치지 않는다. `ai-prompts` 가 새 manifest 로 등록하고 `test_prompt_versions` 가 같은 버전을 확인한다
- 되돌리기: 이 커밋 revert. DB 에는 같은 지문만 등록되므로 남는 것이 없다

### 2. 실험기의 언어 묶음

- 바꾸는 것: `benchmarks/languages/`, `definition.py`, `assembly.py`, 실행기들, `ADAPTERS` 의 자원 선언, `preflight.py`, `manifest.py`, `runner.py`, `grading/resources/` 로 옮긴 한국어 자원과 그것을 읽는 곳
- 검증:
  - 언어를 안 적은 정의의 manifest `prompt_hashes` 가 1단계 뒤와 같다(기존 `tests/unit/benchmarks/` 통과)
  - 한국어 실행 폴더를 다시 `grade` 해서 판정 요청 본문이 이 단계 전과 바이트로 같다
  - `language: en` 정의에서 실행기가 선언한 생성 지시문·루브릭이 묶음에 없으면 preflight 가 exit 2 로 멈춘다. 이 단계에서는 영어 파일이 없으므로 모든 영어 실행이 여기서 멈춰야 정상이다
  - 영어 판정 출력 표본(태그·게이트 답·주장 답)이 대응표를 거쳐 같은 내부 값이 된다
  - `uv run pytest -m "benchmark and not eval"`
- 되돌리기: 이 커밋 revert

### 3. 모델 입력 문구의 언어 통로

- 바꾸는 것: `phrases/ko.yml`, `loading.py` 의 `Policies.phrases`, `agents/agendas/model_io.py` 렌더와 그 조립(`infrastructure/container/`)
- 검증:
  - 같은 확정 요청의 렌더 결과가 이 단계 전과 바이트로 같다(`tests/unit/infrastructure/agent/agendas/test_settler.py` 의 렌더 테스트 통과)
  - 언어 묶음의 `phrases` 가 실험기의 안건 확정 렌더까지 닿는다(단위 테스트)
  - `uv run pytest -m "not eval and not integration and not e2e and not benchmark"`
- 되돌리기: 이 커밋 revert

### 4. run 의 구독 학생 경로

- 바꾸는 것: `codex.py`, `runner.py`, 정의의 학생 경로 필드
- 검증:
  - 자리별 추론 강도가 `CodexRegistry` 로 전달되는 단위 테스트
  - 한국어 `live` 정의를 구독 학생으로 회의 하나 끝까지 돌려 기록·manifest 가 생기고 게이트웨이 비용이 0 인지 본다
  - 회의 간 연결 실험의 기존 호출(`meeting_links`)이 같은 결과를 내는 단위 테스트 통과
- 되돌리기: 이 커밋 revert

### 5. 하위 이슈 착수와 수령

- 4단계까지 push 한 뒤 APP-1300 을 이 브랜치에서 착수한다. APP-1301 의 0단계는 APP-1300 의 데이터셋 업로드 뒤에 시작한다(spec 설계 7). APP-1302 는 바로 시작할 수 있다
- 하위 이슈가 끝날 때마다 하위 워크트리에서 `merge-worktree.sh` 로 이 브랜치에 squash 한다. 수령마다 `uv run pytest -m "benchmark and not eval"` 와 1단계의 단위 검사를 다시 돈다
- 하위 이슈의 정확도 개선(2단계)은 명제 품질(내용 단위 핵심 회수율·틀린 명제 비율)과 종합 지표를 함께 보고 지시문을 고친다. 지표 정의와 채택 기준은 하위 spec 이 갖는다
- 세 축의 `prompts/en/<축>.yml` 이 들어오면 「언어를 고르지 않은 실행이 지금과 같다」를 한국어 replay 로 한 번 더 확인한다

## 마지막 관문

하위 셋을 다 받은 뒤, `pro-66/웹-국제화` 로 squash 하기 직전에 최신 base 로 rebase 하고
전문을 한 번 돈다.

```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

같은 자리에서 `uv run ruff format --check .` 와 `uv run pytest -m "pair and not eval"` 도 돈다.
레지스트리 검증 줄에는 둘이 없지만 이 레포의 CLAUDE.md 가 PR 전 필수로 정한 검사다.
`pro-66/웹-국제화` → `dev` PR 에서 CI 가 한 번 더 돈다.

## 안 하는 것

- 운영 `DbPrompts` 의 언어별 활성 버전, 요청 언어로 고르기, 영어 키가 없을 때의 운영 물러서기: APP-1298
- server 가 요청에 언어를 싣기: APP-1299
- `prompt_fallbacks` 이름 정리: APP-1298 에서 운영 경로와 함께
- 실시간 안건·관계(`agenda/settle` 실시간, `live/agenda_close`, `live/relate_inline`)의 영어 지시문과 측정 경로: spec 범위 밖. `exp/live-link` 의 `benchmarks/live_agenda/` 를 옮기는 일부터라 필요해지면 이슈를 연다
- `prompts/ko/analysis.yml` 의 영어 파일
