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

수정·독립 tester·최종 검사 후 전체 범위를 다시 검토한다. 1회차의 두 P2 중 도구 사건 이름은 2회차에서 해소됐고, 구조 문서는 아래 잔존 항목의 정정이 남았다. 남은 P1/P2=0으로 확정하지 않는다. 실제 모델의 의미적 품질은 별도 final-native 실험이며 코드 리뷰로 대체하지 않는다.

## 2회차 — 전체 7f55dfdd..22f43433

CLI exit0, is_error=false, result 유효, 402.02초, 대상 SHA 불변. 원문 `/tmp/app1160-final-review/result-02.md`, 실행 `/tmp/app1160-final-review/run-02.json`. P1 0/P2 1, 합의 전이다. 검색 축·웹 보조 조회의 순차 실행, 실패·취소 전파와 다른 턴 독립성, 이전 이름 대응 P2 해소를 확인했다.

| 지적 | 판정·처리 |
|---|---|
| P2 구조 문서에 없는 프로젝트 개념 요약 도구 잔존 | 수용. 승인 지식 묶음·도구 표·대상별 표의 개념 요약 언급을 제거한다. 같은 잘못된 기능을 약속하던 knowledge 위임 설명도 실제 목록·직접 항목·관계 범위로 정정한다. 프로젝트 분석의 개념 요약 생성 경로는 별도 기능이므로 유지한다. |
| P3 구형 dataset의 after=K1와 삭제 graph 기대 | 실행 준비 미달로 유지한다. final-native 최초8은 신규 closed master로 이 구형 두 사례를 포함하지 않는다. 옛 기대를 새 API 기대인 것처럼 자동 승격하지 않는다. |
| P3 benchmark 후보 next 위치와 server lookahead 의미 차이 | 비차단으로 보존한다. 현 소비자는 부분 검사 회의를 blocked 처리하므로 해당 위치에서 재개하지 않는다. 실제 후보 continuation 소비를 추가할 때 대역도 고정 server 의미와 함께 맞춘다. |
| P3 웹 검색의 화자 수집이 note context 전사를 읽음 | 해당 보조 읽기의 실제 비용으로 남긴다. 단계24는 실행 순서만 변경했으며 자료량 감소로 주장하지 않는다. 별도 원천과 의미 동등성 없이 개인정보 판정 입력을 줄이지 않는다. |
| P3 v1 지도 마지막 ID와 v2 승인 목록 정렬 동등성 미확인 | 고정 server4e89의 ListProjectKnowledgeService와 GetAgentKnowledgePageService가 같은 itemPage를 사용하고 currentOnly 기본true, itemId 오름차순임을 정적으로 확인했다. 카드 범위·기타 필터 차이까지 전체 무누락을 이 확인만으로 입증하지 않는다. |

실제 LLM 최초8은 별도 `final-native-01/paid-first-01`에서 기준7f→제품bc를 비교했다. 후보 한 페이지 답의 남은 페이지 존재 명시 누락(PARTIAL), 뒤쪽 정답에서 HTTP·적재·비용 증가를 유지한다. 코드 검사나 이 리뷰로 실제 모델의 성공 기준12개 충족을 선언하지 않는다.

## 3회차 — 전체 7f55dfdd..e88adea9

CLI exit0, is_error=false, result 유효, 161.12초, 대상 SHA 불변. 원문 `/tmp/app1160-final-review/result-03.md`, 실행 `/tmp/app1160-final-review/run-03.json`. 먼저22f 이후의 수정과 호출자를 확인한 뒤 base7f 대비 src 전체 diff를 검토했다. 개념 요약 도구 P2 해소를 확인했고 남은 P1 0/P2 0으로 **합의**했다. 이 합의는 검토한 e88 코드의 로컬 교차 리뷰이며 병합·배포나 실제 모델 품질 판정이 아니다.

- 단계25의 실제 남은 페이지 보고와 한 페이지 범위, 단계26의 알려진 두 항목 직접 관계 우선·다중 홉/전체/첫 페이지 대체 금지 지시가 입력·도구·보고 필드와 맞음을 확인했다. 증분에서 실행 함수·필드 구조·정책은 바뀌지 않았다.
- 같은 e88에서 Ruff·format·mypy·의존검사, 전체pytest4822PASS/기존xfail1, benchmark347PASS, server4e89 pair86PASS를 확인했다. 실제 컨테이너 import와10개 소스/prompt hash가 고정본과 일치한다. 원시는 `/tmp/app1160-stage26-verification/`이다.
- 독립 확인은 `/tmp/app1160-stage25-tester-verification/report.md`다. 고정41fc99×2와 e88 graph95×2를 분리하며 겹치는 검사를 합산하지 않는다. 초기 WT 혼재 실행은41fc 정확한 근거에서 제외했다. 주어진 searched의 전달은 이전/현재 모두 통과해 실제 모델의 문장 생성 효과로 세지 않는다. 새 의미 없는 문구 검사·테스트 추가는0이다.

