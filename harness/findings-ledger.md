# findings 원장

codex 리뷰 지적을 누적합니다. **append만 하고 규칙화하지 않습니다** — 같은 클래스가
3회 재발하면 그때 정원사 이슈를 팝니다. 커밋은 `harness_loop land`가 dev에 chore로 남깁니다.

| 날짜 | 이슈 | PR | 파일 | 등급 | 클래스 | 증상 |
|---|---|---|---|---|---|---|
| 2026-07-24 | APP-151 | - | scripts/harness_loop/linear.py | P2 | 페이지네이션 누락 | 50건 초과 시 뒤 페이지 Urgent가 늦게 선택됨 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/linear.py | P2 | API 응답 미검증 | mutation success:false를 성공으로 처리 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/linear.py | P2 | 표시 의미 불일치 | 우선순위 없음(0)을 P0으로 출력 |
