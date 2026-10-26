# APP-1302 리뷰 기록

## 판정 자원 피어 리뷰 (Codex)

대상은 영어 채팅 턴 루브릭 `benchmarks/grading/resources/en/rubrics/chat-turn.yaml` 과 채팅 판정 단위 머리의
언어 선택(`benchmarks/chat/subjects.py`, `judge_text.py` 의 `ChatSubjectText`, `{ko,en}/judge.yaml` 의 `chat_subject`)이다.
한국어 원문 `ko/rubrics/chat-turn.yaml` 을 브리프에 나란히 실었다. 작성 Claude, 리뷰 `codex review`(추론 강도 medium).

| 회차 | 기준 → 대상 | 범위 | 결과 |
|---|---|---|---|
| 1 | `184937f4d` → `8f4683739` | 위 파일과 원문, 문장마다 대조하라고 지시 | P1·P2 0건. 등급·gate·missing 의 뜻 차이 없음, 범위 절 이름이 영어 모델 입력(`# Scope of this question`)과 같음, 한국어 렌더가 옛 코드와 48개 입력 조합에서 같음 |

주장 판정 영어 지시문(분해·라벨·포함)과 영어 회의 요약 루브릭은 APP-1301 커밋(`9908443f9`·`d53ed2dcd`)을 그대로
가져왔다. 그 리뷰는 APP-1301 의 review.md 에 있다.

## 영어에 맞춘 조정

뜻을 바꾸지 않고 영어에 맞춘 곳이다.

- 3등급의 「담당·기한·수치·대상·출처 회의 중 하나」를 「One of the owner, deadline, figure, target, or source meeting」로,
  나열을 문장 앞으로 옮겼다
- gate 의 예시 「이전에는」「바뀌기 전」을 “previously”, “before it changed” 로, 「…」 따옴표를 “…” 로 옮겼다
- gate 가 가리키는 범위 절 이름 「이 질문의 범위」를 영어 모델 입력의 절 제목과 같은 “Scope of this question” 으로 옮겼다
- `current=false`·`stale=true`·`notes_read` 는 근거와 도구에 찍히는 값이라 그대로 두었다
- 판정 단위 머리는 `## Earlier questions and answers`·`## Evidence the model received`·`## Tools called and their arguments`·
  `Question`·`Answer`·`Ended waiting for approval`·`none` 이다. 한국어 머리는 judge.yaml 로 옮겼을 뿐 바이트가 같다

## 번역 기준선 (10·11단계)

자동 보고서는 [`docs/reports/chat/20261025T135625Z-en-chat-base-1`](../../reports/chat/20261025T135625Z-en-chat-base-1/report.md)다.
학생은 OpenRouter `gpt-6-luna`(운영 정책), 판정자는 Codex `gpt-6-sol`(구독, 검증 안 함), 합본 `chat-agent-pool-en-201`, 검색 대역
`lexical-word-v1` 이다. 실비는 5건 비용 측정을 더해 $1.23 이다.

| 규칙 층 | 1회차 | 2회차 | 한국어 기록(10-01) |
|---|---|---|---|
| 정답 회수율 | 0.521 | 0.516 | 0.820 |
| 거짓 부재율 | 0.410 | 0.410 | 0.104 |
| 거짓 존재율 | 0.056 | 0.056 | 0.111 |

**이 기준선은 영어 지시문의 품질을 재지 못한다.** APP-1160 이 채팅 조회를 `/internal/v2/…/query/*` 로 옮겼는데 채팅 서버 대역이
그 경로 대부분(`knowledge`·`knowledge-relations`·`agendas`·`proposals`·`transcript`·`meetings`)을 몰라 조회 실패로 돌아간다.
승인 지식 셋(hop 2/26·격리 5/18·개요 10/25)이 그 자리이고, 1회차 222턴 중 53턴이 조회 실패를 말했다. 한국어 기록은 v1 조회 코드·
실물 색인·gemini 판정자라 조건이 다르다. 두 회차 회수율 차이는 0.005(턴 17개가 뒤집힘)다. 2회차 판정자 채점은 AWS SSO 만료로 멈췄다.

답을 읽고 고친 것: 영어 부재 표현 표가 곧은 아포스트로피만 알아 `couldn’t` 를 부재로 못 셌다(거짓 존재 29/36 → 2/36, `4ba4642ca`).

## 대역 수정 뒤 재실행 (10-26)

고친 것: 채팅 서버 대역의 v2 조회 열한 경로(`bf541c6c2`), 기대값 결함 넷(`b021dc984`), 판정 단위의 진행 줄 제외(`c0d5bf758`),
기대 문구 대조의 굽은 아포스트로피(`937e04589`). 같은 코드(`c0d5bf758`)로 영어 두 회차와 한국어 한 회차를 돌렸다. 한국어는
검색 대역이 `lexical-ngram-v1` 이고 영어는 `lexical-word-v1` 이다. 실비는 세 회차 $1.89, 채팅 축 전체 $3.12 다.
자동 보고서: [`20261026T035031Z-en-chat-base-4`](../../reports/chat/20261026T035031Z-en-chat-base-4/report.md)(3회차 대비 4회차),
[`20261026T050546Z-ko-chat-base-1`](../../reports/chat/20261026T050546Z-ko-chat-base-1/report.md).

| 합본 201, 규칙 층 | 영어 3회차 | 영어 4회차 | 영어 평균 | 한국어 |
|---|---|---|---|---|
| 정답 회수율 | 0.641 | 0.673 | 0.657 | 0.714 |
| 거짓 부재율 | 0.220 | 0.191 | 0.206 | 0.208 |
| 거짓 존재율 | 0.139 | 0.111 | 0.125 | 0.083 |
| 판정자 등급 5 / 222 | 190 | 188 | — | 198 |
| 주장 헛것률(30케이스 표본) | 0.055 | 0.044 | — | 0.078 |

대역을 고치자 영어 회수율이 0.52 에서 0.66 으로, 거짓 부재가 0.41 에서 0.21 로 움직였다. 판정 단위에서 진행 줄을 빼자 등급 5 가
50 에서 190 안팎이 됐다. 진행 줄을 뺀 판정 단위는 영어 222턴 중 32턴, 한국어 222턴 중 33턴이 옛 렌더와 바이트가 같고, 나머지는
앞의 진행 줄만 빠졌다(다른 변화 0).

**영어와 한국어의 회수율 차이 5.7%p 중 지시문 탓으로 볼 몫은 없다고 보고 개선 후보를 돌리지 않았다.** 영어가 두 회차 모두 틀리고
한국어가 맞힌 턴은 20개, 거꾸로는 13개다. 20개를 하나씩 읽으면 11개는 맞는 사실을 다른 영어 표기로 쓴 기대값 문자열 문제다
(「two weeks」·「2, 4, and 8 seconds」·「no approved decisions」·「replaced」·「signed」·「7-day」 등, 정규식 대소문자 무시로
「A」가 소문자 a 에 맞는 `parallel-two-notes-targets`). 9개는 도구 쪽이다(회의 사이 연결·프로젝트 회의 목록이 대역에서 비어 있음,
관계 종류를 소문자 `replaces` 로 넘김, 검색 대역이 줄을 못 찾음, GitHub 대역 미등록 요청). 숫자를 글자로 쓴 놓침은 회차마다 2턴이다.
`chat.yml` 키 하나로 고칠 원인이 20~30턴 규모로 모이지 않아 작은 표본 후보도 세우지 않았다. 영어 번역 지시문을 첫 영어 지시문으로 둔다.