| 남은 P3 | 판정 |
|---|---|
| v1 지도→v2 목록 정렬 대조 기록 | 위2회차 행에 같은 DAO·기본current·정렬의 정적 확인을 반영했다. 다른 필터와 실제 전체 무누락은 별개다. |
| 서로 다른 승인 판의 K 번호를 같은 관계 요청에 사용하면 거부될 수 있음 | 추정/기존 경계로 남긴다. 원래 출발 기준 요청에도 같은 검사가 적용되며 이번 경로 선택이 만든 회귀가 아니다. 실제 거부가 관측되면 현재 번호표·판 선택과 함께 재현한다. 판 불일치를 자동 보정하거나 부재로 숨기지 않는다. |

리뷰어는 테스트 약60개 본문·삭제 도구 본문·server Kotlin 원본·spec 전문을 모두 읽지는 않았다고 명시했다. 대체 도구와 src 전체 diff·관련 spec 키워드를 확인한 범위로 유지한다. 실제 모델의 경로 선택, 정상 끝 페이지의 거짓 잔여 방지, 한 페이지 보고 개선은 %11의 후속 비교가 남아 있다. 코드·계약 통과로 전체spec12 성공을 선언하지 않는다.

## 4회차 — 전체 7f55dfdd..6ae319eb

단계27의 원문 읽기 실패 안내를 추가해 새 전체 검토를 진행했다. CLI exit0/is_error=false/result 유효/HEAD 불변, 166.49초, P1 0/P2 0으로 합의했다. 원문 `/tmp/app1160-final-review/result-04.md`, 실행 `run-04.json`이다. 원문 실패 회의만 안내하고 정상 빈 전사·검색 영건·예상 밖 예외·취소·기존 부분 실패/잘림을 보존함을 확인했다.

- 같은6ae에서 static4, 전체pytest4831PASS/기존xfail1, benchmark347PASS, server4e89 pair86PASS가 통과했다. 컨테이너 실제 import와11개 hash가 일치했고 검사 후 전용 pair 컨테이너를 정리했다. 원시는 `/tmp/app1160-stage27-verification/`이다. pair는 fake-model 계약 검사다.
- 독립 tester는 실제 StructuredTool 관련96PASS×2와 옛 `_render` 4FAIL/4PASS, 영건 추가 조회·빈 전사 오판·예외/취소 은폐 변형의 실제 단언 실패를 확인했다. `/tmp/app1160-stage27-tester-verification/report.md`에 범위·명령·반증을 남겼다.
- P3 수용: 실패 회의의 색인 조각이 모두 생략돼도 "실었습니다"라고 안내했다. `619facae`에서 추가 조건 없이 발견 사실과 현재 원문·화자 미확인만 말하도록 정정했다. 호출·분기·정책·API는 유지했다.

## 5회차 — 전체 7f55dfdd..619facae

4회차 뒤 P3 문구를 고쳐 최종 전체 범위를 다시 확인했다. CLI exit0/is_error=false/result 유효/HEAD 불변, 118.36초, P1 0/P2 0으로 합의했다. 원문 `/tmp/app1160-final-review/result-05.md`, 실행 `run-05.json`이다. 뒤늦게 발견한 P1/P2를 남긴 반복이 아니라 새 단계27과 문구 정정의 검토였다.

- 619의 관련96PASS/Ruff/format/mypy3와 독립27PASS를 확인했다. 직전 안내 한 문장만 복원하면 복합 잘림 검사가 실제로 실패한다. `/tmp/app1160-stage27-wording-verification/`와 `/tmp/app1160-stage27-wording-tester/`에 보존했다. 정상 본문 보존은 정규화 전 ToolResult.text 기준이고, 작은 출력 상한에서 최종 모델 입력까지 본문이 노출됐다는 주장은 하지 않는다.
- 619에서 전체pytest/benchmark/pair를 다시 실행하지 않았다. 6ae의 전체검사를619 exact SHA 결과로 세지 않는다. 이 증분의 제품 차이는 안내 대입문 하나이며 독립 tester가 이전 대입문 복원 시 전체 모듈 AST가6ae와 같음을 대조했다.
- 이번 두 P3는 plan의 옛 안내 설명과4회차 기록 누락이다. 이 문서 변경에서 둘 다 정정했다. 이후 docs-only HEAD와 검토619의 제품·테스트 차이를 별도로 확인하며 병합 시 실제 대상 SHA를 다시 대조한다.
- 이번에는 prompts/profiles의 diff hunk와13개 도구 이름을 다시 대조했지만 두 파일 전문·server Kotlin·spec 전문·나머지 테스트/삭제 도구 전문은 재독하지 않았다. 해당 미독 범위를 검증 완료로 세지 않는다.

단계27의 실제 LLM 안내 해석은 미검증이다. e88 실제 모델 비교는 첫 control1회가 origins fixture 조건오류로 중단돼 후보 포함 후속11회 미시작이며 품질을 판정하지 않았다. 기존 first8의 PARTIAL·비용 악화와 전체spec12·운영 활성화·병합·배포 미완료는 유지한다.

## 6회차 — 619 이후 단계28·29, 대상 f02ae0b7

CLI exit0/is_error=false/result 유효/HEAD 불변, 125.04초, P1 0/P2 0으로 합의했다. 원문 `/tmp/app1160-final-review/result-06.md`, 실행 `run-06.json`이다. 619→f02의 diff 전문과 중복 판정·도구 실행·업무 읽기·활성 prompt의 관련 호출자를 읽었다. base7f→f02 전체 diff 전문, 619 이전 본문·server Kotlin·spec 전문은 이번에 재독하지 않았으며 이전 합의를 재사용한 범위다. 전체를 새로 읽은 리뷰로 세지 않는다.

