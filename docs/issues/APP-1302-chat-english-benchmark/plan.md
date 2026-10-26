# 채팅 영어 벤치마크 — 구현 순서

- 이슈: [APP-1302](https://linear.app/minswon/issue/APP-1302) — 부모 [APP-1297](https://linear.app/minswon/issue/APP-1297)
- spec: docs `origin/docs/app-1297/english-benchmark:projects/PRO-66-웹-국제화/spec/APP-1297/APP-1302/spec.md` @ `04fb4dc`
- 프로젝트 브랜치: `pro-66/웹-국제화` ← `dev`
- APP 브랜치: `feat/app-1302/chat-english-benchmark` ← `feat/app-1300/live-english-benchmark`
- 병합: 이 브랜치 → `feat/app-1297/english-benchmark` 는 squash(PR 없음, `merge-worktree.sh`). 부모가 하위 셋을 다 받은 뒤 `pro-66/웹-국제화` 로 squash, 그다음 `dev` 로 PR(rebase). 합치기 전에 최신 부모로 rebase 하고 검증을 다시 돈다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

**base 가 부모가 아니라 APP-1300 인 까닭.** 번역 도구(`python -m benchmarks translate`), 샘플 데이터셋 업로드
(`storage upload-dataset`), 모델 입력 문구 통로(`policies/phrases/<언어>.yml`)가 APP-1300 브랜치에만 있고 부모로
아직 합쳐지지 않았다. 부모로 합칠 때는 APP-1300 이 먼저 들어간 뒤 그 위로 rebase 한다.

코드 단계(1~6)와 데이터 단계(7~8), 사람 결정 뒤 단계(9~)로 나뉜다. 코드 단계는 각각 커밋 하나이고 단위
테스트로 닫힌다.

```mermaid
flowchart LR
    subgraph 코드
      C1[1 번역 도구<br/>채팅 케이스] 
      C2[2 검색 대역<br/>lexical-word-v1]
      C3[3 규칙 층<br/>영어 부재 표현]
      C4[4 도구·스키마 설명<br/>bind 자리 치환] --> C5[5 근거 렌더 문구] --> C6[6 맥락 문구]
    end
    subgraph 데이터
      D7[7 번역 셋 241<br/>tr-v1]
      D8[8 부재 표현 짝 검증<br/>40 · 40]
    end
    subgraph 사람 결정 뒤
      H9[9 새 튜닝 셋·QMSum 보류 셋<br/>크기 결정 뒤]
      H10[10 영어 지시문 번역<br/>0-5 끝까지 확인]
      H11[11 기준선 → 개선 → 확정]
    end
    C1 --> D7
    C3 & D7 --> D8
    C4 & C5 & C6 & D7 --> H10
    H9 --> H10 --> H11
```

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 서버 계약을 건드리지 않는다. 운영 경로가 바뀌는 곳은 도구를 모델에 묶는 세 자리(`orchestrator/model.py`·`providers/nodes/model.py`·`explorers/model.py`)와 렌더·맥락 문구뿐이고, 한국어 실행의 모델 입력은 바이트 단위로 같다. 영어를 고르는 운영 경로는 없다(APP-1298). 도구 이름·인자 이름은 바꾸지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 합본 `chat-agent-pool-201` 은 원천 8개로 가는 심볼릭 링크 201개다(골든 11·실행 48·범위 26·지식 hop 24·격리 20·개요 24·긴 회의 24·도구 사슬 24). 보류 셋은 40케이스·80파일(본문+`expect/`). 원천 본문 크기는 짧은 원천 여섯이 합쳐 약 0.7MB, 긴 회의 24가 1.7MB, 보류 40이 3.6MB 다. 케이스 안 한글 칸은 전사·명제·`must_mention`·`turns.user`·`must_not_match`·`tool_args` 값까지 퍼져 있고 한글 키는 없다. 도구 설명·인자 설명·스키마 설명의 한글 문자열은 `infrastructure/tools/**` 와 `agent/chatbot/**` 에 수백 개다(파일별 수는 4단계 목록이 정본) |
| 경계 | 영향받는 호출자·테스트 더블을 모두 확인했나 | **번역 도구는 실시간 케이스 모양에 묶여 있다**: `_spoken` 이 `case["utterances"]` 를 읽고 지시문이 실시간 칸만 설명한다. 그대로 채팅 셋에 돌리면 모든 케이스가 실패한다(1단계). 긴 회의·보류 셋은 케이스 하나가 한글 수만 자라 한 호출에 싣지 못한다. 검색 대역은 `FakeSearch` 하나이고 `run.py`·`workflows/chat.py` 가 만든다. 실행 문맥(`RunContext`)에 언어가 없다. 규칙 층은 `load_rule_layer` 를 `grading/run.py`·`commands/grade.py` 가 부르고 둘 다 manifest 언어를 갖고 있다. `ChatOpenAI.bind_tools` 는 OpenAI 모양 dict 를 그대로 통과시킨다(`convert_to_openai_tool` 의 `type: function` 분기) |
| 되돌리기 | 복구 비용은 얼마인가 | 코드 단계는 커밋 revert 로 끝난다. 번역 셋은 `samples/` 에 커밋하는 새 이름이라 원본을 고치지 않는다. S3 업로드는 지울 수 없지만 번역 버전(`tr-v1`)과 지문이 달라 섞이지 않는다. 운영 영향은 3단계 `prompts/en/chat.yml` 뿐이고 운영은 아직 영어를 고르지 않는다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 셋 다 아직이다. 튜닝 셋 크기는 0-5 다섯 케이스 실행의 생성 비용을, 보류 셋 크기는 QMSum 근거 구간이 케이스 형식에 들어가는 수를, 채택 기준은 기준선을 본 뒤 정한다. 9·11단계에서 멈추고 묻는다. **spec 0-1 정정이 docs 에 아직 없다**: 실시간 spec 처럼(`04fb4dc`) 「모듈 옆 문구 표」를 부모의 문구 통로로 바꾸는 한 문단이다. 이 계획은 정정된 방식으로 쓴다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `benchmarks/datasets/translation/{case,dataset}.py`, `commands/translate.py` | 실시간 케이스(`utterances`) 전용, 케이스 하나를 한 호출로 | 기대 문구 등장 검사가 케이스의 근거 문자열 전부를 본다. 한글 칸을 줄 단위로 쪼개 같은 줄은 한 번만 옮기고, 묶음 상한을 넘으면 여러 호출로 나눈다. 옮긴 `must_not_match` 가 정규식으로 안 읽히면 다시 번역한다. 지시문을 `--prompt` 로 고른다 |
| `benchmarks/datasets/translation/prompts/translate-chat.md` | (신규) | 채팅 케이스 칸 설명. 실시간 `translate.md` 는 지문이 카드에 남아 있어 고치지 않는다 |
| `benchmarks/chat/runtime/search.py`, `workflows/port.py`·`chat.py`, `experiment/runner.py` | 한글 2·3글자 조각 하나 | 언어별 찾는 법 둘(`lexical-ngram-v1`·`lexical-word-v1`)을 `Language` 로 고르고 manifest `search_double` 에 그 이름을 남긴다. `RunContext` 에 언어 |
| `benchmarks/chat/answers.py`, `grading/seats.py` | 한국어 부재 표현, 대소문자 구분 금지어 | 언어별 부재 표현 표, 영어 금지어는 대소문자 무시. `load_rule_layer` 가 언어를 받는다 |
| `infrastructure/agent/chatbot/tool_texts.py` | (신규) | 모델에 묶을 도구를 OpenAI 모양으로 바꾸고 `description` 을 키(`chat/tool/<이름>`·`chat/tool/<이름>/<스키마 경로>`)로 갈아 끼운다. 그 언어에 키가 하나도 없으면(한국어) 도구를 그대로 넘긴다 |
| `benchmarks/languages/calls.py` | 채팅 문구 이름 없음 | `chat_tool_texts` 가 채팅이 묶을 수 있는 도구 전부(카탈로그·보고·계획·핸드오프)의 키와 한국어 본문을 낸다. 번역 대상 목록이자 preflight 대조 이름이다. 도구 선언 모듈을 모두 import 해야 해서 `tool_texts.py` 에 두면 탐색 agent 와 순환한다 |
| `ToolDeps`, 묶는 세 자리 | 도구를 그대로 `bind_tools` | 문구 묶음을 받아 위 함수를 지난 뒤 묶는다 |
| `infrastructure/rendering/{notes,project_knowledge,proposals,plan,transcripts}.py` | 모듈 상수·f-string 에 한국어 | 모델이 읽는 문구를 `ChatPhrases`(실시간 `LivePhrases` 와 같은 모양)로 받는다. 한국어는 `phrases/ko.yml` 로 옮기고 렌더 결과는 바이트 동일 |
| `agent/chatbot/context/{history,situation,sources}.py`, `retrievers/turn_map.py` | 한국어 머리·안내 | 같은 `ChatPhrases` |
| `benchmarks/languages/calls.py`(이어서) | | `called_phrases(CHAT)` 가 도구 문구와 `ko.yml` 의 `chat/` 키를 낸다. 영어 실행은 하나라도 빠지면 preflight exit 2 |
| `datasets/{cards,index,samples}/*-en*` | (없음) | 번역 셋 원천 8 + 합본 링크 + 보류 40 |

**배치 결정.** 도구 설명은 도구 선언 옆에 한국어로 남기고 묶는 자리에서 바꿔 끼운다. 도구 수백 개의 설명을
yml 로 옮기면 선언을 읽는 사람이 설명을 못 보고, 실행 쪽 pydantic 검증까지 언어별로 갈라야 한다. 모델이 읽는
것은 묶인 스키마뿐이라 거기서만 바꾸면 실행·검증은 그대로다. 렌더·맥락 문구는 수십 개이고 f-string 안에 끼어
있어 실시간 축과 같이 한국어를 `ko.yml` 로 옮긴다.

## 순서

### 1. 번역 도구의 채팅 케이스 지원

- 바꾸는 것: 위 표 첫 줄. 줄 단위 중복 제거(검색 결과와 전사의 같은 줄이 같은 번역을 받게), 묶음 상한, 정규식 검사, `--prompt`
- 검증: `uv run pytest -m "benchmark and not eval" tests/unit/benchmarks/datasets -n 4`. 가짜 두 계열로 채팅 케이스가 끝까지 번역되는지, 같은 줄이 한 번만 물리는지, 깨진 정규식이 다시 번역되는지, 실시간 케이스 동작이 그대로인지
- 되돌리기: revert 하나

### 2. 검색 대역 `lexical-word-v1`

- 바꾸는 것: 영어는 낱말 단위 겹침(소문자화, 끝 `s`·`es`·`ed`·`ing` 정도의 어간 정리, 짧은 기능어 제외). 한국어는 지금 그대로
- 검증: `uv run pytest -m "benchmark and not eval" -k "search or runner" -n 4`. 영어 질의가 부분 문자열(`plan` 이 `planet`)에 맞지 않음, 굴절형이 맞음, 한국어 점수가 바뀌지 않음, manifest 이름이 언어를 따름
- 되돌리기: revert 하나

### 3. 규칙 층 영어 부재 표현

- 바꾸는 것: `answers.py` 언어별 표(영어: `no mention`·`not discussed`·`couldn't find`·`there is no record`·`wasn't decided` 등), 영어만 대소문자 무시, `load_rule_layer(…, language)`
- 검증: `uv run pytest -m "benchmark and not eval" -k "answers or rule_layer" -n 4`. 한국어 기존 테스트가 그대로 통과
- 되돌리기: revert 하나

### 4. 도구·출력 스키마 설명의 언어 통로

- 바꾸는 것: `tool_texts.py`, 세 묶는 자리, `called_phrases(CHAT)`
- 검증: `uv run pytest tests/unit -m "not eval and not integration and not e2e and not benchmark" -k "tool_texts or catalog or explorer or provider or orchestrator" -n 4`. 한국어면 묶이는 도구가 같은 객체, 영어 키를 주면 그 자리 `description` 만 바뀌고 이름·인자·`required` 는 같음, 키 하나가 빠진 영어 묶음은 preflight 가 막음
- 되돌리기: revert 하나

### 5. 근거 렌더 문구

- 바꾸는 것: `ChatPhrases` 와 렌더 다섯 모듈. 「이 질문의 범위」처럼 루브릭 gate 가 기대는 문자열도 여기서 읽는다
- 검증: 렌더 모듈 단위 테스트 전부와, 한국어 렌더가 바뀌기 전과 바이트 동일한지 단언하는 테스트
- 되돌리기: revert 하나

### 6. 맥락 문구

- 바꾸는 것: `context/*`·`turn_map.py`
- 검증: 5와 같은 방식
- 되돌리기: revert 하나

### 7. 번역 셋 241

- 하는 것: 원천 8개를 각각 옮기고(`<원천>-en`), 합본 `chat-agent-pool-201-en` 을 같은 심볼릭 링크로 만든다. 보류 셋은 `synthetic-holdout-cases-40-en`. 사람 검토로 빠진 케이스는 셋에 넣지 않고 `translation-review/` 에 남긴다
- 산출: `-en` 카드 10개(원천 8·합본·보류)와 본문. 실행은 무거워 `flock ~/heymoa-experiments/heavy.lock` 로 차례를 지킨다

### 8. 부재 표현 짝 검증

- 하는 것: 번역 보류 셋 40턴에 맞는 답·틀린 답을 하나씩 손으로 써서 `check_answers` 가 모두 가르는지 본다(한국어 보류 셋과 같은 방법). 못 가르면 표를 고치고 `rules` 로 다시 판정한다

### 9. 새 튜닝 셋과 QMSum 보류 셋 — 사람 결정 뒤

- spec 열린 질문 1·2(크기)가 정해져야 시작한다. 두 계열 기대값 생성 지시문은 판정 프롬프트와 같은 절차(외부 자료 → 초안 → 피어 리뷰 → 윤문)로 확정한다

### 10. 영어 지시문 번역과 끝까지 확인(0-5)

- 지시문 키와 4~6단계 키를 sol 초안 → Claude 대조·윤문으로 `en.yml`·정의 폴더 `prompts/` 에 채운 뒤, 케이스 다섯으로 `run`(record) → `grade` → `rules` → `report` 를 돌리고 `requests` 에 한국어가 남지 않았는지 본다
- **도구 결과 문구는 아직 한국어다.** spec 표가 「도구 설명」만 적어 4~6단계는 설명·렌더·맥락까지 옮겼다. 도구가 결과에 붙이는 실패·안내 문장(`tools/heymoa/{reads,writes}.py` 의 `FAILURES`, `tools/notes.py`·`transcripts.py`·`proposals.py` 의 실패 상수, `catalog.TRUNCATED` 등)은 모델이 읽는데 남아 있다. 이 단계의 `requests` 확인에서 드러나므로 같은 통로(`ToolDeps.phrases`)로 옮긴다

### 11. 기준선 → 개선 → 확정

- 상위 spec 5 의 절차. 채택 기준은 기준선을 본 뒤 사용자가 정한다

## 마지막 관문

6단계 뒤와 부모 브랜치로 합치기 직전에 검증 전문을 돈다. 이 브랜치는 PR 을 열지 않으므로 CI 가 돌지 않는다.
그래서 이 관문이 부모로 가기 전의 유일한 관문이다. 그 뒤 피어 리뷰 한 번과 `uv run pytest -m "benchmark and not eval"`
을 함께 본다. 기계를 다른 실행과 같이 쓰므로 `flock ~/heymoa-experiments/heavy.lock` 안에서 돈다.

## 안 하는 것

- 사용자에게 보이는 채팅 문구(실패·진행 줄·도구 카드·승인 카드): APP-1298
- pytest 게이트(`tests/evaluation/chatbot/`)의 「건」 규칙, 웹 검색 카세트 영어판, 외부 도구 실제 호출: spec 범위 밖
- 실시간 `translate.md` 수정: 실시간 번역 셋 카드가 그 지문을 들고 있다
