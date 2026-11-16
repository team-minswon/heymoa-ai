# APP-1632 heymoa-ai 전면 리팩토링

목표는 셋이다. 내부 `#` 주석을 지우고(docstring은 둔다), 읽기 쉽게 모듈화하고, lane마다 반복되는 모양을 표준화한다. 파일 하나씩 검토하며 [진행표](progress.md)에 체크하고, 전부 ✅가 될 때까지 계속한다.

백로그는 2026-11-16 lane별 감사 5건(읽기 전용)을 합친 것이다. **버그는 감사가 보고한 주장이고 아직 재확인하지 않았다.** 착수 전에 한 건씩 코드로 확인한다.

## 진행 방식

```mermaid
flowchart LR
    R[APP-1633 규칙 개정<br/>dev로 먼저] --> S1[S1 실행기 표준]
    S1 --> L[lane별 자식 이슈<br/>파일 검토 · 주석 제거 · 분할]
    L --> F[S10 폴더 재배치<br/>맨 마지막]
    B[버그 B1~B12<br/>별도 이슈 · dev로] -.병행.-> L
```

- 자식 이슈 하나 = PR 하나. PR은 `refactor/app-1632/heymoa-ai-refactor`로 올린다
- PR마다 손댄 파일을 진행표에서 🔶 → ✅로 바꾼다. 파일 검토 기준: `#` 주석 0(도구 지시문 제외), 쪼개는 선, 기준선 다섯, 이름 표, 공개면
- 동작이 바뀌는 것(버그, 계약)은 이 브랜치에 섞지 않는다

## 0. 규칙

- [ ] APP-1633 `#` 주석 금지·docstring 유지 규칙 — 브랜치 `docs/app-1633/harness-no-comments`, PR 대기

## 1. 버그 (동작 변경, 리팩토링과 별도 PR)

| # | lane | 위치 | 증상 |
|---|---|---|---|
| B1 | 공용 | `persistence/search/proposal_index_dao.py:462-485` | 임베딩 402(잔액)·404·UNKNOWN을 입력 거절로 보고 대상을 영구 ABANDONED |
| B2 | 채팅 | `agent/chatbot/builder.py:194` | 탐색 agent catalog에 phrases 누락 → EN에서 잘림 안내가 한국어 |
| B3 | 채팅 | `tools/heymoa/writes.py:182-195` | 쓰기 결과 줄 대상 이름 정규화 누락(제어·방향 글자) |
| B4 | 채팅 | `turn_run_service.py:337` | 턴 시간 초과가 `INTERNAL` 코드로 나감 |
| B5 | 공용 | `presentation/exception_handlers.py:214-219` | 422 제거가 마지막 operation에만 적용(들여쓰기) |
| B6 | 공용 | `application/identifiers/ordinals.py:85` | `isdigit` → `int("²")` ValueError, `None` 약속 위반 |
| B7 | 재연결 | `agent/analysis/note_reconnection.py:74-83` | refusal 판정 누락 → 거절이 파싱 실패로 |
| B8 | 재연결 | `application/services/note_reconnection.py:46` | 입력 검증 실패가 예외 → 20회 재수신 뒤 DLQ |
| B9 | 실시간 | `live_dispatch_service.py:489-499` | `select_batch` ValueError 전부를 BLOCKED_CONTRACT로 → 정책 오류로 lane 전부 정지 |
| B10 | 실시간 | `live_link/link_service.py:130,213-220` | 담당 놓기 shield에 마감 없음 → DB 정지 시 종료 안 끝남 |
| B11 | 실시간 | `reports.py` / `live_dispatch_service.py:459` | 회수 경로 지표 `delivery`가 none |
| B12 | 회의 | `meeting_generation_service.py:373-375` | 안건 요약 관측 예외가 성공한 SUMMARY를 실패로 바꿈 |

## 2. 표준 (여러 lane에 반복 → 하나로 정하고 따르게)