- 단계28은 같은 응답의 앞선 호출과 지정 회의 적용 후 같아지는 호출을 기존 중복 판정으로 차단한다. 별도 질의·별도 회의·새 handoff는 계속 실행하며 최초 근거와 각 tool 응답을 보존한다. 독립 tester의62PASS×2와 옛 판정·경계 변형의 실제 실패를 `/tmp/app1160-stage28-tester-verification/`에서 확인했다.
- 단계29는 무제한 v1 프로젝트 업무 도구를 제거하고 기존 프로젝트 조건·가변 limit·전체 수·cursor를 갖는 v2 도구로 안내한다. 내부 쓰기 준비용 v1 조회는 유지했다. 독립 tester의44PASS×2는 구형 호출의 HTTP 없는 오류와 다음 페이지403/503에서 앞선 근거·부분 범위 보존을 확인했다. 단일 시도 HTTP 대역 검사이며 운영 재시도 횟수 증거가 아니다. 원시는 `/tmp/app1160-stage29-tester-verification/`이다.
- exact f02에서 static4, 전체pytest4844PASS/기존xfail1, benchmark347PASS, server4e89 pair86PASS가 통과했다. 이전4831에 신규17이 더해지고 삭제 도구의 자동 매개변수 검사4가 빠져4844다. 테스트 소스를 삭제한 것은 아니다. `/tmp/app1160-stage29-verification/`에 종료 코드·대상 SHA·옛 도구 복원 시 수집4건을 보존했다.
- pair는 fake-model 계약 검사다. 실제 컨테이너 import와13개 소스/prompt hash가 f02와 일치하고 전용 컨테이너 정리 후 잔여0을 확인했다. 실제 LLM의 선택·중복 빈도·전건 답변 품질이나 전체spec12 충족으로 확대하지 않는다.

남은 P3는 운영 DB의 활성 `explorers/workspace`가 삭제된 `workspace_project_tasks`를 안내할 가능성이다. `DbPrompts.resolve`는 활성 DB 본문을 yml보다 먼저 쓰므로 배포 전 기존 prompt 활성화 절차에서 확인해야 한다. 운영 DB를 조회하지 않아 실제 잔존은 미확인이며 새 우회·별칭·자동 갱신은 넣지 않았다. 운영 활성화·병합·배포와 bc/e88 후속 실제 모델 실험은 여전히 미완료다.

## 7회차 — f02 이후 단계30·31, 대상 d4aba714

CLI exit0/is_error=false/result 유효/HEAD 불변, 197.99초, P1 0/P2 0으로 합의했다. 원문 `/tmp/app1160-final-review/result-07.md`, 실행 `run-07.json`이다. 단계30·31 증분 전체와 관련 호출자·선택판 가드·역할 binding·고정 server4e89 원본4파일·계약 일부를 읽었다. base7f 전체 patch, 이전 리뷰 기록, 독립 tester 보고와 before/after 실행 원시는 재독하지 않았다. 이번을 새 전체 리뷰나 독립 실행기록 대조로 세지 않는다.

- 단계30은 근거 구간·전사 원문·초기 승인 목록을 순차 await한다. 기존 물리 동시 읽기 한도1을 바꾼 것이 아니라 예상 밖 오류·취소 뒤 대기 중 후속 자료가 실행되는 것을 막았다. 예상된 자료 실패·부분 안내·정상 순서·참조 번호·다른 턴 독립성을 유지한다. root가 확인한 독립 tester 근거는 `/tmp/app1160-stage30-tester-verification/`의63PASS×2, 옛 gather 복원7FAIL/7PASS와 순서·전역 직렬화 변형의 실제 실패다. 리뷰어는 해당 실행 기록을 직접 읽지 않았다.
- 단계31은 승인 업무의 동일 raw itemId+요청 revision, 검토 항목 sourceItemId, 원명제 originalProposal을 구분하고 역할 밖 미확인 값·알려진 위치를 기존 missing/searched로 넘긴다. 도구·인자 구조·가드·권한·binding은 유지했다. 독립93PASS×2와 전후 AST/인자 schema/binding·역할 밖 HTTP 없는 거절·보고 위치 전달 동등성은 root가 `/tmp/app1160-stage31-tester-verification/`에서 확인했다. 대본 전달 보존은 실제 모델의 자율 선택 개선이 아니다. 새 문구 pytest와 tester 변경은0이다.
- exact d4aba714에서 static4, 전체pytest4858PASS/기존xfail1/경고12, benchmark347PASS, server4e89 pair86PASS가 통과했다. 실제 컨테이너 import와16개 소스/prompt hash가 일치했고 전용 pair 정리 후 잔여0이다. `/tmp/app1160-stage31-verification/`에 보존했다. pair는 fake-model 계약 검사이며 실제 LLM 품질로 확대하지 않는다.

