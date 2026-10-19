# APP-1160 교차 리뷰 기록

작성 Codex / 검토 Claude CLI. 명시 기준 `origin/dev @ 7f55dfddc04a13a865c24e8c52e396f4cd61fa32`. PR 전 로컬 검토이며 병합·배포·정식 PR 리뷰 완료와 구분한다. spec `d5b5672`, 합의 server 계약 `ee5a8ca`/구현 `4e89df87`을 기준으로 한다.

## 1회차 — 전체 7f55dfdd..66c707c0

CLI exit0, is_error=false, 최종 result 유효, 485.95초. 원문 `/tmp/app1160-final-review/result-01.md`, 명령·대상·종료 `/tmp/app1160-final-review/run-01.json`. P1 0/P2 2. 최종 합의 전이며 전체 구현 완료로 세지 않는다.

| 지적 | 판정·처리 |
|---|---|
| P2 새 승인 지식 도구 사건 이름이 기존 dataset 기대와 불일치 | 수용. `593ffd21`에서 목록/직접 항목을 각각 기존 list/detail에 대응. 필수·금지 호출 검사 추가. 구형 trace 유지, 새 다중 홉은 구형 단일 홉으로 접지 않음. |
| P2 구조문서에 삭제 도구와 이전 실행 방식 잔존 | 수용. `593ffd21`에서 v2 목록/직접/관계·도구 묶음·순차 실행·전사 깊이 상한·직접 선행 보고 전달을 현재 코드와 정합화. |
| P3 후보 next와 examined 경계의 등호 허용 여부 | 변경 보류. 고정 server4e89 `GetAgentProposalCandidatesService`가 size+1을 읽고 `toCandidatePage`가 다음 유효 후보의 lookahead 위치를 발급한다. 입력 중복 key를 거절하므로 continuation이 있으면 next<examined다. 실제 서버 근거 없이 같도록 보정하지 않는다. 생성 계약의 포괄 설명과 현 발급 의미를 구분한다. |
| P3 후보 풀과 server 배열 상한 | 현재 기본50/비교100은 고정 server4e89 `AgentQueryProperties.maxCandidates` 기본300 안이다. 배포 설정 변경 시 상한 조율이 필요하며 API의400을 빈 성공으로 숨기지 않는다. 새 동적 협상·자동 보충 계층은 넣지 않는다. |
| P3 meetings 역할 앞에 붙은 관계 안내 | 비차단 문체 배치 제안으로 보존. 문구 변경의 효과를 입증할 실패가 없고 최종 통합 비교 전 추가 prompt 변경은 하지 않는다. |
| P3 재계획의 신규 done 작업 빈 선행 보고 | 신규 done의 빈 finding 생성은 기존 revise_plan 의미다. 빈 문자열을 검증된 사실로 만들지 않는다. 근거를 합성하거나 재계획 상태 규칙을 이번에 바꾸지 않는다. |
| P3 교차 순위에서 같은 회의 머리 반복 | 전역 RRF 순위를 유지하므로 A1/B1/A2를 note별로 재정렬하지 않는다. 반복 머리는 해당 줄의 회의 범위를 보존한다. |
| P3 READS_BUNDLE의 미사용 공개 export | 비차단 공개면 정리 제안으로 남긴다. 내부 ReadOp의 실제 bundle 값은 사용 중이다. 이번 조회 동작 수정에 export 정리를 추가하지 않는다. |

후속 자체 확인: 외부 도구 순차화와 달리 전사/명제 검색축의 gather가 남았다. spec 내부 조회 순차 요구에 따라 `aa16f8e7`에서 공용 surviving helper와 실제 세 호출자를 순차 await로 변경했다. 예상된 축 장애만 제외하고 성공영건·예상 밖 오류·취소 전파와 요청 간 독립성을 유지한다. 새 락·캐시·재시도·DB/정책/prompt 변경은 없다. 단계22/23 plan은 `5ad3f1e7`에 선행 기록했다.

## 후속 전체 검토

수정·독립 tester·최종 검사 후 전체 범위를 다시 검토한다. 현재 P2 두 건은 수정됐으나 검토자의 해소 합의는 아직 받지 않았으므로 남은 P1/P2=0으로 확정하지 않는다. 실제 모델의 의미적 품질은 별도 final-native 실험이며 코드 리뷰로 대체하지 않는다.
