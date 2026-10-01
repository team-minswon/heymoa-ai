# APP-525 리뷰

작성 Claude · 리뷰 Codex(`codex review`) · 기준 origin/dev 32af993a

| 회차 | 지적 | 처리 |
|---|---|---|
| 1 | P1 이미지에 `check_settings.py` 가 없어 모든 배포가 검사 단계에서 멈춤 | Dockerfile 에 추가, 배포가 부르는 `scripts.*` 가 이미지에 있는지 보는 테스트 추가 |
| 2 | P1 손 배포 README 가 검사 종료 코드를 안 봄 · P2 빠진 키 이름이 Actions 로그에 없음 | README `run_once` 함수와 `&&` 사슬, `run_once.sh` 가 CloudWatch 출력을 찍음 |
| 3 | P2 빈 로그 응답이면 아무것도 안 보임 | 출력 위치를 늘 먼저 찍음 |
| 4 | P2 README 도 같은 위치 출력 | 추가 |
| 5 | 0건 | — |

남은 P1·P2 없음. 확인: 검사 넷(직렬 전체 3,682 passed), 로컬 이미지에서 키를 비우면 이름 여덟을 찍고 exit 1, 다 채우면 exit 0.
운영에서의 첫 확인은 다음 배포의 `Check required settings` 단계다.