P3는 root의 새 「승인된 할 일의 현재 값」 안내가 기존 「내 할 일」 직접 조회와 겹친다는 지적이었다. `5d9042fd`에서 특정 승인 항목(K·item.reference.itemId)과 명시한 과거 판으로 한 줄을 좁혀 수용했다. 관련88PASS와 static4를 확인했다(`/tmp/app1160-stage31-wording-verification/`). 한 파일의 문구 정정이라 추가 CLI 리뷰는 부르지 않았으며7회차가 검토한 SHA는 d4로 유지한다. 5d에서 전체pytest/benchmark/pair를 재실행하지 않았으므로 d4의 전체 검사를5d exact 결과로 세지 않는다.

기존 bc→f02 신규origin 실제8회는 이유·출처 전페이지의 양성2건을 양군 모두 충족했고 초기 정확 기한·명시 과거판2건은 양군 모두 실패했다. 모델21→20·도구HTTP12→9를 정답 개선으로 세지 않는다. 이후 `new-origin-master-01/comparison-stage31-02/paid-first-01/`에서594607→5d 실제8회를 완료했다. 후보는 출처 두 페이지와 같은 승인 업무의 명시 과거판을 올바르게 읽었다. 과거판 질문의 경로·질문 범위는 충족했지만 동결 gold의 추가 기한 요구는 PARTIAL로 보존했다. 현재/초기 비교에서는 첫 보고의 missing이 재보고에서 사라지고 root의 원본 후속 조회가 없었던 실패가 남았다. 도구 HTTP 감소와 원본 적재량 증가는 별도로 기록했으며 전체spec12·운영 prompt 활성화·병합·배포 완료로 확대하지 않는다.

### 단계32 소규모 후속 — 서버 검색 호출 예산

`7a20bf5b`는 `GatewayWebSearch`의 기존 요청에 `max_tool_calls`만 명시한다. 제품 한 파일의 요청 값 한 줄이라 소규모 변경 예외로 새 CLI 리뷰를 부르지 않았다. 7회차의 검토 범위를 이 커밋까지 확대하지 않는다. root의 관련50PASS·static4와 독립 tester의50PASS×2, 이전 메서드 복원 시 요청 단언1FAIL, pending HTTP 취소 전파를 확인했다. 근거는 `/tmp/app1160-stage32-verification/`와 `/tmp/app1160-stage32-tester-verification/`이다. 전체pytest/benchmark/pair를 이 SHA에서 다시 실행하지 않았으며 실제 OpenRouter 예산 집행·최신성·비용 절감은 미검증이다.

별도 `report-boundary-01/paid-first-01/` 실제8회에서는 비교하려던 missing+false 재보고 경계가 발생하지 않았다. 정답 차이를 report-once 인과 효과로 세지 않고 제품의 보고 예산도 유지했다. 전사 전건 두 실행의486행 본문 노출과 끝 경계를 확인했지만 호출 수·입력량 개선으로 일반화하지 않았다. 이 결과는 기존 prefix 재생의 전달 보존 근거와 구분한다.

## 8회차 — 5d 이후 단계32·33, 대상 422d93bb

CLI exit0/is_error=false/result 유효/HEAD 불변, 210.21초, P1 0/P2 0으로 합의했다. 원문 `/tmp/app1160-final-review/result-08.md`, 실행 `run-08.json`이다. 증분 diff 전체, 요약 도구·renderer·턴 조회 창구·참조표·바인딩과 고정 server4e89 권한 원본5파일을 읽었다. 전체7f 범위·관련 rules5장의 별도 원문·일부 직결/provider 테스트·기존 before 로그 일부는 재독하지 않았다. 증분 합의를 전체 범위 재검토로 세지 않는다.

- 초기 지도·root·workspace·기존 내부 provider는 기존 공용 `meeting_summary`와 턴 조회 결과를 공유한다. 새 캐시·락·버전·기록·서버 변경은 없다. None·503·403도 같은 턴에는 다시 HTTP로 묻지 않으며 다음 턴에는 새로 읽는다. canonical raw ID와 N 참조를 모두 받는다. AI의 목록 선조회만 제거하고 서버의 원래 권한 판정은 유지했다. 잘린 요약을 전부라고 표현하던 안내를 정정했다.
- exact422에서 static4, 전체pytest4862PASS/기존xfail1/경고12, benchmark347PASS, 실제 server4e89 pair86PASS가 통과했다. 컨테이너 소스/prompt13개 hash가 일치하고 전용 pair/test 컨테이너 정리 뒤 잔여0이다. `/tmp/app1160-stage33-verification/`에 보존했다. 가짜 모델 pair를 실제 LLM의 의미 준수로 확대하지 않는다.
- 독립 tester는 관련119PASS×2, provider7개 intent의 실제 runner→요약 도구→HTTP 재사용, 성공/None/503/403의 다음 턴 갱신, 실제 ToolNode 취소와 종료 시 HTTP 취소를 확인했다. 옛 도구 raw ID2FAIL·root binding1FAIL·잘림1FAIL과 옛 provider binding7intent 거절도 실제 단언 실패다. 취소 probe의 최초 비canonical ID 준비 오류와 정정 PASS를 별도로 보존했다. `/tmp/app1160-stage33-tester-verification/`에 표·명령·종료 코드가 있다. 중복 pytest 추가·테스트 삭제·tester 커밋은0이다.
- 별도 실제 root catalog→ToolNode→HttpContextSource→server4e89/Postgres 대조7건에서 카드 없음/해당 note 카드/project 카드는200, 다른 note 카드/다른 workspace는403, 다른 소유자/종료 턴은404였다. 도구 실패와 근거 미등록도 보존했다. 합성 turn fixture만 잠시 심고 정리했으며 모델 호출은0이다. 멤버 탈퇴·모든 IDOR 반례를 검증했다고 확대하지 않는다.

