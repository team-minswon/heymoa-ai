# APP-538 codex 리뷰 기록

## 회차 1 — HEAD `9b57606` — 범위: 전체(pro-45 대비)

남은 P1·P2: **1 → 0** (아래 수용 뒤)

| 등급 | 자리 | 판정 |
|---|---|---|
| P1 blast | `0011` 이 후보 색인 사본 칸을, `0012` 가 `segment_ids` 를 같은 배포에서 삭제. `deploy.sh` 는 컨테이너 교체 전에 upgrade 를 돌리고 실패하면 앱만 되돌려서 옛 앱이 없는 칸을 읽는다 (`deploy/README.md` "두 번에 나눠 올린다") | **수용.** 재현 경로가 배포 스크립트 순서 그대로다. `0011` 은 삭제 대신 `revision`·`kind`·`status` 에 기본값을 줘 새 앱의 INSERT 가 NOT NULL 에 안 막히게 하고, `0012` 는 지웠다. 삭제는 다음 배포의 후속 마이그레이션(APP-522 자리)으로 |

같은 종류를 코드 전체에서 훑은 결과: `0010` 의 upgrade 에는 삭제가 없다(삭제는 downgrade 에만). 다른 파괴적 변경 없음.

## 회차 2 — HEAD `727efc8` — 범위: 전체(pro-45 대비), 관문

남은 P1·P2: **2 → 0** (아래 수용 뒤)

| 등급 | 자리 | 판정 |
|---|---|---|
| P1 blast | `context_index.py::_candidate_values` 가 호환 칸(`revision`·`kind`·`status`)에 기본값만 남긴다. 앱만 롤백되면 옛 앱이 revision 1 로 읽어 그 후보를 계속 뺀다(커서는 이미 전진) | **수용.** 행 모델에 호환 칸 넷을 되살리고 upsert 가 실제 값을 쓴다. 다음 배포가 칸을 지울 때 같이 지운다 |
| P2 local | `0010` downgrade 가 `start_ms`·`run_key` 컬럼을 지우면서 metadata 로 안 되돌린다. 이 버전이 만든 행은 metadata 가 비어 있어 값이 사라진다. 테스트가 metadata 에 값을 미리 넣어 결함을 가렸다 | **수용.** downgrade 가 `jsonb_strip_nulls(jsonb_build_object(...))` 로 되돌리고, 테스트는 새 앱 모양 행으로 바꿨다 |

같은 종류 훑기: 0011 downgrade 는 기본값만 걷고 값을 안 잃는다. 0010 upgrade 는 metadata 를 지우지 않고 복사만 한다.