| # | 표준 | 반복된 자리 |
|---|---|---|
| S1 | **실행기**: 비동기 서비스는 `run`·`stop_intake`·`drain`, 실행기 하나가 같은 순서로 띄우고 멈춤. 자원은 `AsyncExitStack` | `main.py`·`container()`·lifespan·`TurnRunService`·큐 소비자 2종·live 워커·sweep |
| S2 | **실패 분류 한 벌**: 재시도 가능 판정, 실패 봉투 `error.code` 추출, 실패 코드 enum, 사용자 문구 표 | `llm/failures` vs DAO vs `meeting.py`, 408/429 두 벌, `error_code` 4~5벌, 회의 실패 코드 문자열, 채팅 문구 하드코딩 |
| S3 | **큐 payload 해석은 어댑터** | `scope_deletion`, `note_deletion`, `note_reconnection` |
| S4 | **반복 실패 로그 접기 한 벌, lane 의존 없이** | 실시간 5벌, `repeated_failures`가 live 예외에 의존 |
| S5 | **use case는 결과 값, 관측은 어댑터** | 회의 실행·생성 서비스, 실시간 `DispatchTimings` |
| S6 | **경계 타입은 우리 말** (`evidence`·camelCase 금지) | 재연결 DTO, 회의 간 연결 DTO, `last_evidence_sequence`, 보관 형식 `asdict` |
| S7 | **port 표기·DTO 위치·이름** (Protocol 하나, DTO는 dto/, `Vo` 접미사 없음, 형용사 메서드 없음) | interfaces/ 전반, value_objects |
| S8 | **정책 값 한 벌** | RRF k=60 4곳, 배치 줄 40 두 벌, runtime 기본값 vs yml, 하드코딩 주기·창 |
| S9 | **TSID wire 타입 한 벌** | 5벌 |
| S10 | **폴더 재배치** (8개 초과 폴더 20개) — 맨 마지막 | interfaces 26, value_objects 25, observability 23, llm 22 … |

## 3. lane별 묶음

### 공용 (216 파일)
- 조립 루트 감독 분리·언어 묶음 중복·`AWS_REGION`·gather (→ S1)
- 큐 소비자 상속 제거·aioboto3 통일 (→ S1, 동작 변경)
- 명제 색인 DAO에서 임베딩 채우기 정책 분리 (B1 다음)
- server 실패 봉투 정본·중복 토큰 인자 제거 (→ S2)
- checkpoint 묶어 읽기 분리, 정책 로더 이름(`live`/`lane`) 정리, 실행 지표 죽은 필드
- 삭제 이벤트 해석 어댑터 이전 (→ S3), 공개면·죽은 코드·dto 속 규칙, runtime 정책 분할
- boundaries.md 정합

### 노트 삭제 재연결 (12 파일)
- 모델 입출력 스키마를 wire와 분리, 결과 불변식 생성 시점으로 (S6)
- 삭제 노트 port 분리(ISP)·N+1·thread 이름 두 벌·지식 판 무효화 위치
- 관측(event_type 라벨)·409 조용한 종결, sweep 창·주기 정책화

### 회의 분석 (128 파일)
- 죽은 경로: `load_agendas`, `settled=None`, 관계 재판정 서비스 통째
- 실패 사유 enum (S2), 보관 형식 명시 직렬화 → 연결 DTO 어휘 (S6)
- 실행 상태·준비 판정 규칙 domain으로, 실행 서비스 관측 분리와 분할 (S5)
- 전환 전용 코드 제거(server 확인 필요): schemaVersion 옛 요청, EVALUATION 퇴역, 갱신 없는 담당 경로
- 프로젝트 지식 DAO 분할, 회의 간 연결 순서 application으로

### 채팅 (121 파일)
- APP-1631 TurnRelay → CancelWatcher → 생성자 정리 (S1)
- heymoa 쓰기 도구 결과문·표 (APP-1614 뒤), 읽기 도구 경로 분기 → 다형성
- 승인 카드 공통 규약 자리, 대화 번호표 접두사 한 벌, 스트림 번역기 상태 분리
- 정책·조회 창구 중복, Linear 도구 표 중복, 외부 쓰기 지표
- 판단 필요: Todo 규칙 domain 이동, 도구 설명을 프롬프트 경로로

### 실시간 (94 파일, 기준선이지만)
- 디스패치 서비스 분할(552줄, 인자 21개), cycle 실행기 분할
- 보고서 관측 경계(S5), 실패 기록 규칙 한 벌, 불변식 생성 시점(스냅숏·목록·쪽)
- 회의 상태 판정 domain, 죽은 공개면·중복 목록, 이름·낡은 주석, `lastEvidenceSequence` 개명
- 배치 줄 상한 정본(동작 변경), 주기 기록 스키마(동작 변경)

## 4. 겹침·선행

- APP-1614(채팅 쓰기 본문 조립), APP-1606(큐 메시지 계약 필드 해석)이 이미 열려 있음
- lane 분류 재확인: `rendering/project_knowledge.py`, `services/relations/*`, `relation_lifecycle.py`는 채팅·실시간 코드일 수 있음
- 폴더 재배치(S10)는 import가 크게 바뀌므로 다른 PR이 다 들어온 뒤