P3 다섯 건 중 workspace 도구 표·provider 공용 조회 설명과 낡은 테스트 권한 설명은 이 기록과 함께 정정했다. 제품에서 더 쓰지 않는 `note_outline`/`_summary`는 후속 정리 후보로 남긴다. 새 테스트가 공유 `_clip`을 검증하므로 현재 조회 경로의 잘림 검증이 없는 것은 아니다. 미등록 raw ID의 제목은 원본 응답에 제목이 없어 기존 일반 이름을 유지하며, 추가 목록 조회로 제목을 채우지 않는다. 실제 제목 표시의 UI 영향은 미검증이다. 한 번 쓰는 부재 문구의 상수화 제안은 동작·중복 문제가 없어 반영하지 않는다. 후속 문서·docstring 정정은 실행 로직을 바꾸지 않으며422의 제품 SHA 검증과 구분한다.

후속 `e94085cc`에서 미사용 `note_outline`/`_summary`와 export를 제거했다. 삭제한 두 함수와 export를 제외한 renderer AST는422와 동일하다. 기존 테스트는 실제 `saved_summary`로, 상태별 부재는 `scoped_index`로 옮겨 단언했다. root75PASS/static4, 독립94PASS×2와 옛 잘림 문구 복원1FAIL을 확인했다(`/tmp/app1160-stage33-cleanup-verification/`, `/tmp/app1160-stage33-cleanup-tester-verification/`). 제품 한 파일의 미사용 함수 삭제라 소규모 정리 예외로 CLI를 다시 부르지 않았다. 8회차가 검토한 SHA와 전체pytest/benchmark/pair의 exact SHA는422로 유지하며 e940에서 재실행했다고 쓰지 않는다.

별도 `final-native-03/paid-first-01/`의 frozen7f→5d 실제10회는 충분 요약에서 후보 담당자 하나→한 분 오류1건과 부재 설명 PARTIAL을 남겼다. 503 자료 범위와 연결하지 않은 메일함의 허위 안내는 개선 관측이지만 모델11→7/HTTP10→14·실비 증가는 유지한다. 첫 종료검사 연결 오류·01 미재실행과64hash 보존을 포함해 실험 원시에 남겼다. 단계33 무과금 `summary-unification-01`은 같은3원천·질문으로 native6+adapter36을 확인했고 root/workspace/provider 추가HTTP 충분·부재1→0,503 3→0이었다. meetings는 원래0→0이며 실제 모델 자율 선택·정답 개선으로 세지 않는다. 전체spec12·운영 prompt 활성화·병합·배포는 미완료다.

## 9·10회차 — 단계34 참여자 메타데이터 조회, 대상 96b074d9·55716837

9회차는422→96b 증분을 읽고 P1 0/P2 1로 합의하지 않았다. 실행은 exit0/valid/is_error=false/HEAD 동일,293.02초다. P2는 기존 웹 pair가 회의 없는 턴이라 바뀐 note 참여자 경로를 실행하지 않았다는 검증 공백이었다. 557의 테스트 한 파일에서 기존 웹 helper에 회의를 붙여 수용했다. 10회차는96b→557 증분과 서버의 범위 해석·AI 전달·참여자 읽기 경로를 대조해 P1 0/P2 0으로 합의했다(exit0/valid/is_error=false/HEAD 동일,131.66초). 원문과 실행은 `/tmp/app1160-final-review/result-09.md`, `run-09.json`, `result-10.md`, `run-10.json`이다. 두 회차 모두 전체7f 범위의 새 리뷰가 아니다.

- 제품36d6은 전사·분석 전건 대신 기존 note 상세의 참여자 이름을 읽는다. 독립 tester가 찾은 잘못된 members 응답 뒤 guests 추가 조회는24ff에서 기존 검사를 앞당겨 수정했고 테스트96b로 남겼다. 잘못된 이름 행은 조용히 빼지 않고 확인 불가로 처리한다. 새 API·권한 검사·캐시·락·원본 재작성은 없다.
- 독립 관련67PASS×2는 첫36HEAD+제품/테스트 수정 중, 두번째24ff제품+테스트 수정 중의 실행이다. 최종 테스트 bytes는96b에 커밋했다. 옛 members 처리 복원 시 새 단언1FAIL, 옛 참여자 조회2FAIL, 옛 이름 파싱6FAIL과 외부8flowPASS는 별도 실행이며 합산하지 않는다. `/tmp/app1160-stage34-tester-verification/`에 초기 실패·수정·종료 코드를 보존했다.
- exact96b에서 static4, 전체pytest4876PASS/기존xfail1/경고12, benchmark347PASS, 실제 server4e89 pair86PASS를 확인했다. 첫 전체 실행의 승인 첫 프레임 부재1FAIL/4875PASS는 원인 미확정이다. 같은 파일20PASS 뒤 전체 재실행이 통과했으며, 이를 실패가 없었던 것으로 바꾸지 않는다. 20PASS 별도 JSON에는 HEAD가 없어 단독 기록만으로 exact SHA를 증명하지 못한다. 초기36 full의 낡은 대역2FAIL과 pair의 tokenizer DNS 기동 실패도 보존했다. 원시는 `/tmp/app1160-stage34-verification/`이다.
- 557은 테스트 한 파일만 바뀌어 제품 src는96b와 같다. 회의를 붙인 W2–W5 실제 pair4PASS와 같은 helper를 쓰는 F3 실제 pair1PASS를 별도로 확인했다. 실행 컨테이너5파일의 hash도 일치했다. `/tmp/app1160-stage34-verification/fixed-96b074d9/note-boundary/`의 기록이며, pair86을557 전체 실행으로 확대하지 않는다. 모두 fake-model 계약 검사다.
- 9회차는 관련 rules7장·증분 전체·서버 참여자/화자 원본을 읽었지만 spec·plan 전체·정리 이전 원시·최신dev 대조는 읽지 않았다. 10회차는 해당 테스트·helper 호출자·실제 범위 전달·보완 pair 원시만 읽었다. 과거 renderer 정리 실행을 두 리뷰가 새로 검증한 것으로 세지 않는다.

