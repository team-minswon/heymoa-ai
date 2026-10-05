# APP-882 검증과 교차 리뷰

Codex 작성, Claude CLI 읽기 전용 리뷰. 기준은 `dev @ 918ec148`. 배포·짧은 TTL 활성화는 별도이며 아래 결과를 운영 검증으로 세지 않는다.

| 회차 | 대상 | 범위 | 남은 P1/P2 | 처리 |
|---|---|---|---|---|
| 1 | `91176f63` · 진행 중 작업 트리 점검 | 전체 | 0/2 | 정상 terminal heartbeat 삭제를 상실로 오판하는 문제와 선택 fence 등록을 수정. 당시 작업 트리 차이가 있어 최종 리뷰로 세지 않음 |
| 2 | `ee0a09086409d95460f18dd29e86407ecee9b2c0` | 전체 | 0/1 | 실행 코드의 차단 문제 없음. ERD·pair 정책의 예전 무갱신 설명 수정 |
| 3 | `068bf046cfaffe0bf9da211948afc6dba4666ea7` | 수정 주변 및 최종 전체 | 0/0 | 문서와 실제 fence·갱신·삭제 확인. `P1·P2 없음`, 합의 명시 |

마지막 기록 추가와 spec 브랜치 링크 갱신은 문서 메타데이터만 바꾼다. 실행 코드·테스트는 전체 검사 대상 `ee0a0908`과 같고, pair 정책 파싱 값도 동일하다.

## 검증

- `uv run ruff check .`, `uv run ruff format --check .`(1,274개), `uv run mypy`(1,244개), `uv run lint-imports --cache-dir .cache/import-linter`(12개) 통과.
- `REQUIRE_CONTRACT_TESTS=1 DOCS_CONTRACT_REF=3ffd10c2d1755e76d17bb97f7ea4e7a915f1e640 uv run pytest -q --tb=short`: 4,264 통과, 1 예상 실패, 1,685 제외, 141.54초. 제외는 기본 eval·pair·benchmark 경계이며 유료 eval은 실행하지 않았다.
- 같은 계약 기준의 `uv run pytest -m "pair and not eval" -q --tb=short`: 현재 AI 이미지로 35 통과, 186.65초. 최초 실행은 10월 1일의 낡은 AI 이미지와 정책 불일치로 기동 실패했으며 성공으로 세지 않았다. 이미지를 현재 코드로 명시 재빌드했다.
- 독립 tester의 실제 Valkey·Postgres·승인 쓰기·수락 경계 121 통과, SIGKILL 후 자연 만료·같은 턴 재획득 포함 11 통과. 신규 19개 경계는 보호 코드만 제거한 격리 복사본에서 실제 실패했다. UUID를 문자열로 바꾼 복사본도 계약 검사에서 실패했다.
- 승인된 외부 쓰기 중 실제 writer 교체로 임대를 잃어도 통제된 provider의 독립 Postgres 완료 기록 1행·호출 1회가 남고 후속 checkpoint는 거절된다. shield 제거 시 완료 0행·호출 0회로 실패했다. 별도 운영 영수증 저장소가 검증됐다는 뜻이 아니다.
- APP-883 담당의 실제 AI heartbeat 프로세스 SIGKILL→자연 45초 만료→서버 system UTC 기준 60.106초 조건부 실패 처리와 legacy 진행 유지 검증은 서버 이슈의 결합 근거로 기록한다.
- `rules-lint`의 테스트 전용 조립 `load_policies` 패치는 리뷰에서 실질적인 DI 위반이 아니라고 판정했다.

## 남은 P3

병합을 막지 않는 제안으로 보존한다. 기존 패턴을 전면 재작성하거나 측정하지 않은 성능 개선을 추가하지 않았다.

- Lua boolean 거절은 사용자 중지와 소유권 상실을 구분하지 못한다. 갱신 실패는 별도 `lease_lost`로 관측되지만 append 이유 구분은 후속 후보다.
- `hold`·`_renew`의 31줄 본문, DTO의 시계·UUID 직접 생성, 테스트 조립의 정책 override/import 위치는 정리 후보다.
- heartbeat 없는 테스트 조립의 임대 상실 관측, 정리 중 취소와 갱신 태스크 대기의 충돌은 speculative 지적으로 남겼다. 운영은 heartbeat를 항상 조립한다.
- 동일 실행 checkpoint의 `FOR UPDATE` 직렬화 비용은 실측 후 판단한다.
- pair와 기본 정책 주석의 진행/침묵 상한 용어 차이는 사실 오류가 아닌 문구 정리 후보다.

BSD sed 호환 수정은 별도 커밋 `49ff29af`로 분리됐고 원래 전체 검사 실패와 18개 배포 JSON 회귀 통과를 plan에 기록해 P3를 해소했다.

## 배포 경계

추가 마이그레이션 `0027` 후 새 AI를 먼저 확인한다. 기본 `turn_lock.hold_seconds`는 300초, 서버 watchdog은 OFF를 유지한다. 90초 활성화는 정책 정본 `src/heymoa/infrastructure/policies/heymoa.yml` 변경이며 모든 AI 태스크의 새 fencing 지원과 서버 감시 적용을 확인한 뒤 별도로 한다. 기존 Valkey 키 이름과 standalone 전제는 유지한다.
