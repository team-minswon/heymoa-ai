# 무인 구간에서 대신 정한 것

2026-07-26. 프로덕션 인스턴스(`ip-10-30-16-181`)에서 배포를 검증하다가 채팅이 통째로
안 되는 것을 발견하고 고친 회차다. 승인을 받지 않고 진행한 것들을 여기 남긴다.

## 발견한 사고

Langfuse trace가 그림을 다 보여줬다.

| 시각(UTC) | 턴 | 지연 | 결말 |
|---|---|---|---|
| 06:08:41 | heymoa-server 실사용 | **952초** | 실패 |
| 06:13:45 | heymoa-server 실사용 | 165초 | 실패 |
| 06:26:40 | 수정 후 첫 턴 | 17초 | 성공 |
| 06:39:38 | 프롬프트 등록 후 | 8초 | 성공 |

952초는 리눅스 TCP 재전송 포기 시간(`tcp_retries2=15`, 약 924초)이다. checkpoint 풀의
커넥션이 한쪽만 살아 있었다. 앱은 `ESTAB`으로 보는데 `pg_stat_activity`에는 그 커넥션이
없었고, 소켓 하나는 `Send-Q`에 1059바이트를 몇 분째 붙들고 있었다. 중간 장비가 유휴 흐름을
조용히 버렸고 앱은 알 방법이 없었다. keepalive가 꺼져 있었다.

증상은 조용했다. 예외도 타임아웃도 없어서 로그가 비었고, SSE는 keepalive만 흘렸고,
`AIMessage`는 한 번도 안 생겼다. 헬스체크는 계속 초록이었다.

## 결정

| 게이트 | 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| 프로덕션 컨테이너 파일 직접 수정 | 했다 | 재현 조건(낡은 풀)이 프로덕션에만 있었다. 이미지 재빌드로는 그 상태를 못 만든다 | 컨테이너 recreate하면 사라진다. 그래서 같은 내용을 리포에 반영해 뒀다 |
| 수정 범위 | keepalive + `tcp_user_timeout` + `check` 셋 다 | 하나씩으로는 안 막힌다. `check`의 `SELECT 1`도 죽은 소켓에서 같이 매달린다 | **되돌리는 조건은 [ADR](../../decisions/2026-07-28-checkpoint-connection-stability.md)이 갖는다.** 여기 적으면 둘이 갈라진다 |
| 검증 실패 이유를 로그로 | 남기기로 했다 | `/internal/v1/analyses` 400의 이유를 접근 로그만 보고는 못 알아냈다. 넣자마자 `body: Field required`가 나왔다 | `errors.py`의 `logger.warning` 한 줄 |
| Langfuse 프롬프트 등록 | 했다 (`register_prompts`) | 매 턴 경고 두 줄이 찍히고 Langfuse에서 프롬프트를 고쳐도 반영되지 않았다. 스크립트가 멱등이고 코드 상수를 그대로 올린다 | Langfuse에서 `production` 라벨을 떼면 된다 |
| `LANGFUSE_BASE_URL`을 compose에 | compose에 넣었다 (Secrets Manager 아님) | 비밀이 아니고, env가 시크릿보다 우선이라 두 곳에 두면 헷갈린다 | compose에서 한 줄 지우면 기본값 US로 돌아간다 |
| 남의 사정으로 깨진 테스트 | 경로를 양쪽 다 보게 고쳤다 | docs 리포가 `contracts/`를 `develop/MVP1/contracts/`로 옮겨서 계약 대조 3개가 빨개졌다. 한 자리만 박으면 저쪽이 정리할 때마다 또 깨진다 | `test_contract_parity.py`의 `CONTRACTS`를 문자열 하나로 되돌린다 |

## 안 한 것

**push와 재배포를 하지 않았다.** 프로덕션 컨테이너는 지금 핫패치 상태로 돌고 있고,
`docker compose up -d`로 recreate하면 그 패치가 사라진다. 커밋을 배포해야 영구적이다.

**`/internal/v1/analyses`의 400은 원인만 확인하고 두었다.** `10.30.12.229`가 본문 없는
POST를 보낸다. 같은 시각에 `Unsupported upgrade request`와 `Invalid HTTP request received`도
찍혀서, heymoa-server의 실제 분석 요청이 아니라 무언가의 탐지성 요청으로 보인다.
분석 경로는 프로덕션에서 아직 한 번도 돈 적이 없다.

**진단 증거 하나를 날렸다.** 05:48·05:51 턴의 traceback을 볼 수 있었는데
`docker compose up -d`로 컨테이너를 recreate하면서 json-file 로그가 같이 사라졌다.
프로덕션에서 재시작하기 전에 로그를 먼저 떠 둬야 한다.

**컨테이너 안에 probe 프로세스 두 개가 남았다.** `/tmp/sse.py`가 매달린 채로 있고
호스트에서 `kill`이 Permission denied로 막혔다. 다음 recreate 때 사라진다.