P3 중 plan의 잘못된 이름 행 처리 누락은 이 문서와 함께 정정했다. F3 미실행은 추가 실제1PASS로 해소했다. note 응답 모양 경고 로그·이름 helper 설명 확장·parametrize ids는 제안으로 남긴다. 재실행 원시의 누락 HEAD를 사후에 실행값처럼 채우지 않는다. 실제 LLM의 최신성·이름 생성 오류·자율 종료와 spec12 전체·운영 활성화·병합배포는 미검증/미완료다.

## 11회차 — 최신 dev 반영과 단계36 소비, 대상 6cc596b5

AI `origin/dev @ 414f1555`를 APP 개발 브랜치의 `02827eec`에 병합했다. 공유 dev를 변경한 것은 아니다. 양쪽 prompt 변경 키가 겹치지 않고 보존됨을 대조했으며, 병합 직후 관련1312PASS/static4를 확인했다(`/tmp/app1160-stage35-verification/`). 기존96b와 새 서버b752의 pair83PASS/3FAIL은 dev의 분석 요청 분리 이전 기대값으로 생긴 호환성 진단으로 유지한다. 이번 실행으로 과거 실패를 지우지 않는다.

제품 `c52838f4`는 기존 회의 연결 인자·wire map·응답 schema 3파일에서 phase·선택한 두 원본 ID·conflicts를 소비한다. SUMMARY의 선택 RELATIONS+before, 위치 없는 단계 전환, SUMMARY-only LINKS의 양수/0 위치를 허용한다. callback의 정확한 판·승인 끝점·원문과 실패 분류는 유지하며 새 API·계층·락·버전·캐시·재조회는 추가하지 않았다. 새 서버 선배포가 필요하며 구4e89의 응답을 새 wire와 동시 지원한다고 약속하지 않는다.

11회차는 `02827eec..6cc596b5`의 제품·테스트 6파일과 호출자·서버b752 계약을 읽고 P1 0/P2 0으로 합의했다. CLI exit0/valid/is_error=false/HEAD 동일,161.64초다. 원문 `/tmp/app1160-final-review/result-11.md`, 실행 `run-11.json`이다. 전체 APP→dev 범위의 정식 PR 리뷰가 아니라 단계36 증분 사전 리뷰다. 리뷰어의 응답 조합 대조는 읽기 검토이며 새 런타임 검사로 세지 않는다. CLI 비용 표시는 제품 실험 OpenRouter 원장과 별개다.

| 검사 | 실제 대상과 결과 | 근거 |
|---|---|---|
| 독립 tester | 13f2e28a, 제품c528 동일, 관련84PASS×2. 옛02827 source10FAIL/7PASS, query map 제거2FAIL. 초기 fixture 정정 전 기록도 보존 | `/tmp/app1160-stage36-tester-verification/` |
| 전체 pytest·benchmark | exact24ba52d6에서5201PASS/기존xfail1/경고12, benchmark347PASS. 이후6cc 변경은 pair 검사 한 파일뿐이고 제품src는c528과 동일 | `/tmp/app1160-stage36-verification/full-pytest.json`, `benchmark-unit.json` |
| 최종 정적4종 | exact6cc596b5 Ruff·format·mypy·import-linter 전부exit0 | 같은 폴더 `static-final.json` |
| 새 경로 pair | tests6cc+제품c528+serverb752, 두 조건2PASS/실패·오류·skip0 | `pair-targeted-02.json/log/xml` |
| 정식 pair | 같은 고정 조합에서103PASS/실패·오류·skip0,194.41초 | `pair-full-02.json/log/xml` |
| 실행물·정리 | 실제 두 imageID/healthy·호스트 포트0·fake-model/SQS 로컬·제품6파일 hash 일치. 각 전용 project 정리exit0/잔여0 | `pair-full-runtime.json`, `cleanup.json`, `full-pair-evidence/` |

새 pair는 공개 API로 생성한 프로젝트 카드 턴의 가드를 거쳐 실제 분석 callback을 조회한다. 두 원본의5링크를limit1로5페이지와 끝 빈 페이지까지 읽었고, SUMMARY-only 안건1개와 양수 끝 위치의 빈 페이지도 확인했다. 승인 항목과 원명제의 혼합 끝점·정확한 판·이유·근거를 callback 원문과 대조했다. 다음 인자는 SQL 원본으로 미리 작성한 대본이다. 모델이 직전 cursor를 읽어 자율 재개한 증거, SUMMARY-only의 여러 긍정 페이지, SUMMARY 탐색 예산·필터 후 빈 검사창의 live 일반성은 아니다. unit의 제어 조합·실패/취소 검사와 서버 서비스 검증은 별도 범위다.

최초 새 pair2FAIL은 제품 실패가 아니라 추가한 검사의 evidence 포장 파싱 오류였다. 실제 callback에서 충돌 끝점이 승인 항목뿐이라는 가정도 틀려 시험만 정정했다. `pair-targeted.json/log/xml`과 `targeted-attempt1-evidence/`를 보존했으며 수정2PASS와 합산하지 않는다. 수정한 정식 실행의 원문8회는 `targeted-attempt2-evidence/`, 판정은 `targeted-adjudication.json`이다. 최종 단위/전체/정적/pair의 서로 다른 SHA를 같은 exact 실행으로 바꾸지 않는다.

P3 한 건은 모델이 최초 호출부터 두 ID 없이 phase=LINKS를 보내면 원본 선택을 생략해 빈 소진 응답을 받는 입력 조합이다. 정적 시나리오이며 실제 모델/이번 대본에서 관측한 품질 결함은 아니다. 설명은 처음 조회의 phase 생략을 이미 안내하므로 추가 방어는 넣지 않고 관측 시 후속 후보로 남긴다. 서버 측도 XML·두 imageID·src 동등성·원시8회를 직접 대조했다(`APP-1159-stage36-integration-check.json`). 실제 모델 선택·재보고 missing 소실·이름 생성 오류·전체spec12·운영 활성화·병합배포는 여전히 별도 미완료 범위다.

## PR #277 마감 전 검증과 전체 리뷰 준비

구현 [PR #277](https://github.com/team-minswon/heymoa-ai/pull/277)은 `dev @ 414f1555` 대상 Draft다. 잔존 PRO-56 브랜치는 PR #261로 이미 병합됐고 이 이슈에 부모는 없다. 설계는 [docs #233](https://github.com/team-minswon/docs/pull/233), 선행 계약은 docs #224@156c1e09 → server #466@a62a68c1이다. 서버의 최종 후보는 b752 대비 plan 참조 한 줄만 달라 code/tests/runtime 입력이 같다. 실제 병합·서비스 배포·운영 prompt 활성화는 실행하지 않았다.

마감 단계에서 검사 넷을 새로 실행했다. exact eca0573f에서 static4, 계약 명시16PASS, 전체pytest5201PASS/기존xfail1/경고12를 확인했다. 전체 첫 실행은 e896에서4750PASS/451setup ERROR였고,55432 포트 점유로 테스트 DB가 시작하지 못했다. 점유 주체는 이후 보이지 않아 원인을 더 특정하지 않았다. 제품·fixture를 고치지 않고 기존 환경변수로 동적 포트와 별도 compose project를 사용해 재실행했다. 원시 실패를 통과로 바꾸지 않는다.

benchmark347PASS와 새 서버 pair103PASS는 마감 단계에서 exact e896로 재실행했다. eca는 artifact HTML만 추가해 src/tests/benchmarks와 의존성이 같다. pair의 AI image는c528, server image는b752이며 최종 후보와의 코드 동등성 범위를 기록한다. 서로 다른 image label/SHA의 실행으로 부풀리지 않는다. 전용 pair는 로그·runtime ID를 보존하고 정리exit0/잔여0이다. 원시는 `/tmp/app1160-final-pr/recheck-e896/`에 명령·SHA·종료 코드별로 남겼다. 아티팩트는 4폭 브라우저·키보드·탭·원문 펼침을 확인했으며, 별도 publish URL 대신 저장소 파일을 PR에 포함했다.

실험 pane의 `baseline-dev414f-01/final-pr-evidence-audit.md`는 변경하지 않은 spec 성공 기준12개를 기존 raw48접점에 대조했다. 판정은 SC01 FAIL(missing 소실), SC06 NOT_RUN(복합 의존 자유 모델), SC07 PASS(코드·경계 회귀 한정), 나머지9개 PARTIAL이다. 최종414f→후보 자유 LLM, 도구 전건 사용 통계, 기존330사례 통합 runtime은 확인하지 않았다. 이름 오류·뒤쪽 정답의 비용 증가와 미계측을 다른 양성으로 덮지 않았다. 현재 PR 본문에12행을 각각 명시하며 병합 준비 완료로 표시하지 않는다.

Claude CLI 분담 점검은 실제 PR base414f와 대상eca의 실행·맥락51파일/조회82파일을 나눠 시작했지만, 두 실행 모두429 `usage_limit_reached`로 종료했다(exit1/is_error=true/valid=false). 각각264.24초·267.51초이고 유효한 지적·합의 결과는 없다. 동일 한도에 대한 재시도1회도2.96초 만에 같은 오류로 끝났다. CLI가 안내한 복구 예정은10월21일22시(KST)다. 이 실패를 P1·P2=0으로 기록하지 않으며 최종 전체 PR 리뷰는 미완료다. CLI 계정 비용 표시는 OpenRouter 제품 실험 원장과 별개다.

실행 정본은 `/tmp/app1160-final-pr/review-orchestration.json`, `review-retrieval.json`, `review-retry1-orchestration.json`과 각 response/result다. 같은 제공자 CLI로 자동 대체하지 않는 교차 리뷰 규칙에 따라 사용자에게 한도/계정 복구 또는 검토 경로 지정을 요청했다. 후속 전체 범위·정확한 대상 SHA·P1/P2 판정은 PR 검토 댓글에 연결하며, 이 준비 기록을 최종 합의로 세지 않는다.

## 12회차 — 사용자 승인 Codex 전체 PR 검토와 P2 수정

사용자가 Claude 한도 실패 뒤 Codex 대체를 명시했다. 서버 작업 pane이 독립 Codex CLI로 실제 PR base `414f1555..808232dc` 전체138파일과 호출 경로를 검토했다. exit0,441.24초, HEAD 동일·clean이며 P1 0/P2 2로 합의하지 않았다. [전문·수용 기록](https://github.com/team-minswon/heymoa-ai/pull/277#issuecomment-6283079189), `/tmp/app1160-codex-final-pr-review/result.md`와 `run.json`을 정본으로 남겼다. 이전 Claude 실패를 성공으로 바꾸지 않는다.

- P2 두 건 모두 수용했다. `d011e99e`는 최근 전사와 화자 현황도 기존 턴 조회 창구의 Task·shield·종료 취소에 포함한다. 최근 전사는 `(note_id, limit)`으로 구분하고 실패도 같은 턴에 다시 읽지 않는다. 턴을 넘는 캐시·새 락·자료 버전·원장은 없다.
- 최종 제품 `f927c1ca`는 성공한 v2 회의 query의 원문과 outgoing 연결 출발 회의를 기존 `read_notes`에 등록한다. 최종 `message_end.refs`로 이어지며 제목을 위한 추가 HTTP는 없다. 실패·역할 거절·v1 헤더 조회와 outgoing의 다른 끝점 헤더는 읽은 원문으로 등록하지 않는다.
- 독립 tester의 테스트 전용 `03df6687`·`14d610f1`에서 제품 src는f927과 동일하다. 관련54PASS×2, 소유 파일 Ruff/format/mypy exit0이다. 외부 고정808에서13FAIL/7PASS, 보조 task 정리 제거2FAIL, limit 키 합침1FAIL, 중간e6의 v1 헤더 등록1FAIL, 중간10의 outgoing 출발 누락1FAIL/실패 음성1PASS를 확인했다. 원시는 `/tmp/app1160-final-p2-tester/`이며 현재 제품을 일시 되돌리지 않았다. 19사례 추가·삭제0이다.

| 재검사 | 실제 대상과 결과 |
|---|---|
| 정적4종·명시 계약·benchmark | exact14d610f1에서 모두exit0, 계약16PASS·benchmark347PASS |
| 전체 pytest | exact14d610f1,5220PASS/기존xfail1/경고12/1658deselected. 기존 포트0·별도 project를 사용했고 실제 DB 포트55004와 건강 상태를 별도 기록 |
| 최종 pair | tests14d610f1·제품f927·serverb752,103PASS/실패·오류·skip0. AI image8799e502·server0a11cecf, host ports0·fake-model·로컬SQS·수정 소스/프롬프트 hash 대조 |

재검사 정본은 `/tmp/app1160-final-p2/`의 각 JSON/log/XML이다. 중간10의pair103도 보존하지만 outgoing 보완 후 실행으로 이월하지 않는다. 실제 모델 실행·의미적 성공 기준 통과가 아니라 코드·Task 수명·근거 전달·실서버 계약 회귀다.

사용자의 rules·과한 검증 재확인 지시에 따라 `writing-code`·`ai-slop`·`contracts`·`security`·`concurrency`를 대조했다. 모델 인자와 원시 서버 응답 경계의 계약 검사는 유지하고, 내부 값을 다시 원본에 검증하는 I/O나 새 인증·검증 계층은 추가하지 않았다. 이번 수정도 기존 조회 재사용과 성공 근거 등록만 복구한다. 최종 독립 전체 검토에서도 이 범위를 확인한다.

숫자 canonical ID `0000000000001`이 기존 `_split`에서 N1로 먼저 해석되는 반례는 base414f에도 같은 순서가 있어 기존 결함으로 분리했다. 외부 원시만 보존하고 일반 회귀·새xfail·제품 수정으로 이번 범위를 넓히지 않았다. spec12의 기존 FAIL1/PARTIAL9/한정PASS1/NOT_RUN1, missing 소실·이름 오류·최종 자유 모델 미실행은 유지한다.

이 기록은 P2 수정·게이트를 마친 최종 전체 재검토 전 checkpoint다. 마지막 회차는 이 문서를 포함한 clean HEAD를 실제 PR base와 대조하고 전문·실행 SHA·잔여 P1/P2·합의를 PR 댓글과 외부 run/result에 남긴다. 기록을 위해 검토 후 HEAD를 다시 바꾸지 않는다. 사용자가 이후 dev 병합과 server→AI 배포를 명시했으며, 최종 합의 전에는 실행하지 않는다.
