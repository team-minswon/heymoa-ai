> **조사 원본입니다.** 2026-11-12 에 조사 에이전트가 dev 브랜치의 커밋 본문 · 문서 · 작업 메모를 읽고 썼습니다. 사람이 검토하지는 않았습니다.
> 같은 날 독립 검증을 여섯 번 했습니다. 1차는 세 부록의 약 225행(발표에 쓰일 수치는 전부)을 출처와 맞대어 6건을 고쳤고, 2차는 1차가 다루지 않은 행 묶음 일곱(보드만 출처인 10-06 ~ 10-10 행, 로컬 관계 실험, 부하 시험, 요약 인계 문서, 09-20 ~ 09-25 작업 로그, 응답 녹음 객체 수, 작업 메모를 인용한 행) 146행을 전부 맞대어 13건을 고쳤습니다. 인용한 커밋 해시와 문서 경로가 실제로 있는지도 확인했습니다. 3차는 남아 있던 커밋 본문 · 문서 · 발행 보고서 출처 행 573개(실험 258, 지시문 230, 검색 85)를 전부 맞대어 약 90건을 고쳤습니다. 대부분 인용문 글자 · 날짜 · 커밋 귀속 · 출처 칸이고, 수치가 출처와 어긋난 것은 소수였습니다. 4차는 출처가 작업 메모 · 보드 · 로컬 폴더뿐이던 행 약 150개와 본문이 스스로 「확인 못 했다」고 적은 행을 출처 파일과 맞대어 16건을 고쳤습니다(수치가 어긋난 행은 없었고 날짜 1건, 인용 2건, 출처 칸 3건, 해소된 자기 진술 10건). 5차는 그 남은 항목을 코드 이력 · PR 본문 · docs 레포 · Linear · Grafana 로 다시 확인했습니다. 관계 프롬프트는 Jev 판정 요청이었음을 코드로 확인했고, APP-1450 측정은 PR #289 본문에서 찾았으며, APP-847 은 지금 운영 로그로 목표 충족을 확인했습니다. 측정된 적이 없는 것으로 확정된 것은 APP-423 · APP-1298 의 효과, APP-514 v3 대 v4 대조, APP-856 운영 단축 폭, `v071` 실행입니다(v071 은 09-17 QMSum 측정이 로컬에만 따로 있습니다). 6차는 남은 항목을 결과 버킷의 작은 파일(정의·manifest·채점·보고서), 로컬 실험 폴더, PR 본문, 배포 실행 기록, 최종 보고서 Docs 로 열어 닫았습니다. 09-17 자리별 기준선·10-17 rerank probe·10-19 삭제 재연결 검증·10-12 OS2 요약 실험의 수치를 버킷에서 찾아 옮겼고, 11-05 실시간 후보 c1·c2 는 units.jsonl 로 조건별 값을 다시 셌으며, 배포 셋은 실행 기록으로 확인했습니다(#312 는 11-10 이 아니라 11-12 배포). 측정된 적이 없는 것으로 새로 확정된 것은 APP-595 요약 손실의 첫 수치, APP-579 의 전후 수치, APP-150·APP-365·v086 의 이후 검증, 09-17 한국어 95세션과 09-29 세 lane 의 품질 수치입니다. Linear APP-423·514·847·856·579 는 보관 포함 검색으로도 조회되지 않습니다.
> 관계 대상 검색 실험(relation pilot)의 날짜는 세 부록에서 09-15 ~ 19, 09-19, 9월 중순으로 다르게 적혀 있습니다. 보고서를 처음 넣은 커밋(`dc91eeae6`)과 본문의 결정 세션 날짜가 2026-09-17 이므로 09-17 로 읽어야 합니다.
> 수치는 출처에 적힌 값을 옮긴 것이고 다시 재지 않았습니다. 인용하기 전에 각 행의 출처를 확인해야 합니다.
> 「작업 메모」는 저장소 밖의 작업 기록을 가리키고, `fr-results` · `heymoa-experiments` 는 측정한 기기의 폴더입니다.
> 정리한 본문은 [report.md](report.md) 에 있습니다.
> 4절 「S3 버킷 현황」의 실행 수는 2026-11-12 의 추가 업로드를 반영해 고쳤습니다. 지금 로컬에만 있고 `lanes/` 에 없는 실행은 `e006` · `e007`(끊긴 실행)과 scratch 폴더뿐입니다.

# HeyMoa AI 실험·벤치마크 연대기 (2026-07-21 ~ 2026-11-12)

읽기 전용 조사 결과다. 기준은 heymoa-ai `origin/dev`(2026-11-12, `84430e11d`), 로컬 실험 폴더(`~/heymoa-experiments`, `~/Projects/HeyMoa/fr-results`), 보드 노트(`.sticky/`), 작업 메모(`~/.claude/projects/-home-min-Projects-HeyMoa-heymoa-ai/memory/`), 결과 버킷의 읽기 전용 목록이다. 모든 수치 옆에 출처를 달았고, 출처에 수치가 없으면 「수치 없음」, 추론이면 「추정」이라고 적었다. 기간 넷을 나눠 조사해 합쳤으므로 표가 기간별로 이어진다. 10-10 ~ 10-12 는 두 기간에 걸쳐 일부 행이 겹친다(회의 간 연결·실시간 안건).

약어(전 구간 공통): `ONT/` = `docs/archive/ontology/`, `ISS/` = `docs/issues/`, `ADR/` = `docs/decisions/`, `MEM/`·메모 = 작업 메모 폴더, 보드 = `.sticky/`, docs = `../docs` 레포 `origin/main`, `R/` = `docs/reports/`, `FR/` = `~/Projects/HeyMoa/fr-results/`, `LOG` = `.sticky/40-최종보고서-벤치마크.log`, S3 = 결과 버킷 접두사.

## 1. 실험 체계의 변천

한 줄로 줄이면 이렇다. pytest eval 게이트와 합성 골든셋(07-22) → Langfuse 데이터셋·스코어(07-25 ~ 08-10) → 별도 레포 heymoa-ontology 의 회차 실험과 계측 규약 `REGULATIONS`·`NUMBERS`(08-18 ~ 09-02) → 제품 코드를 직접 부르는 `benchmarks/` 패키지와 데이터셋·카세트 규격(PRO-46, 09-10 ~ 09-15) → S3 결과 버킷과 `docs/reports/` 발행(09-14 ~ 10-01) → 구독 모델 teacher-student 루프와 판정 두 계열(09-18 ~ 10-06) → 레포 밖 실험 홈 `~/heymoa-experiments` 과 S3 `experiments/` 보관(10-10 ~ 10-26) → Langfuse 제거·프롬프트 버전 DB·lab 벤치마크(PRO-59, 10-13 ~ 10-15) → 영어 벤치마크(10-22 ~ 10-30) → 정답 단위 대조·tune/holdout·판정 세 계열 다수결·단계 확장을 쓰는 최종보고서 벤치마크(APP-1501, 11-02 ~ 11-09).

현재 실행기의 모양은 `docs/design/experiments.md` 가 정본이다. 실험 유형 셋(`probe`·`baseline`·`comparison`), 모드 셋(`replay`·`record`·`live`), 실험 이름별 USD 상한과 기계당 원장, `grade`·`rules`·`verify-judge`·`report`·`paired`·`judge-agreement`·`publish` 명령, 결과 자동 업로드가 거기 있다.

### 1-1. 2026-07-21 ~ 09-28

| 날짜 | 체계가 어땠나 | 왜 바뀌었나 | 출처 |
|---|---|---|---|
| 07-22 | `tests/eval` pytest 게이트. 합성 전사 6개 + 규칙 판정, `-m eval` 명시 때만 과금 실행 | 실제 녹취는 개인정보, 프롬프트 작성자가 데이터셋을 쓰면 잘하는 것만 물음 → Codex 의뢰 | `6e3ebf5de`, `docs/llmops/eval.md`, `golden-dataset-brief.md` |
| 07-23~26 | 챗봇 6 케이스, 실물 검색 eval(질문별 기준선), ragas judge 추가 | 가짜 벡터·대역으로는 검색이 깨져도 초록. substring 은 패러프레이즈 환각을 못 봄 | `2d818ae50`, `191bf3c5b`, `28323d253` |
| 07-25 → 08-10 | 골든셋을 Langfuse 데이터셋·스코어로 이관(APP-131), 드리프트 검출 동기화(APP-387) | pass/fail 만으로는 프롬프트 수정의 델타를 못 봄. 안 올리면 옛 케이스로 도는데 경고가 없었음 | `ad2eb45f1`, `e1390a7aa` |
| 07-31 → 08-04 | `tests/evaluation` 로 이동, 판정 모듈화, 실패도 캐시(`Once`), 키 없으면 skip 아닌 실패 | CI 가 없어 eval 이 유일한 회귀 방어. 한 케이스가 규칙 수만큼 재과금(7번) | `61a6548e9`, `5416c3562`, `docs/llmops/eval.md` |
| 08-18 | heymoa-ontology 별도 레포에서 회차 v1~v70. 하루에 v33~v51, 결론 뒤집힘 열 번 남짓 | 원인이 거의 계측기 → `REGULATIONS.md`(계측 규약)·`NUMBERS.md`(인용표·철회표) 제정 | `ONT/REGULATIONS.md`, `ONT/NUMBERS.md`, `ONT/experiments/README.md` |
| 08-19~21 | 회차 규격 `vNNN-날짜-축-변형/`(config·manifest·report 0~6절), 사전등록 일곱 칸, 띄우기 전 검사 아홉, 비용 원장 한도 $50, legacy 동결 | "한 회차 = 한 질문 = 한 판정선"(v43 에 절 14개가 쌓임) | `ONT/experiments/README.md`, `ONT/MAPPING.md`, `openai-cost-ledger.json` |
| 08-25~26 | 제품 코드를 커밋에 고정해 부르는 live 재생(`live_experiment.py`, 표본 해시, `--repeats 2`) | 규격 밖 탐침 19회차에서 파일 겹쳐 쓰기·오독으로 재실행 4번 | `ONT/experiments/README-live-probes.md`, `ONT/NUMBERS.md` §21.9 |
| 09-02 | v090: 논문식 보고서, 블라인드 짝비교 시트, 파일럿 3회, 달러·토큰 상한, Bedrock qwen | 구조 지표가 판정선이 못 됨(#9 폐기) → 사람 짝비교로 | `ONT/experiments/v090-…/report.md`, v082·v083 report |
| 09-10 | **`benchmarks/` 패키지 첫 등장**(APP-559): 제품 코드 직접 호출, 서버·모델 httpx transport 만 교체, 데이터셋·카세트 규격, import-linter 계약 셋. `datasets/`·`docs/design/experiments.md` 도 이날 | ontology 스키마를 AI 에 옮기는 흐름에서는 실험과 제품의 동일성을 보장 못 함 | `ce1b1a40c` |
| 09-11 | ontology 데이터셋 17개·AMI 171 회의 이관, 과거 회차를 `docs/archive/ontology/` 읽기 전용으로. 조건별 정책 덮어쓰기·해시 기록 | 본문은 커밋 금지(`datasets/store/` 는 이관 명령이 생성) | `cdd84ce02` |
| 09-14 | 예산 원장·판정자 채점(1~5 등급)·비교 보고서(APP-561). PRO-46 dev 착륙 | 과금 실행을 요청 전에 막고 실비를 정본으로 | `ca5f9554f`, `128d0f490` |
| 09-14~15 | S3 결과 버킷(영구 보존·SSO 전용), `storage` 업로드, 판정자 카세트, `docs/reports/` 자리 첫 등장, `benchmark` 마커 | 결과 보관과 재현(manifest 지문) | `MEM/app-595-benchmarks-bucket-and-progress.md`, `d4b7cecdd` |
| 09-19~25 | 선생님(구독 SDK)-학생(luna) 루프, 레포 밖 `~/heymoa-experiments/`, 탐색/실험 구분, 연기 시험 → 작게 3회 → 회차, 부호 검정 | 학생 1회차 숫자로 조건 넷을 "가를 수 없었다". 과금 없이 구조를 먼저 닫기 | `ISS/APP-600-…/experiment-charter.md`, `worklog.md` |
| 09-28 | 실회의 재생(12·95 세션)을 단계 검증 관문으로 | 단위 테스트는 대역이라 실제 배치·지연을 못 봄 | `MEM/app-736-single-migration-real-meeting-validation.md` |

### 1-2. 2026-09-29 ~ 10-12

| 날짜 | 체계가 어땠나 | 왜 바뀌었나 | 출처 |
|---|---|---|---|
| 09-29 | 실험 모델 출처에 Codex 구독을 추가(`exp: 모델 출처 선택`), 같은 날 Codex 대역을 공식 Python SDK 로 교체 | 게이트웨이 크레딧이 바닥나 구독을 최대한 쓰기로 함 | exp/meeting-analysis-layers dbe9a8ada · exp/meeting-modules-m7 f76022d1f · 메모 experiments-prefer-subscription-models.md |
| 09-29 | 평가·재검증을 사람 확인 없이 끝까지. 사람 자리는 계열 둘 이상 일치·주입 반응·회차 재현으로 대신 | 사용자: 비즈니스 요구의 taste 가 아직 없어 최선의 추정 기준선을 만드는 단계 | 메모 evaluation-without-human-gate.md |
| 09-29 | 세션 여럿의 병렬 실행 제한(서브에이전트 단위 테스트 `-n 4`, 부하는 한 번에 하나) | 세션 셋이 동시에 돌다 메모리 폭주로 전부 끊김 | 메모 parallel-agents-memory-blowup.md |
| 09-30 | 지표 판정 뒤 결과물을 펼쳐 읽는 단계(렌더러·표시 검사)를 파이프라인에 추가 | 지표 통과 뒤 펼치니 표시·내용 문제 넷이 나옴 | 메모 inspect-real-outputs-in-pipeline.md · exp/meeting-modules-dev 0c791ea76 |
| 10-01 | 구독 학생 gpt-6-luna·판정 gpt-6-sol 로 교체. 판정은 Codex sol + Claude 두 계열, gemini-2.5-flash 는 옛 비교용 | 운영 모델이 5.6-luna → 6-luna 로 바뀜. gemini 가 Opus 정답지와 58% 일치 | exp/meeting-modules-dev 3d36068fa · commit 3a7817d03 · 메모 judges-codex-gpt6sol-and-claude.md |
| 10-01 | 게이트웨이 키 분리(실험 키 한도 30달러, 운영 키 따로). 전체 예산 $15, 유료 호출은 금액을 먼저 말하고 승인. 크레딧은 전부 소진 뒤 충전, 녹음 모드로 이어 돌림 | 10-01 18:07 옛 계정 소진. 하루에 $10.6 사용. 10-03 확인 때 사용액 $22.23 | 메모 openrouter-experiment-key.md, experiment-budget-15usd.md, gateway-credit-spend-then-report.md |
| 10-01 | 실험 상한 45분·회의 서너 개, 20분마다 확인, 착수 전 dev 확인 | v1 이 6시간 걸렸고 모델 교체는 옆 세션이 이미 dev 에 넣은 뒤였음 | 메모 experiments-timebox-and-check-dev.md |
| 10-01 | 빅 스텝: 이상 구조를 전면 구현한 뒤 크게 한 번 잼. 켬이 기본, 답을 본 뒤 기대값·정규식을 넓히지 않음 | 이슈별 순차 검증이 느리고 「작은 측정 → 현행 회귀」 패턴이 반복됨 | 메모 big-step-ideal-then-test.md, ideal-on-by-default-no-score-hacks.md |
| 10-01~02 | 채팅: 보류 셋(holdout-40, 튜닝에 안 씀)과 합본(pool-129 → 177 → 201) 두 층. 보고서를 `docs/reports/chat/` 에 발행(첫 두 건) | 비교 기준 `n_min` 100 이상, 긴 회의 보강 24케이스 추가. 케이스를 본 뒤 튜닝한 셋과 가르기 위함 | `docs/issues/APP-764-agent-execution/docs/experiments.md` · `docs/reports/chat/20261001T*` |
| 10-02 | 채팅 판정자를 gemini 게이트웨이에서 Codex 구독(`--judge-source codex --grades-only`)으로 | gemini 채점이 상한 0.6 USD 에서 멈춤. Codex 는 무료 | `docs/reports/chat/…pool201-829/report.md` · 메모 app-764-landed.md |
| 10-06 | 회의 간 연결: teacher-student 루프(학생 luna·teacher sol·판정 Claude Sonnet, 전부 구독). 작업 큐·잠금·부호 검정 비교, 번역 표본(AMI·ICSI·ParlaMint-ES), 조정용·확인용 분리 | 운영 승인 0건이라 라벨이 없고 비용 0 으로 많은 회차가 필요. sol 이 teacher 라 판정은 다른 계열로 | 메모 cross-meeting-teacher-student-loop.md · exp/cross-meeting-links a0852b161, ed87e1ad5 |
| 10-09 | 판정 자를 「5% 절대값」에서 「teacher 와의 격차」로 | 운영 고유 강한 연결이 43건이라 5% 미만을 증명할 분모가 없음 | 보드 `50-실험-현황/02-기준선.md` |
| 10-10 | 도입 기준: 다섯 표시나 루브릭에 쓰이는 호출만, 추론 강도 medium 까지. 결론 마감 10-10 15:00 | 화면에도 채점에도 안 쓰이는 호출이 비용만 늘림 | 메모 adoption-criteria-five-displays.md, pro-36-conclusion-deadline-1010.md |
| 10-10~12 | 실험 코드는 태그(exp/cross-meeting-links-1010), 기록 본문은 S3, 보고서 폴더만 dev 에 squash. 틀린 보고서는 고치지 않고 정정 보고서를 따로 발행 | 회차가 커밋 없이 돌아 재현 근거가 태그 하나뿐. 발행한 보고서는 고치지 않는 규칙 | 메모 pro-36-issue-structure-and-branches.md · commit 6a838cc2a, 826d1e03a |

### 1-3. 2026-10-10 ~ 10-31

| 날짜 | 체계가 어땠나 | 왜 바뀌었나 | 출처 |
|---|---|---|---|
| 10-10 | 실험 전에 설계·자·지시문을 한 문서로 고정하고 Codex 독립 리뷰(설계 v2 는 7회)를 거친 뒤 돌림. 판정 기준은 Sonnet 3 + sol 1 의 B-cubed, 「천장 대비」 표기 | 하룻밤에 자를 네 번·정의를 세 번 바꿔 회차가 매번 무효가 됨 | 보드 `70-실시간-안건/03-일지.md`·`08-최종-리포트.md`, 메모 `live-linking-node-without-jev.md` |
| 10-10 | 운영 후보의 추론 강도 상한 medium. 10-17 부터는 「비열등한 가장 낮은 강도」, 호출별 지연 p50·p95 를 함께 기록 | 비용보다 속도, 안건 확정은 none 90% > medium 87·89% | 메모 `effort-cap-medium.md` |
| 10-13~15 | PRO-59 lab 벤치마크 결정: 프롬프트를 ai DB 버전 테이블로(APP-1082), Langfuse 제거·Grafana 계측(APP-1083), lab 레포 등록(APP-1087) | Langfuse 한도·이중 정본, lab 에서 빠르게 벤치마크할 수단 없음 | 메모 `pro-59-lab-benchmark-decisions.md`, 커밋 `c44c6e6a8`·`9f57e9cf4`, 보드 `92-참고/01-PRO-59-lab-벤치마크.md` |
| 10-15 | 반복은 구독 Codex(`--role sn`)로 무료, 결선만 운영 경로(`--role gw`, OpenRouter·strict·60초) | 구독 경로에서 이긴 한 호출 구조가 운영 경로에서 60초를 넘겨 무너짐 | 메모 `production-equivalence-before-adoption.md` |
| 10-15 | 상용화 기준을 「관대한 자 95%, 배포 90%」로, 엄격한 자는 바닥선 57%로만 | 엄격한 자는 판정자끼리 일치(~63%)가 천장이라 구조적으로 못 닿음 | 메모 `production-bar-95-lenient.md` |
| 10-16 | 실험 도구를 세션 scratchpad 에서 `~/heymoa-experiments/live-agenda/tools/` 로, 트랙별로 S3 `experiments/live-agenda/<트랙>-<날짜>/` 에 보존 | 세션 재시작 때 scratchpad 가 사라짐 | 메모 `agenda-track-loop-state.md`, S3 `agenda-track-1015`·`relation-track-1016` |
| 10-16 | 실험 모델 호출을 OpenRouter + `HEYMOA_EXPERIMENT_KEY` 로(판정·정답 생성은 구독 유지) | Codex 결과는 지연이 운영과 비교 안 되고 모델도 달라 품질 판단이 뒤집힌 적 있음 | 메모 `experiments-prefer-subscription-models.md` |
| 10-17~18 | 사전등록 + 예산 원장(누적 상한, 전송 전 예산 거절, 영수증) + 무효 회차 보존 + S3 증거 패키지 SHA 대조 | 유료 실험을 제품 코드 비교에 쓰면서 비용·무효 원인을 추적해야 했음 | `docs/issues/APP-604-final-summary/plan.md` §7~8 |
| 10-20 | 부하 시험 자산(k6 열린 모델, 완료 프레임까지 확인) 신설 | 기능 통과와 처리 용량은 다른 질문, 202 는 완료가 아님 | loadtest `report.md` §2 |
| 10-21~26 | 관계 실험이 날짜 붙은 로컬 홈(`relation-*-2026MMDD`)으로: `manifest.json`·`protocol/`(지시문·평가표 버전)·`results/`·최종 보고서, 개발/검증 분리와 구성 동결 뒤 검증 열람 | 답을 본 뒤 정답·기준을 바꾸지 않기 위해 | 로컬 `relation-recovery-20261021/manifest.json` 외 |
| 10-22 | 로컬 실험 홈 일곱을 S3 `experiments/_archives/*-20261022.tar.zst` 로 묶어 보관(relation-recovery 3,047MB 등). 10-25~26 은 `*-archive-*` 폴더에 tar + manifest + 원격 검증 | 로컬 정리와 영구 보존(추정) | `s3-relation-audit-20261026/bucket-inventory.json`, 로컬 `relation-archive-20261025/` |
| 10-22~23 | 같이 쓰는 기계 규칙: 무거운 실행은 한 번에 하나, `flock ~/heymoa-experiments/heavy.lock` 로 채점을 직렬화 | 다른 세션과 동시 부하로 끊긴 적 있음 | 메모 `shared-machine-light-runs.md`, 로컬 `en-chat/grade.sh`·`en-summary/grade.sh` |
| 10-22 | 영어 데이터셋 일군 등록(`ami-en-live-gold-*`, `live-pool-en-*`, 10-25 `ami-en-meeting-gold-*`·`chat-agent-pool-en-201`), 한국어 번역 셋(tr-v1) | PRO-59 영어 벤치마크(번역 → 윤문 → 기준선 → 이상 구간 → 개선) | `docs/archive/2026-10-21-english-benchmark-project-report.md`, S3 `datasets/*-en-*` |
| 10-23 | 외부 AI 무보관 강제, 실험의 운영 복원 DB 읽기·운영 회의 입력 업로드 삭제(APP-1372) | 운영 데이터를 실험에 쓰지 않기로 | 커밋 `d6b752203` |
| 10-23~25 | 채택 문턱을 사전에 정함: 두 회차 평균이 기준선 평균보다 +3%p, 부작용 +1%p 이내, 두 회차 같은 방향 | 기준선 두 회차가 2.7%p 벌어져 한 회차로는 문턱과 잡음을 못 가름 | `docs/reports/live/20261025T024500Z-…/report.md` |
| 10-29 | 전체 파이프라인을 진짜 모델로 재는 방법(짝 compose + 실험 키 override) | 벤치마크는 단계별로만 돌아 연결 확인 수단이 없었음 | 메모 `full-pipeline-paid-pair-run.md` |

### 1-4. 2026-11-01 ~ 11-12

| 날짜 | 체계가 어땠나 | 왜 바뀌었나 | 출처 |
|---|---|---|---|
| 11-02 | 예산 $15 → 이 일 한정 **$300**, 판정 모델 여럿의 다수결 허용, 절대 점수보다 개선 전 커밋 대 현재의 전후 비교 | 프로그램 최종보고서(11-09 마감) 제출용이라 「효과」와 「근거」가 필요 | 메모, .sticky/40-…md |
| 11-02 | 운영 회의 셋까지 벤치마크 버킷에 올림(APP-1372 규칙의 예외), 워크트리 heymoa-ai-exp-final-report | 사용자 선택 「전부 올림」 | 메모 |
| 11-02 | 파일럿은 Codex 구독($0)으로 섹션당 회의 3~4개 → 본 실행은 OpenRouter 유료 | 방향·크기만 먼저 확인 | LOG 15:16, FR/e001 definition.yaml |
| 11-02 | 운영 회의 42개를 **tune-29 / holdout-13** 으로, 채팅 풀 201 을 holdout-61 고정 부분집합으로 가름. 지시문은 tune 에서만 고치고 holdout 두 회차 같은 방향일 때만 채택 | 전체 201 이 90분 상한에 끊김, 과적합 방지 | LOG 17:27, artifact.html, 1c20e89f7 |
| 11-02 | 실험 정의에 질문·판정선·표본 하한을 사전 기록(criteria) | 사후에 기준을 고르지 않게 | R/…/definition.yaml criteria |
| 11-02 | 실시간 채점 = **정답 단위 대조**(핵심 담김·일부 담김·틀린 명제·종류 일치, units.jsonl). 배치 등급(gemini)은 초반 기준선에만 병행 | 배치 등급은 on/off 차이를 못 가름(3.39 대 3.40) | FR/e008 grading.json, R/live 보고서 지표 표 |
| 11-04 | 판정 **세 계열**(Codex gpt-6-sol · gemini-2.5-flash · claude-sonnet-5) 단위별 중앙값 다수결 + 쌍별 가중 κ. 재채점 폴더 접미사 `-gemini`·`-sonnet` | 한 계열로는 9:6 p=0.61 을 못 가름. Codex–Sonnet κ 0.48~0.68, gemini 는 5점 몰림 | LOG 11-04, FR/tools/majority.py |
| 11-04 | 접미사 `-g2`(gold-v2 재대조, units-v1.jsonl 보존)·`-v2`(기대 수정 뒤 재채점) | 정답 언어 결함·낡은 채팅 기대를 고친 뒤 같은 기록을 다시 판정 | FR/e008-…-g2, FR/e011-…-v2 |
| 11-04 | 후보 비교는 **같은 실행 안의 기준선 조건과 회의별 짝 비교**(부호검정) | 실행이 다르면 같은 조건도 0.28~0.34 로 흔들림 | benchmark-must-match-production-shape.md |
| 11-04 | 실시간 배치 6줄 → 2줄(이름 `b2`) | 운영 게이트는 평균 1.7줄 | LOG 11-04, f6813393f |
| 11-04 | 키 월 한도 $100 「다 쓰고 보고」, 무거운 실행 병렬 2개·메모리 3/4 초과 시 memguard 가 종료 | 일정 압박, 같이 쓰는 기계 | 메모 |
| 11-05 | SSO 만료 → e035 이후는 `BENCHMARK_RESULTS_BUCKET=` 비우고 로컬(fr-results)에만 | 결과 버킷 접근 불가 때 run 이 시작을 거부 | 메모 11-08, benchmark-cli-silent-pitfalls.md |
| 11-06 | **9월 코드 기준선** 브랜치 exp/sept-baseline(09-30 커밋 위에 정의·배치 2줄), `sept-*` 실행 | 전후 비교의 「전」을 같은 표본·같은 정답으로 | exp/sept-baseline log, FR/e039 |
| 11-06~09 | 공개 셋 **단계 확장** s1(5회의×7셋) → s2(10~30) → s3(40~60) → s4(새 원천 60), 자동 스크립트 stage.sh | 단계마다 흐름·비용 확인 뒤 넓힘 | FR/stage-s1~s4.log, FR/tools/stage.sh |
| 11-07 | 실패 배치 재시도 3회, 재실행 이름 `-retry-` | 배치 하나 실패로 회의 전체가 빠짐 | 4b976d2c2(11-07), #304 squash aca4ab9c2(11-08) |
| 11-06~09 | 절대 성능 실행은 실시간=정답 대조만(판정자 없음), 요약=Codex 한 계열 + 영어는 sol·Sonnet 핵심 이해 판정 | 표본이 커져 유료 계열 판정을 줄임(추정) | R/ 보고서 「판정자」 줄, experiments.md 채점 절 |
| 11-08~09 | 발행 보고서 폴더만 dev 로: #306 14개 → #310 7개 추가(11월 합계 21) | 레포 규칙(exp/* 에서 발행, 폴더만 squash) | 18656b0bd, 7c47a589b |
| 11-09 | 연결 지도 정의서(같은 줄기·갈래·바로 앞 단계·무관) + 두 계열 일치만 정답, 갈린 것은 애매로 따로 | 안건 연결을 한 번도 재지 않았고 기존은 대리 지표 | FR/links-map/definition.md, #308 |

## 2. 실험 목록

### 2-1. 2026-07-21 ~ 09-28

출처 약칭: `ONT/` = `docs/archive/ontology/` · `ISS/` = `docs/issues/` · `ADR/` = `docs/decisions/` · `MEM/` = 작업 메모 폴더(`~/.claude/projects/-home-min-Projects-HeyMoa-heymoa-ai/memory/`). 전부 `origin/dev` 기준. 커밋 해시는 heymoa-ai. ontology 회차(v…)는 heymoa-ontology `4e2f86a` 에서 옮긴 아카이브이고 **자기 그래프로 잰 값이라 제품 코드 수치와 직접 비교하지 않는다**(`ONT/README.md`).

#### 7월

| 날짜 | 실험·캠페인 이름 | 물음 | 설정(데이터·표본 수·모델·판정) | 결과(수치·분모) | 결정 | 출처 |
|---|---|---|---|---|---|---|
| 07-22~ | 분석 골든셋 첫 실행 (pytest eval) | 요약 프롬프트가 규칙을 어기나 | 합성 전사 6개(Codex 작성, 프롬프트 열람 금지), 규칙 판정(`must_mention` 등), 실제 모델 | 실패 3건, 전부 기대값 오류(`rollback`↔`롤백`, `30초` 필드 오지정). 실행 날짜 수치 없음 | 대체 표기 배열 허용, 명제를 "요약에 남는가"로 이동 | `docs/llmops/eval.md` 「첫 실행에서 걸린 것」, `docs/llmops/golden-dataset-brief.md`, `6e3ebf5de` |
| 07-23 | 챗봇 품질 eval 6 케이스 | 근거 준수·거절·멀티턴·잡담 무시·도구 선택 | 6 케이스, 실제 OpenAI, 규칙 판정, codex 7라운드 리뷰 | 수치 없음 | 게이트로 채택 | `2d818ae50` |
| 07-24 | APP-149 실물 임베딩 검색 eval | 청킹·임베딩·코사인 검색이 맞나 | 골든 워크스페이스(노트 6 + 밖 노트 1, 질문 10), 실물 pgvector + OpenAI 임베딩 | 기준선 top-1 hit 8 / miss 2 (10 질문) | 비율 하한 대신 **질문별 기준선**(hit 이던 질문이 깨지면 실패) | `191bf3c5b`, `docs/llmops/eval.md` |
| 07-26 | APP-150 ragas faithfulness 도입 | substring 이 못 보는 패러프레이즈 환각 | ragas Faithfulness·ResponseRelevancy, 문턱 0.7/격차 0.4 잠정 | 키 없어 미실행(캘리브레이션 불가). 골든 채점 2종은 skip(APP-179) | 도입(둘 다 0.7 게이트). AnswerRelevancy 는 07-31 에 한국어에서 못 갈라 게이트에서 제외(`d258afae0`) | `28323d253`, `ISS/APP-150-…/decisions.md` |
| 07-28 | 운영 checkpoint 커넥션 장애 실측 | 채팅이 왜 멈췄나 | 프로덕션 1건(소켓 Send-Q 1059바이트) | 952초 정지 → 안정화 인자 넷 뒤 첫 턴 17초(이후 8초는 다른 조건이라 효과로 안 셈) | 풀·keepalive·tcp_user_timeout·check 넷 유지 | `ADR/2026-07-28-checkpoint-connection-stability.md`, `ISS/APP-192-…/decisions.md` |

#### 8월

| 날짜 | 실험·캠페인 이름 | 물음 | 설정 | 결과 | 결정 | 출처 |
|---|---|---|---|---|---|---|
| 08-03 | APP-319 채팅 지연 층별 계측 | 60~135초 턴이 어디서 나오나 | Langfuse `total_seconds` 점수 299건 전수, 상위 12건 | p50 6.1 · p90 44.9 · p99 134.7 · 최대 536.1초. 60~135초 대역 17건. 느린 채팅 턴은 전부 도구 2~7회, 첫 토큰 비중 1~14%. 캐시 적중 0.57~0.81 | "첫 토큰을 줄이면 준다" 전제 기각 → 도구 왕복 쪽 후속(APP-365) | `ISS/APP-319-latency-breakdown/findings.md` (`c66bbe159`) |
| 08-03 | APP-333 faithfulness 문턱 재설정 | 0.7 이 판정을 뒤집나 | 합성 쌍 6회 실측 | 근거대로 답 1.00×5·0.50×1, 환각 답 0.00×6. 같은 프롬프트 3회 PASS·0.67·PASS | 문턱 0.7 → `HALLUCINATION_FLOOR` 0.4(두 분포의 골) | `ISS/APP-333-eval-judgment/spec.md` |
| 08-04 | APP-367 gpt-5.6-luna 전면 이관 | luna 로 옮기면 eval·지연이 어떤가 | 골든 eval 전체, gpt-5 대 luna | eval 113초(기준선 559.8초, 4.9배) · 실패 0·110 통과(기준선 실패 8·104 통과) · 분석 한 건 3.1–9.3초 · 채팅 첫 토큰 0.9–2.4초(gpt-5 1.9–4.8초) | luna 이관, 섹션 예산 12초 | `ISS/APP-367-luna-migration/artifact.html` (`4a1c48637`) |
| 08-04 | APP-352/372 eval 범위 확장·진단 회차 | 안 재던 자리(meeting 채팅·provider·다회 도구)가 통과하나 | 케이스 추가, 실패 캐시(`Once`) | 새 실패 13건 → 지시문 수정 뒤 2건(원인 판정자, APP-373). 수집 1,068건 | 인사이트 지시문을 금지→지시+예시로 | `5416c3562`, `d55c2fadc` |
| 08-06~10 | APP-365 도구 왕복 전수 분석 | 느린 도구 턴의 시간이 어디 가나 | Langfuse `tool_roundtrips>=2` 채팅 trace 43건, 모델 호출 없음 | 도구 실행 0~3%, 모델 호출 72~99%. 42/43 "모델 호출 느림", 1건 승인 대기(536초 중 300초). 모델 호출/도구 중앙값 1.88 (gpt-5 33건 53.3초·2.00, luna 10건 10.0초·1.68) | 오케스트레이터 `parallel_tool_calls=True`. **eval 로는 미검증** | `ADR/2026-08-06-parallel-direct-tool-calls.md`, `ISS/APP-365-tool-roundtrips/findings.md` |
| 08-18 | ontology v33~v51 하루 (legacy, 미이관 회차 포함) | S3 실시간 지식층 PRD 게이트·검색·kind·이탈·루브릭 | 57 세션 `s3-full-armA` 등, 참조 `J7`(LLM 생성) | NUMBERS §2~§12: 핵심 둘 정밀 59.9~66.2%(J7 대비) · 재현 82.8~88.3% · `#1c` F1 0.521 · `#5` p95 5.08초(8,201 호출, 4초 초과 12.6%) · pg_trgm > 2-gram +0.039~0.083 · 루브릭 자기 κ 범위 0.913/지지 0.878/가치 0.603/자립 0.486 (56줄) · 사람 둘 회의록 일치 22.4% | 하루에 결론 뒤집힘 열 번 남짓 → REGULATIONS·NUMBERS 제정 | `ONT/NUMBERS.md` §1~§12, `ONT/REGULATIONS.md` |
| 08-18 | v43 revision-taxonomy | `value_changed 383` 이 결정 번복인가 | 11/57 세션, 적용 전이 258, 후보 27 전수 손 판정 | 잡음 7 · 축 갈아타기 12 · 사실 갱신 6 · 번복 2 (2/258 = 0.8%) | "383" 철회(run_id 를 조인 한쪽에만 건 오류) | `ONT/legacy-experiments/v43-…md`, `ONT/NUMBERS.md` §0·§14 |
| 08-18 | v49 record-vs-state | `to_value=None` 이 값 삭제인가 | 마지막 전이가 value→None 인 줄 52 | 값을 실제로 잃은 줄 0/52 | "값 삭제 113" 은 종류가 아님 | `ONT/legacy-experiments/v49-…md` |
| 08-18 | v50 hedge-overfit | HEDGE 목록이 일반화되나 | 30 세션 앞 15/뒤 15, 후보 27·42 | 손 목록 14.8%(4/27) → 홀드아웃 2.4%(1/42). 포함 규칙 22.2% → 21.4% | HEDGE 버림, "재현 94%" 철회 | `ONT/legacy-experiments/v50-…md` |
| 08-18 | v51 containment-guard | 포함 규칙이 잡는 것이 맞나 | 32 세션, 15건 전수 읽기 | 정밀 9/15 = 60% → 가드 붙여 9/11 = 82% | 가드 포함 규칙 채택 | `ONT/legacy-experiments/v51-…md` |
| 08-18 | v52 gate4-unmeasurable | `#4` 미통과 7/69 를 믿을 수 있나 | armA·fromto 57 세션, 0 호출 | 7/69(10.1%) 대 5/30(16.7%), 95% 구간 전부 겹침. VIEWER 줄은 전 줄의 2.7% | "미통과" → "측정 불가". `#4b`·`#4c`(181/2,012 = 9.0%)로 대체 | `ONT/legacy-experiments/v52-…md`, NUMBERS §3 |
| 08-18 | v53 screen-reproducibility | 같은 회의 두 번이면 화면이 재현되나 | armA·fromto 57 세션, 근거 자카드 ≥0.5 | 화면 재현 하한 28~30% (다시 뜨는 줄 62% × kind 일치 77% × …) | 문턱은 제품 결정으로 넘김. 제목 두 번 바뀜(프롬프트 탓 → 철회) | `ONT/legacy-experiments/v53-…md`, NUMBERS §13 |
| 08-18 | v54 fact-flip-crossread | 다른 것이 표현인가 사실인가 | 무작위 20 + 표적 그물 둘(17·96 후보) | 무작위 0/20(95% [0,16%]), 표적 31쌍에 1건. 헤지 변화 모집단 1~2%(표적 안 18%) | 사실성 문제 아님(한계 절). 18% 인용 금지 | `ONT/legacy-experiments/v54-…md` |
| 08-18 | v55 reversal-holdout | 번복 3/540 이 전 코퍼스에서도 그런가 | s3-fromto 57 세션, 뒤 25 세션 후보 37 전건 손 판정 | 번복 1/823 = 0.12% [0.02, 0.69]. 축 갈아타기 15/37, 사실 갱신 15, 잡음 4 | 번복 이력 화면 기각. (09-01 정정: 세션당 0.04·회의당 0.085) | `ONT/legacy-experiments/v55-…md`, NUMBERS §14 |
| 08-18 | v56 meeting-type | AGENDA 결론이 강의 세션에 끌렸나 | armA 57 (강의형 12·비강의 45), 인접 통제 | 강의형 K=5 t=1.13 · K=10 t=−0.59, 비강의 t=1.26·1.59. 세션 21% 가 AGENDA 44% | AGENDA 재순위 어디서도 안 삼. "6.2~6.8배" 철회 | `ONT/legacy-experiments/v56-…md` |
| 08-18 | v57 prompt-vs-model | 화면 흔들림의 주범이 프롬프트인가 모델인가 | 공통 15 세션 재실행(rerun15), 538~540 줄 | 같은 프롬프트 하한 31%(재현 67% [63,71]) 대 다른 프롬프트 28~29%. 프롬프트 몫 −3.2%p | 프롬프트 몫 0, 흔들림은 모델. "33줄이 70% 바꿈" 철회 | `ONT/legacy-experiments/v57-…md`, NUMBERS §15~§18 |
| 08-18 | v59 server-items | 배포 서버 `meeting_items` 와 겹치나 | 서버 항목 370(note 23/42), 겹치는 20 노트 | 근거로 닿음 ACTION 85%(123/145)·DECISION 89%(98/110)·OVERVIEW 90%. kind 일치 41%(51/123)·32%(31/98) | 밖에서 온 두 번째 판으로 사용 | `ONT/legacy-experiments/v59-…md` |
| 08-18 | v60 outside-benchmark | 우리 참조 대비 값이 밖에서도 서나 | 서버 항목 355, 20 노트 | 상위 10 덮개 53.8%(J7) 대 59.4%(서버). 핵심 둘 정밀 64~65% 대 38.7% | 덮개 논지 유지, 정밀 64~65% 는 "우리 참조 대비" 병기 | `ONT/legacy-experiments/v60-…md`, NUMBERS §19 |
| 08-20·08-31 | 조각 종결률 코퍼스 지형 | AI Hub 가 우리 전사를 대표하나 | 우리 전사 11,240행 88세션 / AI Hub 표본 2,500 / 08-31 덤프 | 우리 20.9%(2,347) · AI Hub 0.0% · live 트랙 20.8%(11,864행 132세션) · analysis 트랙 0.02%(5,273행 24세션) | AI Hub 는 깨끗해서 대표 못 함. 차이는 전사기가 아니라 트랙 | NUMBERS §20 |
| 08-21 (마감 08-24) | v072 schema·fact-edges | fact edge 직접 출력이 근거 회수를 올리나 | QMSum 회의 35·chunk 390·요청 780(Batch), test 244질의 top-12, gpt-5.6-luna | macro recall@12 event-only 16.53%(1,242/13,322) 대 fact 0.28%(22/13,322), −16.25%p. contract error 10 대 377. BM25 13.38%·random 2.89%. 실비 $0.583 | fact-edge 팔 기각(단 계약 오류 차이라 인과로 일반화 안 함) | `ONT/experiments/v072-…/report.md`, `openai-cost-ledger.json` |
| 08-21 | v075 schema·record-hub-leakage | Record 허브 2-hop 이 다른 회의를 끌어오나 | QMSum 244질의, 합성 project, BM25, 모델 호출 0 | 누출 질의 scope-property 235/244(96.31%) 대 hub 188/244(77.05%); 행 73.02% 대 60.79% | 허브 기각(절대 누출 ≠ 0), `record_as_node=false` 유지 | `ONT/experiments/v075-…/report.md` |
| 08-21 | v076 schema·bitemporal | 덮어쓰기 대 이중시간 보존 | 합성 시나리오 240(패턴 6×40), probe 480, 호출 0 | overwrite 0/240·probe 240/480, append-bitemporal 240/240·480/480 | append-only 이중시간 유지 | `ONT/experiments/v076-…/report.md` |
| 08-22 (재측정 08-31) | 프롬프트 캐시 적중률 | 캐시가 걸리나 | Langfuse 프리필 집계 → 게이트웨이 직접 호출 | 08-22 읽기 64,496/2,144,833 = 3.0%. 08-31 동시 3개 65.8% = 계단식 65.8% = session_id 65.8%(2회 반복) | 계단식 fan-out·라우팅 키 처방 폐기, 채팅 이력 접기만 남김 | `MEM/prompt-cache-hit-rate-is-3-percent.md` |
| 08-24 | v073 semantic-taxonomy-readiness | 6개 회의 유형에서 taxonomy 가 재현되나 | meetings-sessions-88, AI 단일 판정 유형화(gpt-5.6-sol 계획) | 포함 35/88: brainstorming 12·interview 12·planning 9·retrospective 2·negotiation 0·operations 0. API 지출 $0 | quota 미충족으로 유료 Batch 미제출(대기) | `ONT/experiments/v073-…/report.md`, `data-card.md` |
| 08-25 | 탐침 kind 온톨로지 긍정 정의 (golden) | 긍정 정의 19줄을 더하면 좋아지나 | golden 22건 × 반복 5 × 2팔 = 220 실행, gpt-5.6-luna/LOW, heymoa-ai `edf40f3` | base 81/110(73.6%) 대 onto 78/110(70.9%). 부정 29/50 → 41/50, 긍정 52/60 → 37/60 | 현 문안 불채택(맞바꿈). 앞선 1·2차 실행 무효 | `ONT/experiments/probe-ontology-golden.md`, `…-edf40f3.json` |
| 08-25 | 탐침 통일 Delta 스키마 replay (A·A2·B1·C1) | 스키마 통일로 실제 회의에서 무엇이 달라지나 | meetings-sessions-88 층화 8세션·발화 1,578·cycle 628, `918abb2` 대 `edf40f3` | drop 24 → 1·5 (`INVALID_LINE_SOURCE` 20 → 0). 델타 313 → 498·501, 빈 cycle 55% → 39%, 입력 3,331 → 2,396 tok. 복제 폭: 델타 0.6%·후보 4.5%·INSIGHT 6pt | 판정 안 함(탐침). 복제 폭 위에 판정선을 둔다 | `ONT/experiments/replay-probe-live-B1.md` |
| 08-25~26 | live classifier 탐침 19회차 (A~F24) | 단일 호출·캐스케이드·후보 칸·enum·role | 같은 8세션, 규격 밖(사전등록 없음) | 캐스케이드 link 실행률 66%(추정 38%)·생산 cycle 3,658 대 1,822ms; 후보를 캐시 접두사로 86% → 68%; enum 5→23→41 캐시 읽기 0; role 게이트로 명제 17/467 유실; 24칸 updates 77 → 64 | 단일 호출·상수 스키마·role 은 라벨·12칸 유지 | `ONT/experiments/README-live-probes.md`, NUMBERS §21.6, `ISS/APP-452-context-classifier/adopting-single-call.md` |
| 08-25 | cache-probe-probe5 | 캐시가 걸리는 최소 고정 prefix | 4팔 × 2호출 | prefix 1,235 → 2번째 캐시 1,224/1,261; 1,139 → 1,200/1,237; 827 → 0(본문 4,931 이어도 0) | 1,024 토큰 문턱 확인 (해석은 추정) | `ONT/experiments/cache-probe-probe5.json` |
| 08-25~26 | v082 schema·live-single-floor | 구조 지표로 팔 차이를 읽을 수 있나 | 같은 8세션, `eb52155`, 같은 조건 2회 | 잡음 바닥: 델타 3.9%·후보 8.8%·INSIGHT 8.1pt·modelMs 5.1%. cycle p95 2,662/3,155ms(<4,000). 캐시 71.7%(1,365,040/1,904,478). #9 대응률 61.5%/59.3% | 통과선 #9 판정에서 제외(사전등록 20%p 초과) | `ONT/experiments/v082-…/report.md` |
| 08-25~26 | v083 schema·live-delta-pairing | `created` 를 delta 단위로 고쳐도 분류가 그대로인가 | 같은 8세션, `9e3f8da`, 2회 + 사람 30건 | 고유 318 = 짝 318(전 320 대 544). 구조 지표 전부 바닥 안. 사람 「좋다」 14/29 = 48.3%, 거절 16 중 STT 6 | 판정선 둘 통과. INSIGHT 자르지 않음. 48.3% 는 분류기 점수 아님 | `ONT/experiments/v083-…/report.md`, NUMBERS §21.5·§21.8 |
| 08-25~26 | v084 index·aihub-clean-control | 낮은 점수가 전사 탓인가 | AI Hub 8세션·발화 1,465, `02bda53`, 2회 | 빈 cycle 41.9% → 7.9%; 델타 734·760; RESOLVE 7·8; drop 1/1,494 | 부분(사람 30건 미완). `answers` 사문 주장 기각 | `ONT/experiments/v084-…/report.md` |
| 08-25~26 | v085 state·silent-cycles | 침묵이 지연인가 손실인가 | 두 코퍼스 × 복제, `bc055a5` | 침묵률 우리 40.1%·42.5%(252·267/628), AI Hub 7.9%·8.4%. 「있다는데 안 냄」 66/252(26.2%)·77/267(28.8%). 되찾음률 네 팔 0.0% | 주 지표 기각(상수). 프롬프트 두 자리 수정 `bd5a93f` | `ONT/experiments/v085-…/report.md` |
| 08-25 | v086 schema·creates-branch | 수정한 프롬프트가 손실을 줄이나 | 같은 8세션 `bd5a93f` | 628 호출 전부 APIError(계정 소진), 델타 0 | 무효. 수정은 미검증 처치로 남음 | `ONT/experiments/v086-…/report.md` |
| 08-26 | ontology 실비 원장 | — | 원장 schema v2, 한도 $50 | v072 $0.583 · v082 $0.706 · v083 $0.703 · v084 $0.753 · v085 $1.386 · v086 $0. 재생 6,584 호출 $3.55, 합 $4.13(탐침 19회차 미집계) | — | `ONT/experiments/openai-cost-ledger.json`, NUMBERS §21.9 |
| 08-31 | APP-517 전환 전 기준선 | 게이트웨이 전환 뒤 대조할 값 | 분석·검색 골든 + 08-28 실회의 로그 cycle 10건 | 68 passed·2 failed·16 skipped(44.7초). 검색 hit 8/miss 2 그대로. live cycle 평균 2,435ms(n=10), 모델 1,809ms, 캐시 읽기 81.9%(20,916/25,552) | 판정식 "실패 2건 제외 68건 유지" | `ISS/APP-517-transition-baseline/report.md` (`2e307e5d1`) |
| 08-31 | APP-518 `require_parameters` 실 eval | 게이트웨이 계약이 맞나 | 채팅 eval 실행 | 도구 호출 전부 404 (`parallel_tool_calls` 신고 provider 5/396). 검사 2,181개·codex 5회차는 0건 | 외부 계약 변경은 eval 실행을 판정에 포함 | `MEM/eval-catches-what-code-review-cannot.md` |

#### 9월 (~28일, 경계 포함)

| 날짜 | 실험·캠페인 이름 | 물음 | 설정 | 결과 | 결정 | 출처 |
|---|---|---|---|---|---|---|
| 09-01 | APP-520 게이트웨이 전환 판정 | 전환 뒤 기준선과 같은가 | APP-517 과 같은 명령 + 채팅 골든 대조군 | 분석 68/2/16 동일(42.3초). 채팅 실패 전환 전 9·9, 검색 블록 뒤로 11·10·10, 되돌림 9·9·9. live 모델 p50 1,991ms(n=20)·캐시 99.9%. 짝 4 failed → 3 failed. 누적 $0.318 | `1c02ba6`(검색 블록 이동) 되돌림 | `ISS/APP-520-gateway-cutover/report.md` |
| 09-01 | 세션≠회의 재집계 · 화자 세션 24 | 분모가 회의인가 | TSID 시각으로 노트 매핑 | 88 세션 = 37 노트, 57 세션 = 27 노트(노트당 2.1). `server-speaker-sessions-24`: 세그먼트 5,273, 화자 붙음 5,131(0.973) | "회의당 0.04" 철회(세션당). n<100 은 게이트·인용 금지 | NUMBERS §0·§14·§22 |
| 09-02 | v090 통합 구조 v1 대 현재 | 계약·프롬프트·창 인용 묶음이 나은가 | server-meeting-replay-sessions-61 중 4세션(549 cycle), qwen3-235b(Bedrock), 판정자 1명 40쌍 블라인드 | 짝비교 승률 0.515(처치 17·기준 16·무 7). CORRECT 3 → 31, 드롭 10.2% → 6.8%, minutes-miss(0.65) 81 → 92/122. 약 $2.25(상한 $3) | inconclusive. 다음은 구조가 아니라 명제 정의·형태 | `ONT/experiments/v090-…/report.md`, `manifest.yaml` |
| 09-03 | APP-554 references 기준선 | references 문법이 smoke 를 망치나 | 공개 smoke 20 케이스 × 5회차, luna/none, OpenRouter | 실패 5(base)·8·5·6·5(effort medium). references 4/14·4/20·4/18. 캐시 92~100%. 10 케이스가 회차마다 뒤집힘 | "기준선보다 안 나빠짐" 통과. effort `none` 유지(지연 2.5 → 3.3초) | `ISS/APP-554-live-inner-cleanup/docs/eval.md` |
| 09-04 | APP-539 철회 기준선 세 판 | RETRACT 가 왜 안 나오나 | `meetings-retraction-cases-60`(대본 8·발화 240·양성 20·음성 40), luna, 판마다 5회 다수결 | 미발생률 base 1.00 → rule 0.40 → prompt 0.05. base 는 CLOSE 71 중 68 이 `INVALID_EVIDENCE_ROLE` 로 버려짐. 음성 남발 0/40. 뒤집힘 16~17/20 | 원인은 프롬프트 문턱이 아니라 규칙. 오표적 3·4건은 후속 | `ISS/APP-539-retraction-threshold/docs/eval.md`, `rounds.jsonl` |
| 09-08~09 | APP-461 프롬프트·렌더 벤치 | 프롬프트 변경의 토큰·렌더 비용 | 30 rounds × 20 calls, tiktoken 추정, 프롬프트 13·스키마 4, 모델 호출 0 | 예: `meeting/relations` 스키마 413 → 539 토큰. `quality_measured: false` | 품질 미측정 명시 | `ISS/APP-461-project-analysis/prompt-benchmark.json` |
| 09-10 | 안건 ADR 실측 | 실시간 AGENDA 를 믿을 수 있나 | 실측 회의 6개 | 안건 있던 3개는 명제 100% 가 안건 아래. 관계 없는 마지막 묶음 기준선 0.23. 분모 수치 없음 | 시작 선언만 AGENDA, 첫 15 발화 창 밖은 버림 | `ADR/2026-09-10-agenda-is-user-set-topics-are-summary-output.md` |
| 09-12~14 | APP-561 자리별 과금 스모크 (PRO-46) | 실행기·예산·판정자가 끝까지 도나 | 자리 넷, 케이스 1·2·4개, 판정 gemini-2.5-flash | 호출 357회, 실비 $0.73, 결함 5 수정. 09-12 gemini 정수 enum 스키마로 18단위 전부 결측. AMI 판정 맥락 약 2만 2천 토큰이라 $0.50 상한에서 63단위째 정지 | 등급 1~5 + 태그, 판정자 검증(잡음 바닥·주입·앵커). 기준선 전량 채점은 보류 | `ca5f9554f`, `MEM/gemini-integer-enum-tool-schema-empty-args.md`, `MEM/app-561-smoke-done-pending-landing.md` |
| 09-14~15 | APP-595 평가 체계·데이터셋 10종 | LLM 판단 지표(요약 손실·관계·환각)를 어떻게 재나 | 데이터셋 meeting-edge-27·meeting-proposal-22·meeting-project-relation-26·project-summary-24 등, 판정 프롬프트 Codex 4회차 | 수치 없음(구현·리뷰 기록만) | 라이선스로 안 거름, 단일 → 작은 표본 → 벤치마크 확장 | `d4b7cecdd`, `ISS/APP-595-…/docs/dataset-selection.md`, `MEM/app-595-benchmarks-bucket-and-progress.md` |
| 09-15 | APP-600 S1 smoke 1→2→4 | 후보 bundle 이 expectation 을 통과하나 | `synthetic-live-power-226`, provider record | 실행 7/7, expectation 5/7(smoke 4 는 2/4). 실비 $0.00327 | `REDESIGN_REQUIRED`, holdout 미개봉 | `ISS/APP-600-…/experiment-report.md` |
| 09-15 | APP-600 retrieval pilot | 어느 검색 lane 이 후보를 찾나 | 24 질의(합성 14 + 한국어 10), 후보 500(TC39 distractor 476), 임베딩 7종 | Recall@6: pg_trgm 1.000(MRR 0.828) · OpenAI small 0.917 · E5 1.000(0.858) · Qwen3 1.000(0.861). RRF 가 강한 lane 에서는 MRR 하락 | 배선 확인용, "결합은 항상 이득" 기각 | `ISS/APP-600-…/retrieval-pilot-report.md` |
| 09-17 | APP-600 관계 pilot | 관계 호출 설계 | 합성 11노트·명제 79·질의 35, luna none, 35질의×2회 280 호출 약 $0.07 | 초안 본문 질의 hit@8 +14.5pt. 모델 초안에서 관계 재현 0.74(analysis 없음) → 0.50(analysis 있음); 정답 초안은 0.76 → 0.79. 반복 일치 0.80. 캐시 0(입력 약 900 tok) | analysis 칸 제거, e5+Kiwi trigram RRF | `ISS/APP-600-…/relation-pilot-report.md` |
| 09-17 | live-korean-curated-95 (b·c·d) · live-parallel-smoke | 실제 한국어 회의 95세션의 조건 없는 기준선 녹음(`definition.yaml` 조건 `baseline` 하나) | `meetings-sessions-161-curated` 95 세션, 세션 동시 6 → 3 | 원장 기준 이 계열 $11.5. b 90/95(사용량 못 읽어 중단)·2,902 호출 $2.07, d 95/95·3,319 호출 $2.29. 품질 수치는 측정·기록된 적 없음(확정): 버킷 폴더에 채점 파일이 없다 | — | `ISS/APP-600-…/findings.md:3554`, 브랜치 `exp/live-sessions-161` (`7e8e6e47d`·`8e59be6f0`) |
| 09-17 | chat-golden11 외 자리 스모크 (meval/mrel/msum-edge27, mrel-prop22, prel-projrel26, psum-projsum24) | 자리별 벤치마크 첫 기준선(`definition.yaml` `kind: baseline`) | 채팅 11 케이스 13턴(luna) + gemini 채점. 나머지 자리는 합성 셋(edge-27·proposal-22·project-relation-26·project-summary-24), 판정 gemini-2.5-flash, 코드 `7e8e6e47d` | chat-golden11 23 호출 $0.0076, 채점 73 호출 $0.0369. 등급 평균(1~5, S3 `grades.jsonl` 재집계): 회의 관계 edge27 3.36(190)·prop22 3.58(57), 회의 요약 3.72(185), 회의 평가 2.99(78, 사례 25/27), 프로젝트 관계 4.35(26), 프로젝트 요약 3.25(65, 사례 20/24). 제품 실비 $0.009~0.046, 판정 실비 $0.025~0.29 | 발행 보고서 없음(`report.md` 없음). 이후 비교의 기준선으로 쓰인 기록 없음 | `ISS/APP-764-agent-execution/docs/experiments.md` §3, S3 `lanes/{meeting_evaluation,meeting_relation,meeting_summary,project_relation}/runs` |
| 09-17~18 | E1 kind-definition (e001) | 조인 정의(B)가 kind 를 조이나 | `synthetic-live-power-226` A/B | B 가 226건 내내 원장 변경 0(중단 규칙 한 줄이 CREATE 를 막음). 2,494 호출 $3.55, 캐시 69%, cycle 당 5.52 호출 | A/B 무효 → E4 로 재실행 | `ISS/APP-600-…/overnight-report.md` §3, `experiment-charter.md:199` |
| 09-18 | E2 feature-derivation (e002) | 자질을 묻고 kind 를 파생하면 | 같은 226건 | ISSUE 56 → 84%, 2급 −11%p. 1,640 호출 $2.20, 캐시 75% | "등급 이동", 1회차라 가를 수 없음 | `overnight-report.md` §10, `experiment-charter.md:200` |
| 09-18 | E4 kind-definition-fixed (e003) | 고친 조인 정의 | 같은 226건 | 1급 81.6 → 55.9%(문턱 8.7%p) · ISSUE 46.7 → 0.0%(0/45) · 케이스당 항목 3.10 → 0.96. 1,281 호출 $1.66(다른 자리 $2.30 기재) | 기각 | `overnight-report.md` §9, `experiment-charter.md:201`, `mistakes.md:650` |
| 09-18 | 운영 덤프 검토량 집계 | 사람이 봐야 할 양 | 운영 덤프 로컬 SQL(모델 전송 없음), 회의 11개 | 1,647 명제 중 1급 348 → 근거 1개 178. 한 회의 302 → 66 → 43(−87%). INSIGHT 800(48%). 원장 변경 2,717 중 RETRACT 0 | 점수 축은 둘(1급·근거 수) | `overnight-report.md` §1·§2 |
| 09-18~19 | 하드 케이스 프롬프트 조건 넷 | 조건이 오검출·짝 재현을 바꾸나 | `hardcase-live-ko-12`(하드 발화 42) | 기준선 오검출 7.1%(3/42)·짝 재현 78.6%(33/42). 같은 조건 3회 오검출 1·3·1 / 1·3·4. 기준선 4회차 34·29·31·29 (/42) | 넷 다 "가를 수 없었다". 회귀 판정 셋 철회 | `experiment-charter.md`, `overnight-report.md` §10, `MEM/baseline-needs-same-run-count.md`, `mistakes.md:1162` |
| 09-19 | 평가 셋 감사 | 가져온 셋을 분모로 쓸 수 있나 | 문형 빈도·표면 단서 z 검정 | `general-live-ko-30`: 559/706 발화(79%)가 한 문형, 단서 103. `synthetic-live-power-226`: 단서 163, 토큰 하나로 라벨 결정 109 | 두 셋 모두 회귀 셋에서 제외 | `MEM/borrowed-eval-sets-need-own-checks.md`, `MEM/eval-set-needs-prior-art-first.md` |
| 09-19 | 배치 크기 곡선 (선생님, g8) | 배치 몇 줄이 손댈 명제를 줄이나 | g8 8 케이스, 선생님(구독 SDK), 회차 깊이 맞춘 부호 검정 | 손댈 명제 6줄 7.59 · 4줄 7.00(p=0.42) · 3줄 6.33(p=0.00028) · 2줄 6.88. 배치 3 대 기준 8–0(p=0.008) | 배치 3 채택 후보(09-25 에 조건부로 정정) | `ISS/APP-600-…/README.md` |
| 09-19 | 종류 정의 수정 · 리트리버 회차 넷 | 정의·후보 순서가 지렛대인가 | g8 24 쌍 / 긴 회의 | 종류 충돌 8.4 → 4.7% 인데 손댈 양 9–5(p=0.42). 리트리버 넷 음성 → 색인이 대역(surface 0·semantic None)이라 축 하나만 잰 것 | 정의 추가 수정 중단. 리트리버 결론 범위 축소 | `README.md`, `MEM/benchmarks-shortlist-index-is-a-stub.md` |
| 09-20 | e5 관계 천장 측정 | 운영 관계 프롬프트가 선생님 골든을 맞히나 | 합성 명제 50건대(문서에 50·55 혼재)·골든 97 간선 | 재현 92.8~95.9% / 정밀 74.4~78.8%(두 회차), 옛 정책 74.2%. CHALLENGES 5/5 | 어휘 조건들 "판정할 수 없다"로 닫음 | `experiment-charter.md`, `worklog.md` 09-20 |
| 09-20~25 | D1(묶어 묻기)·D2(한 호출) | 호출 2회 상한을 구조로 지키나 | g8 8 케이스, 선생님 — D1 3회차·D2 유효 1회차 | D2: 호출 1.00, 명제 75(D1 65·배치3 59), 손댈 명제 0승 8패(p=0.008) → 기각. D1: 1.83·1.88·1.88, 2회 초과 0%, 배치 3 대비 3승 5패(p=0.727) | 배치 3 + D1 채택(09-25 사용자) | `worklog.md` 09-24·09-25 |
| 09-20 | SDK 한도 사망 | — | 큐가 9 회차를 계속 돌림 | 전부 빈 회차(`out-base3` 23/50 오류 등) → `*.void-sdk.jsonl` | 무효 처리 | `worklog.md` 09-24 |
| 09-25 | 표면형 축 `relsurf` | 실물 표면형 축이 차이를 내나 | g8, 3회차 | 손댈 명제 4승 3패 무1(p=1.000), 간선 4.42 대 3.88 | 축 안 켬, 리트리버 구간 마감 | `worklog.md` 09-25 04:43 |
| 09-25 | 학생 확인 (stubase 대 stuone) | 구조가 학생에서도 서나 | g8, luna, 각 3회차 | 호출 1.78·1.83·1.81·초과 0%(기준 3.2~6.5%). 손댈 명제 5승 3패(p=0.727). 커버리지 35~41% → 57~61%. 만든 명제 학생 10.08 대 선생님 8.67(p=0.004). $0.98 | D1 채택 근거 보강 | `worklog.md` 09-25 09~10시, `MEM/app-600-student-check-done.md` |
| 09-25 | loop E2: 관계 없이 배치 3 대 6 | 게이트만 낮춰도 되나 | g8, 학생, 각 3회차, $0.37 | 만든 명제 9.00 → 10.17(p=0.049), 종류 고칠 것 1.21 → 1.62(p=0.003) | 관계 없으면 게이트를 낮추지 않음 | `worklog.md` 09-25 12:00 |
| 09-25 | E1-1 운영 게이트 재생 | 운영 배치가 실제로 몇 줄인가 | 한국어 95 세션·19,705 발화, FakeClassifier(호출 0) | 150/15: cycle 6,923·평균 2.85줄·1줄 29%·TIME 83%. 300/40: 3,335·5.91줄 | 실험 "배치 6" 은 운영에 없던 모양 | `worklog.md` 09-25 12:20 |
| 09-25 | E1-2 실제 회의 게이트 3종 | 게이트를 올리면 학생이 덜 만드나 | 12 세션·1,927 발화, luna, 2회차, 골든 없음 | 발화당 명제 150/15 0.488·0.472, 300/40 0.356·0.345 (11승 1패, p=0.006). cycle 952 → 465. 비용 합 $7.3 | 게이트 상향 → ADR 300/20 | `worklog.md` 09-25 13:00·14:00, `ADR/2026-09-29-live-batch-gate-without-relations.md` |
| 09-25 | Codex 선생님 팔 (sol·terra) | Codex 가 선생님 자리에 서나 | g8, sol low 12회차·terra medium | 만든 명제 sol 13.46 대 학생 9.00(0승 8패, p=0.008), terra 11.7. 관계 팔: 2회 초과 29~45% → 0%, 커버리지 38~45% → 70~72% | Codex 선생님 갈래 접음 | `worklog.md` 09-25 13:30·14:20 |
| 09-25 | 필터 탐색 (답변 규칙 + Jev) | 과잉 생성을 거를 수 있나 | 학생 g8 12회차 명제 936(지울 것 441·살릴 것 495) + 실제 12 세션 | 답변 규칙: 지울 것 31% 제거·살릴 것 4% 손실. Jev AUC 0.81. 확정 칸 순도 53% → 77~84%. 실제 회의(150/15) 717 중 확정 120·검토 334·버림 263 | 필터·검토 필요 칸 도입 승인 | `worklog.md` 09-25 14:10·14:30, `MEM/live-overgeneration-filter-and-gate.md` |
| 09-28 | Jev 관계 판정 A/B · 기준 검증 | 관계 판정을 Jev 로 옮길 수 있나 | g8 3회차씩, 문턱 0.5·0.3 / 936 판정 | 지연 p50 250ms·p95 330ms(LLM 2~4초), 간선 13~20 → 문턱 0.3 에서 32~37. luna 판정 AUC 0.684 대 Jev 0.809, 근거 바꿔치기 0.91 → 0.05(60건 전부), 부정형 물음 0.652 | 잠정 가능. 09-29 정정: 하네스 후보 키 겹침이라 배포 경로 값 아님 | `worklog.md` 09-28·09-29 |
| 09-28~29 (경계) | APP-736 전후 실회의 재생 | 재구성이 과잉 생성을 줄이나 | 12 세션 × 조건마다 3회차, 실제 색인 | 명제 747 → 437(12–0), 비슷한 쌍 41 → 17, 호출/cycle 1.79 → 1.00. DECISION 29 → 11(Jev 필터) | 필터 물음 재작성. 게이트 300/20(4세션 재생에서 시간 상한 25초일 때 배치 대기 p50 25.4초·체감 p95 32.3초 → 목표 p95 30초에 맞춰 20초) | `MEM/app-736-before-after-replay.md`, `ADR/2026-09-29-live-batch-gate-without-relations.md` |

### 2-2. 2026-09-29 ~ 10-12

약어: 메모 = `~/.claude/projects/-home-min-Projects-HeyMoa-heymoa-ai/memory/` 의 작업 메모 파일, 보드 = heymoa-ai `.sticky/`, docs = `../docs` 레포 `origin/main`, S3 = 실험 결과 버킷의 lane 이름(본문은 못 읽음). 학생 = 고치는 대상 모델, 판정 = 채점 모델.

| 날짜 | 실험·캠페인 이름 | 물음 | 설정(데이터·표본 수·모델·판정) | 결과(수치·분모) | 결정(채택/기각/어떤 코드·프롬프트 변경으로 이어졌나) | 출처 |
|---|---|---|---|---|---|---|
| 09-29 | APP-736 Jev 물음 재작성(오프라인)과 after-q2 재생 | Jev 필터가 진짜 결정·할 일을 버리는데 물음 문장으로 고칠 수 있나 | 실제 회의 12세션, 조건마다 3회차 재생. 오프라인은 같은 96건 재판정, g8 골든 대조. 블라인드 판정 1회차, 새 조건은 조건을 알고 판정 | 전후(150/15·LLM 관계 → 150/30·답변 규칙·Jev): 명제 747→437(12–0), 비슷한 쌍 41→17(10–0), 호출/cycle 1.79→1.00, 간선 701→483(11–1). 필터가 DECISION 29→11, 진짜 결정·할 일 18(정밀 43%)→12(63%). 물음 재작성 AUC 0.69→0.90, 진짜 잃음 10→7/51, 지울 것 거름 14→33/45, g8 AUC 0.78 그대로(commit 76193f23. 메모는 0.77). after-q2 3회차: 진짜 결정·할 일 29→36(3–1, p=0.63), 명제 437→470(10–1) | 종류별 기준 반영(76193f23), kindwise4·5 채택(「이 팀의 것인가」 축, 인사이트만 넓힘). 결정 기준은 같은 96건으로 고쳐 과적합 위험이라 재생으로 검증. #197 로 dev 착륙 | 메모 app-736-before-after-replay.md · commit b65308886 · 로컬 `~/heymoa-experiments/student/app736/` |
| 09-29 | 실시간 배치 게이트 300/20 결정 | 관계를 끈 배포에서 배치 게이트를 얼마로 둘까 | 한국어 12세션 두 회차 재생(09-25 E1-2), 실제 회의 4세션 재생(시간 상한 25초) | 300/40 이 150/15 대비 11승 1패(p=0.006), 명제 27% 감소. 150/30 대비 10승 2패(p=0.039). 4세션에서 토큰 300 은 거의 안 참: 배치 대기 p50 25.4초·p95 25.9초, 체감 p95 32.3초 | 게이트 150/30 → 300/20(체감 p95 30초 목표에 맞춤). 10-02 APP-775 로 게이트 한 벌로 통합 | `docs/decisions/2026-09-29-live-batch-gate-without-relations.md` |
| 09-30 | 실시간 열린 시도 가드(부하 계산) | advisory lock 이 동시 cycle 을 얼마나 막나 | 부하 하네스(표본·회차 수치 없음) | cycle 약 5초 중 96%가 모델 호출, DB 약 0.1초. 동시 회의 100건이면 처리량 수요의 32%, cycle 간격 약 62초 | lock 을 열린 시도 가드로 교체(APP-766, #199) | `docs/decisions/2026-09-30-live-open-attempt-guard.md` · commit d2f2e993d |
| 09-29~30 | 회의 뒤 모듈 시제품(M2 군집·M3 해석·M4 설명)과 현행 기준선 — modules-smoke, modules-r1..r3(+codex) | 관계로 주제를 묶는 것이 나은가 | AMI 20회의 × 3회차(60회의), 학생 Codex 구독(gpt-5.6-sol), 판정 sol + Claude 블라인드. 요약 손실 = 사람 요약 항목별 yes/partial/no | 관계로 묶으면 군집 F 가 세 회차 모두 2.4~4.7%p 낮음. 관계 종류를 더할수록 낮아짐 | 관계로 묶기 기각. 관계는 해석에만 붙이는 스위치로(기본 끔) | docs `…/PRO-48…/spec/APP-603/spec.md` · 브랜치 exp/meeting-analysis-layers, exp/meeting-modules-dev(4d8f304d1, f1f410934) · S3 lanes/meeting_modules |
| 09-30 | 안건 경계 조건 셋(개수·어휘·모델) — norel, modules-tm 등(이름 대응은 추정) | 주제 경계를 무엇으로 정하나 | AMI 60회의(20×3), 우리 회의 3회의 블라인드 내용 판정 | 모델 경계 대 개수 자르기: Pk −0.10(50승 6패), 군집 F +6.1%p, 주제 수 7.4(정답 8.3). 우리 회의 섞임 6곳 대 14곳, 개수 자르기 응집도 1.77/3. TextTiling Pk 0.43~0.56 대 개수 0.39. 최종 조합 Pk 0.236~0.253, WindowDiff 0.295~0.315(개수 0.390·0.418) | 모델 안건 경계 채택. TextTiling·개수 자르기 기각. 짧은 구간 하한 3(우리 회의 과분할 67→27 안건) | docs APP-603 spec · exp/meeting-modules-dev(bad2a18a1, 1c103a9ad) |
| 09-30 | 주제 상한·병렬 경로 품질 — cap10/cap12/cap15, concl, synth, final | 안건별 병렬 해석이 현행 한 호출 요약보다 나쁘지 않은가 | AMI 60회의, 판정 sol + Claude 블라인드, 사전 기각선 5%p 비열등·세 회차 재현·앞뒤 절반 분할·첫 시도 실패 1% | 상한 12 병렬 대 현행: sol −0.6%p [−2.1, +0.9], Claude −0.7%p [−1.7, +0.3]. 최종 조합: sol −0.1%p [−2.2, +1.9], Claude −0.3%p [−1.6, +0.7]. 결정·할 일만: Claude −1.9%p·sol −3.0%p(구간 0 걸침). 종합 병렬 +0.2%p [−1.4, +1.9](58회의, 2회의 제외). 관계 해석 ON 대 OFF −0.2%p [−1.8, +1.5] | 상한 12·결정 종합을 해석과 동시·관계 OFF 기본 채택(APP-603 #203 305ebc774, 정책 `agenda_summary`). 결론 거르기(conclusion_kinds) 기각 | docs APP-603 spec · `docs/issues/APP-603-agenda-summary/plan.md` · 메모 app-603-agenda-summary-plan.md |
| 09-30 | 동시 실행·시간 — conc8/conc12/conc16, fast, fix | 명제 수백 개 회의가 1분 안팎에 끝나나 | Codex 학생. AMI 20, 우리 회의 15(명제 27~356개) 한 회차. 순차 실행 26회·단위 3,810개 | 동시 16: AMI p50 64~71초, 우리 회의 p50 108초·p95 162초(300개 이상 세 회의 111·149·162초), 단위 실패 0. 동시 6 이면 우리 회의 p95 304초. 첫 시도 실패율 0.03%. 현행 AMI 운영 모델 p50 35초·p95 59초 | 동시 16 채택. 운영 p95 1분 안쪽은 「Codex 가 약 3배 느리다」 비율 추정이고 운영 모델 실측은 10-03 에도 없음 | docs APP-603 spec · S3 lanes/meeting_modules |
| 09-30 | 명제 폭발 — ours-scale/ours-final/ours-fast/ours-fix | 현행 경로가 큰 회의를 끝내나 | 우리 운영 회의 15(연속 20회 데이터셋에서), 같은 Codex 모델 | 현행: 명제 80개 이상 14회의 전부 GENERATION_TIMEOUT. 병렬 경로: 15회의 모두 성공. 도입 결정 25개(명제 356개 회의) | 병렬 경로 채택. 도입 결정 상한 7. 큰 회의의 병목은 RELATIONS 로 APP-601 몫 | docs APP-603 spec · exp/meeting-modules-dev(8a0e946d3) |
| 09-30~10-01 | 결과물 펼쳐 읽기와 전수 검토 | 지표가 통과한 요약이 읽히나 | AMI 20(두 경로)·우리 회의 15 를 다섯 비즈니스 목표로 원문 대조. 내용 감사 161문장 | AMI 문제 136건 중 89%가 두 경로 공통, 새 구조만 7%. 우리 회의 문제의 69%는 입력 명제가 이미 틀림, 요약이 만든 것 21%. 명제 번호 누출 42/161. AMI 안건 4개가 주제 7개로 보임 | 렌더러·표시 검사(명제 번호·대체 주어·자투리·조각 모순·lead 상한) 추가(0c791ea76). 「실 결과물 읽기」를 파이프라인 단계로. 원인의 70%인 실시간 분류는 APP-773 으로 | docs APP-603 spec · 메모 inspect-real-outputs-in-pipeline.md |
| 09-29~30 | 회의 사이 선·명제 운명·프로젝트 줄기(M5·M6·M7) — series-m7-r1..3, series-dev-r1..3, replay-series-*-s12 | 회의 쌍의 선후·연관과 명제 운명을 낼 수 있나 | Node.js TSC 시리즈·우리 연속 20회, 계층 Leiden, 학생 Codex | 우리 회의 연결 판정 36건 중 5건 틀림, 「해결」 판정 3건 모두 틀림. 나머지 수치 없음 | 보류. 독립 정답부터 세우기로 하고 APP-604·606 으로 넘김 → 10-06 PRO-36 으로 이어짐 | docs APP-603 spec 「범위 밖」 · exp/meeting-modules-m7(e68b59bf9, 6d9adee14) · S3 lanes/series_modules |
| 09-29~30 | 실시간 입력 workflow·관계 재생 — live-input r1..r3, series-live-input, relation_replay 4회, meeting_current 6회 | 모듈 시제품에 실시간 lane 산출을 입력으로 물릴 수 있나, 운영 명제로 관계만 다시 만들 수 있나 | 수치 없음(커밋 메시지뿐) | 수치 없음 | 실험 기반 정비. Codex 대역을 공식 Python SDK 로 교체(f76022d1f) | exp/meeting-modules-dev(9cac90a9a, 87b065435, ff4148bbe) · S3 lanes/live_input, relation_replay, meeting_current |
| 10-01 | 평가 루브릭 운영 덤프 판독 | 할 일·남은 논점을 코드가 세면 되나 | 운영 DB 덤프, 할 일 126개, 무작위 30개 판독 | 96/126(76%)이 담당·기한 둘 다 빔. 30개 중 약 14개는 애초에 할 일이 아님 | 「셀 수 있는 축은 코드」 철회. 셋 다 모델이 내용 판정, 같은 종류 관찰은 묶음 | 메모 evaluation-countable-axes-in-code.md |
| 10-01 | APP-781 품질 개선 셋(#213) — quality-g12/g14/bigtest | 반복 결론 제거·고정 루브릭·결정 기준 주입이 품질을 지키나 | AMI 20·우리 회의 15, 학생 Codex gpt-5.6-sol 한 회차 | 안건 결론 210개 중 119개가 도입과 같은 명제. 빼도 손실 −0.7%p [−4.9, +3.0], 문장 862→743. 고정 루브릭: 관찰 회의당 8.2→5.3, 조언·사례 짚는 관찰 4→12건. G14: 손실 하한 −6.1%p | 반복 결론 제거·고정 루브릭 기본 켬 채택. G14(해석에 결정·할 일 기준)와 입력을 앞에 두는 배치 기각 | commit 269ae0d0f · `docs/issues/APP-781-call-shapes/artifact.html` · exp/quality-g14 |
| 10-01 | APP-781 조각 결론 대조(G12) 확인 실행 | 나뉜 안건의 모순 결론을 대조 호출로 걷나 | AMI TS3006d 한 회의, Codex 구독 gpt-6-luna | 버튼 결론 1건만 바꿈. 노린 「배터리/손 발전기」 모순은 4번 모두 다른 안건으로 갈려 범위 밖 | 대조 호출 채택(#219, 스위치 켬). 한 회차 확인뿐 | commit c1d2966fc · exp/quality-g12(697f088a7) |
| 10-01 | APP-773 v1 | 실시간 분류 프롬프트에 팀 결정·진행 잡음·대체 주어 규칙을 넣으면 | 큰 회의(458·508 배치) 순차 재생 | 수치 없음. 6시간 걸림, 마지막 1시간은 대기 | 결과보다 방법 교훈: 상한 45분·회의 서너 개·배치 200 이하 | 메모 experiments-timebox-and-check-dev.md · exp/meeting-modules-dev(6f647877d) |
| 10-01 | APP-773 v2~v6(v5m·v6m 포함) | 결정·할 일을 좁히는 문장이 잡음을 줄이나 | AMI·우리 회의 합 5회의 한 회차씩, 운영 API. v5m·v6m 은 gpt-6-luna minimal | 놓침 차이 ±3건으로 흔들림처럼 보임. 하루 지출 $10.6 | 판정 못 함. 이때 「기준이 엄격하다」며 채택을 권했다가 표본 확대로 뒤집힘 | 메모 live-prompt-narrowing-loses-recall.md, experiment-budget-15usd.md · `benchmarks/experiment/app-773/*.yaml`(exp/meeting-modules-dev) |
| 10-01 | APP-773 표본 확대(기준선 대 v5) | 같은 물음을 큰 표본으로 | AMI 8·우리 회의 5, 두 회차, gpt-6-luna minimal | 잡음 164→46, 없는 결정 111→50, 놓친 결정·할 일 12→29(회의별 13 대 4, p≈0.05) | 프롬프트 좁히기 기각. 기존 프롬프트 유지, 추출·정밀 판정 두 단계로 구조 변경 | 메모 live-prompt-narrowing-loses-recall.md · commit daa543c61 |
| 10-01~02 | APP-773 두 단계 확인 실행 | 정밀 판정 노드가 실패 없이 도나 | TS3006a·0RHC 회의 둘, 한 회차, Codex 구독, 판정 켬·끔 | 판정 실패 0, 버림 5 중 틀림 1. 잡음·놓침 합계는 판정 못 함 | 두 단계 채택(#224, `precision_judge` 기본 켬, Jev 명제 거름 해제) | commit 51133e1a8 · `docs/issues/APP-773-two-stage-classification/plan.md` |
| 10-01 | APP-814 gpt-6-luna 강도 none 대 minimal | 모델 교체 뒤 실시간 cycle 실패 원인 | 실시간 분류 호출 44회·48회 | none: 44회 중 5회 JSON 대신 생각 글. minimal: 48회 모두 정상, 지연 p50 3.5→7.0초, 출력 토큰 두 배 | minimal 채택, 출력 상한 1024→1536(#214) | commit d38d9bddf |
| 10-01 | 판정 모델 비교 | 게이트웨이 싼 판정자를 믿을 수 있나 | Claude Opus 판정 정답지, 묶음 6·105항목 | 정확 일치: gemini-2.5-flash 58%, 3.8-flash 58%(8배 느리고 7배 비쌈, −0.16), mistral-small 43%, minimax-m3 47%. deepseek·glm·qwen 은 strict 스키마 실패 | 판정은 Codex gpt-6-sol + Claude 두 계열. gemini-2.5-flash 는 옛 회차 비교용만 | 메모 judges-codex-gpt6sol-and-claude.md |
| 10-02 | APP-761 조용함 게이트 | 발화가 멎으면 배치를 일찍 세워도 되나 | 12세션 재생, 사전 기준 | 6초: 체감 p95 29.2→24.0초(12–0), 명제 +8%, 토큰 1.44배. 3초: 13.2초이나 명제 +19%·토큰 1.89배 | 6초 채택, 3초 탈락(#235). 재생 하네스가 cycle 처리 시간만큼 시계를 밀게 고침 | commit 614406796 |
| 10-01 | APP-764 v3 긴 회의 스모크 판독 | 단일 구조 답이 실제로 맞나 | 긴 회의 스모크 26턴, 답·도구 결과를 기대값과 대조 | 14/26턴 실패. 8,000자로 잘린 전사만 읽고 「없다」, 번복 전 값을 현재로 단정 | 전사를 턴 앞에 싣지 않고 탐색 agent 에 맡기는 구조로. 점수 장치 11개는 되돌림 | 메모 inspect-real-outputs-in-pipeline.md, ideal-on-by-default-no-score-hacks.md · exp/app764-v3, exp/app764-long |
| 10-01~02 | APP-764 보류 셋 40(e060~e065) — agents-holdout-s2 | 탐색 위임 구조가 단일 구조보다 나은가 | `synthetic-holdout-cases-40`(튜닝에 안 쓴 합성, 긴 회의 17천~58천 자), luna, 판정 gemini-2.5-flash, 회차마다 1회 | 정답: 단일 36·35 → 맡김 37·38·37·38. 거짓 부재 3·2 → 2·1. 첫 글자 p95 5.2 → 3.7초, 턴 p95 23.6 → 43.9초(2단계). 보고서: 회수 0.875→0.95(40), 주장 헛것률 0.2848→0.1504(113), 케이스당 비용 0.001056→0.002572, 등급 5가 38/40 | 탐색 위임 채택(ADR). 지연 기준은 첫 글자 p95 5초 하나, 턴 전체는 관찰값 | `docs/reports/chat/20261001T170822Z-app764-agents-holdout-s2/report.md` · `docs/issues/APP-764-agent-execution/artifact.html` · `docs/decisions/2026-10-01-chat-delegates-to-explorers.md` · exp/app764-s1, s1g, l6, final |
| 10-02 | APP-764 3회차 비교 | 한 회차 차이가 재현되나 | 단일 e062·e069·e067 대 새 구조 e065·e068·e066, 보류 셋 | 등급 4.56→4.92(12–2, p≈0.013), 옛 값 8→3, 범위 밖 16→8, 근거 없음 10%→3%, 첫 글자 p95 12.8→3.5초, 회수 110→113/120, 거짓 부재 3→5. 밤 지출 $2.57 | #228 로 부모 브랜치 착륙. 거짓 부재 증가는 분할 배정 문제로 남김 | 메모 app-764-landed.md |
| 10-01~02 | APP-829 합본 201 — agents-pool201-829 | 계획 문장을 진행 줄로 옮기고 버전 충돌 재조회를 넣으면 | `chat-agent-pool-201` 201케이스 222턴, 조건마다 1회, 판정 gemini-2.5-flash | 등급 단일 4.82 → 764 4.86 → 829 4.95, 턴별 14–4(p≈0.031). 범위 밖 40→20→14. 회수 184→186→178/217. 보고서(e071 대 e070): 주장 헛것률 0.1674→0.06767(133), 비용 0.0008337→0.001873, 캐시 읽기 0.5612→0.6708, 인용 정확도 0.8989→0.7094(117), 채점은 상한 0.6 USD 에서 멈춤 | 채택(#232). 회수 −8 은 흔들림으로 판단 | `docs/reports/chat/20261001T202316Z-app764-agents-pool201-829/report.md` · `docs/issues/APP-829-…/artifact.html` · exp/app829-pool201 |
| 10-02 | APP-830 합본 201 | 답에 출처 회의 제목 규칙을 넣으면 | 같은 201, Codex 판정(구독, `--judge-source codex --grades-only`), 조건마다 1회 | 등급 764 4.29 → 829 4.70 → 830 4.84. 범위 밖 23→35→7. 회수 181→180→179/217. 829 대비 29–14(p≈0.032) | 채택(#233). 지시문 셋에 제목 규칙 | `docs/issues/APP-830-out-of-scope-source/artifact.html` · exp/app830-pool201 |
| 10-02 | APP-834 합본 201 | 실패 경로 예시 보강의 효과 | 같은 201, 222턴 규칙 판정. 판정자 채점은 32턴에서 끊김 | 회수 179→180, 거짓 부재 16→17. 32턴 등급 4.62→4.78(4–3) | 효과 미판정, 퇴행 없음으로 병합(#234). 같은 키를 옆 세션이 써 $3.09 섞임 | `docs/issues/APP-834-…/artifact.html` · 메모 app-764-landed.md · exp/app834-pool201 |
| 10-03 | APP-848 진행 표시 20케이스 맞대기 | 진행 줄이 사람 말로 서고 무소식 구간이 주나 | `chat-agent-pool-201` 중 20케이스 20턴, 전후 1회 | 무소식 구간이 15/20턴에서 짧아짐. 번호·내부 말이 든 줄 143→3(그런 턴 17→3), 40자 넘어 잘린 줄 69→7, 「…할게요」 줄 90→156, 무소식 구간 중앙값 6.0→4.6초 | 채택(#245, 10-03 운영 배포) | `docs/issues/APP-848-chat-progress-wording/artifact.html` · 메모 app-848-landed.md |
| 10-03 | APP-847 프로젝트 후보 점수 쿼리 측정 | RELATIONS 준비 시간의 원인 | 로컬 pg17, 합성 항목 815·명제 430, `EXPLAIN ANALYZE` | 합계 51.1초 → 약 5.2초. 84%(43초)가 쌍마다 벡터 문자열 변환. 행 350,450 → 13,640. 운영 109초(약 2.1배) → 약 11초 추정 | 벡터 한 번 변환(CTE)·SQL 문턱 채택(#241) | `docs/issues/APP-847-relations-latency/docs/measure.md` |
| 10-03 | APP-855 Langfuse 콜백 직렬화 | 추적 콜백이 CPU 를 얼마나 쓰나 | 콜백 30회씩, messages 30·150·450 | 노드당 1.20·4.88·13.87ms, `sample_rate=0` 은 그대로, `mask` 는 0.23·0.32·0.53ms(450에서 26배) | `mask` 요약 채택(#242) | `docs/issues/APP-855-load-isolation/docs/measure.md` |
| 10-03~04 | APP-862 DB 접근 계층 기준선·부하 | 동기 엔진·ORM 전환이 쿼리와 처리량을 해치나 | 합성 회의 300·배치 18,000·명제 36,000·지식 815, 쿼리마다 워밍업 3 + 30회 | ORM 전환은 계획·시간 불변. 채팅 trigram p50 129.1→2.9ms, 프로젝트 지식 636.7→319.0ms. 부하: 처리량 115→134/s, 루프 지연 p99 304→72ms, checkpoint p50 2.8→0.4s, 실시간만 걸면 208→172/s | 채택(#246, 10-04 배포) | `docs/issues/APP-862-db-access-layer/docs/baseline.md` · `docs/decisions/2026-10-03-sync-db-gateway.md` |
| 10-01 | 회의 사이 연결 스모크와 운영 DB 실측 | 지금 구조가 회의 사이를 잇고 있나 | 운영 DB 복원(로컬), 스모크 연결 128건·주입 13건 | 검토 결정 0건, 회의 사이 지식 관계 0건, 승인 회의 2개 이상 프로젝트 2개(쌍 9개). 충돌 8 중 틀림 4, 해결 11 중 4, 승계 10 중 4(강한 관계 12/29), 보강 82 중 잡음 27, 재언급 17 중 잡음 8 | 정답 라벨 대신 등급·주입으로 재기로. 10-06 PRO-36 「회의 간 연결」 결정 | 메모 cross-meeting-eval-is-business-fit.md, cross-meeting-linking-decision.md · 보드 `40-회의간-분석/02-칸반.md` |
| 10-06~08 | 회의 간 연결 기준선(12회차)과 후보 9개 | 후보·검증 2단계 기준선의 오류율, 규칙 한 줄씩이 넘나 | 운영 회의 + AMI 한국어 번역, 학생 gpt-6-luna(Codex 구독), teacher gpt-6-sol, 판정 Claude Sonnet 3표 다수결. 목표 틀림 ≤10%→<5%, 잡음 ≤20%, 주입 ≥90%, 호출 ≤15 | 강한 관계 3분류 틀림: 운영 13/137=9%, AMI 20/119=17%, 합 33/256=13%. 대체 11/39=28%, 완료 16/150, 해결 6/58, 취소 0/9. 잡음 3%, 주입 재현율 91~94%. 앞서 보고한 운영 4%는 분모 47 | 후보 전부 기각·보류: V2(쓸모 6:23), B2(강한 틀림 1:16), SV(주입 재현율 54%), P2·V1.1·KC 차이 없음, PR 보류(운영 완료 정밀 33/34) | 보드 `40-회의간-분석/03-아침에-볼-것.md`, `04-밤-계획.md` · exp/cross-meeting-links(58fbed707~bc57feb43) · S3 experiments/cross-meeting-links |
| 10-09 | 회의 간 연결 2차 후보(v3·v3a·R3·RV 등)와 자 고치기 | 비대칭 지시·코드 관문이 강한 관계 오류를 줄이나 | 기준선 r7~r12 6회차(holdout 제외), 판정 v3·3표 | v3·v3a: 갈래 틀림 1~3% → 16~17%. RV r1: 틀린 대체 19건 걷고 쓸모 있는 대체 7건 잃음. R3: 잃음 0, 주입 걸림 0/1,272. 학생 대 teacher: 운영 10%(9/88) 대 5%(6/120), AMI 18%(20/111) 대 7%(6/90). 중복 주입 267/1043 제거로 AMI 재현율 78→86%. 놓침 경로: 2736 중 유지 2142·다른 항목 392·검증 탈락 178·후보 없음 24 | v3·v3a·RV·NT·CD·TD·RD 기각. R3 코드 관문은 확인 대기. 판정 자를 5% 절대값에서 teacher 격차로 바꿈(운영 고유 강한 연결 43건) | 보드 `50-실험-현황/01-후보.md`, `02-기준선.md`, `03-재현율.md` |
| 10-09~10 | 회의 초록(AB·AB2)과 안건 간 연결 기준선 | 초록을 안건으로 한 번 더 쓰면, 안건 간 연결은 얼마나 틀리나 | 12회의 student. 안건 간 연결 8종 | AB2: 흐름 누락 79→47%, 무슨 회의 25→100%, 재진술 92→0%, 장황 0→17%. AB 는 57%·25%. 안건 간 연결 틀림 운영 9%·AMI 8%, 잡음 13%·11% | AB2 채택 제안 → 827 에서 회의 한 문장 + 안건마다 한 줄(`sections[].summary`)로 구현 | 보드 `50-실험-현황/06-최종-도입안.md`, `04-전과정-결론.md` |
| 10-10 | LM·PE·RF·CS·SE(학생·teacher 격차 줄이기) | 왜 격차가 나고 무엇이 닫나 | 8묶음 1회 → 23묶음 추가, 기준선 6회차 대 LM 3회차, 회의 69개 부호 검정 | 원인: 틀린 강한 관계 15건 중 13건이 이유는 「아니다」인데 답은 「예」. 8묶음: 강한 틀림 기준선 9%(4/43)·LM 6%(1/16)·PE 0/3·CS 15%(3/20). LM 3회차: 약한 틀림 29:14(p=0.03), 쓸모 43:13(p<0.001), 3분류 31:18(p=0.09). 호출 평균 5.4·최대 15, 지연 중앙 36초·p95 64초. SE 는 강한 10%·호출 최대 16 | LM(luna medium) 채택 방향. PE·RF(재현율 손실)·SE·CS(뿌리 200개) 기각 | 보드 `50-실험-현황/08-오늘-후보-결과.md`, `09-결론-1500.md` |
| 10-10 | CDLM(LM + 닫음 정의 정리) 넓힌 표본 | 닫음 정의 정리가 AMI 놓침을 줄이나 | 31묶음(운영 2·AMI 27·ICSI 2), 기준선 7회차 대 CDLM 2~4회차, 회의 90~93개 | 2회차: 쓸모 47:27(p=0.03), 오탈락 53:24(p=0.001). 3회차: 53:23(p=0.001)·50:29(p=0.02) (이 2·3회차 값의 출처는 발행 보고서가 아니라 보드 `.sticky/50-실험-현황/09-결론-1500.md` 다. 발행 보고서의 값은 4회차 기준 쓸모 54:23 (p=0.001), 버림 56:27 (p=0.002), 틀린 강한 연결 10:22 (p=0.05)). 심은 강한 관계·충돌 운영 놓침 1/48·0/32. 호출 평균 5.1·최대 15, 지연 중앙 35초·p95 60초. 연결을 약 27% 더 냄(396 대 313) | CDLM 채택(10-12 사용자가 「강한 틀림 우세」 미충족 위험을 받고 채택). 결정 위 완료 → 승계 코드 관문 | `docs/reports/meeting_links/20261006T112944Z-cross-meeting-links/report.md` · 태그 exp/cross-meeting-links-1010(b4809f395) |
| 10-10 | 회의 간 안건 이어짐·대주제 | 회의를 건너는 안건을 어떻게 잇나 | AMI 2묶음, 4묶음 366쌍, 판정 Sonnet·sol | 임베딩 상위 3개로 자르면 이어진 쌍의 40%가 후보에서 빠짐(재현 약 56%). 전부 한 호출: 정밀 80%·재현 96%. 「이어짐/없음」 판정자 합의 83%, luna medium 정밀 92%·재현 93%. Leiden 섞인 안건 ≤10%(작은 프로젝트)·17%(운영 큰 프로젝트) | 「이어짐」 한 갈래 채택, 위아래 지도·LLM 대주제 기각. 827 에서 안건마다 최근 회의 하나 | 보드 `50-실험-현황/09-결론-1500.md` · `50-실험-현황/08-오늘-후보-결과.md` · 메모 app-827-landed-dev.md |
| 10-10~12 | 판정자 재정렬과 재채점 정정, 부분 변경 문장(pc) | 강한 관계 오류율은 어느 정의·판정자로 얼마인가 | Sonnet·sol 이 LM 강한 연결 78건 공동 판정. 정정: 기준선 7회차(base-r7..r13)·CDLM 4회차(cdlm-r1..r4), 회의 54, `MEETING_LINKS_JUDGE=v3`. pc 1회차·회의 21 | 합의 72%. 두 판정자 모두 틀림 운영 9%·AMI 19%, sol 단독 운영 32%. 정정: 쓸모 있는 강한 연결 31.1→50.8(28:13, p=0.028), 틀린 강한 연결 17.0→13.3(13:14), 버림 57.9→48.2(25:16, p=0.21). 연결당 틀림 23%·30% → 11%·22%. 엉뚱한 연결 운영 4/53(8%). pc: 쓸모 7:8·틀림 5:6·운영 27%(8/30) | 앞 보고서 수치(16→10%·19→18%)와 「판정 흔들림」 해석 철회. 부분 변경 문장은 판정 정의에만 두고 학생 지시문에서 뺌. 화면은 강한 관계만 | `docs/reports/meeting_links/20261006T112944Z-cross-meeting-links/report.md` · `docs/reports/meeting_links/20261012T034000Z-cross-meeting-links-correction/report.md` · 메모 meeting-links-judge-needs-v3-env.md · commit 826d1e03a |
| 10-12 | APP-827 제품 구현 재생 측정 | 제품 코드가 실험 구현만큼 나오나 | `benchmarks/meeting_links/replay.py`, AMI 15회의, 판정 v3 | 제품(화자 있음) 강한 연결 13건 틀림 8%, 화자 없음 17건 틀림 18%, 실험 구현 11건 틀림 18% | #268 dev 착륙·운영 배포. 화자 없는 조건(요청 A)은 열린 질문 | commit f10f380c4 · 메모 app-827-landed-dev.md |
| 10-06 | APP-928 기준선 대 후보 — smoke/full-baseline, smoke/full-candidate | 상태별 컨텍스트·지시문 층이 기본 상태를 해치지 않나 | `chat-agent-pool-201` 201케이스 222턴, 조건마다 1회, 거짓 부재는 규칙 판정(분모 173턴) | 첫 글자 p50 2190→2185ms, p95 4485→4574ms. 거짓 부재 16→17. 화면 내부 번호 280→0 | 차이 없음으로 진행 | docs `…/PRO-56…/spec/APP-928/docs/measurement.md` · exp/app928-smoke-*, full-baseline, full-candidate |
| 10-07~09 | APP-928 상태 조건과 대조 넷 — full-states(2), ctl-default/review/meeting/meeting-low | 회의 중·검토 상태와 강도 low 가 지연·거짓 부재를 바꾸나 | 같은 201, 네 조건 동시 실행 | 첫 글자 p95 5896·5867·6079·6148ms(전 조건 5초 초과, 모델 응답 시간 탓). 거짓 부재 default 21. meeting low: 짝 차이 중앙값 −229ms, 거짓 부재 24 대 23, 비용 약 20% 낮음. meeting 캐시 읽기 0.518 | medium 유지(low 는 p95 를 못 줄임). 10-06 meeting·10-07 첫 상태 회차는 대역 모순으로 폐기 | 같은 measurement.md · exp/app928-ctl-*, full-states, full-states2 |
| 10-09~10 | APP-928 진행 줄 지시문 옛·새와 동시 재측정 — prompt-old/new | 새 지시문이 진행 줄을 고치고 거짓 부재를 늘리지 않나 | 같은 201, 동시 실행. 재측정은 메모리 부족으로 164·165케이스에서 멈춰 공통 140턴 | 잘린 줄 139→48, 합쇼체 8→0, 백틱 5→0, 비용 $0.442 대 $0.445. 거짓 부재 26 대 23. 140턴: 기준선 16 대 새 18(McNemar p=0.80), 같은 기준선 코드가 날짜에 따라 14 와 16. 같은 코드 두 회차가 21 대 26 | 새 지시문 채택(commit 2ecc846f9). 「날짜가 다른 회차끼리 안 견줌」 규칙 | 같은 measurement.md · exp/app928-prompt-old, prompt-new |
| 10-09~10 | APP-929 쓰기 provider — app929-injection, 201 회귀 | 전사 속 지시가 쓰기 도구를 열지 않나 | 전사 주입 eval, 201케이스 비교, pair 79 | 「전사 주입 eval 통과」·「201케이스 회귀 없음」. 수치 없음 | 착륙(179e79dcf, 10-10), 후속 #262 8c1d102f5(10-12) | docs `…/spec/APP-929/spec.md` 댓글 원문 · commit 8c1d102f5 |
| 10-09~12 | APP-1050 웹 검색 엔진 소표본과 pool201 — app1050-candidate, app1050-pool201-baseline | Parallel(fast) 대 Exa(auto), 웹 도구가 기존 셋을 해치나 | 한국어 질문 8개, 엔진마다 1회, luna medium. 201 기준선·후보 | Parallel $0.0022·중앙 7.6초/최대 15.6초·8/8, Exa $0.0085·6.2초/11.7초·8/8. 201 회귀 없음(웹은 그 셋에서 안 불림) | Parallel(fast) 유지. 새 셋 엔진 비교는 AWS SSO 만료로 못 돌림 | docs `…/spec/APP-1050/spec.md` · commit a18aa24d6 · `docs/issues/APP-1050-web-search/plan.md` |
| 10-09~10 | 실시간 안건 옛 방식(붙이기·묶기·기다리기) 기준선 — base~base4, assign4 | 연결 노드가 요약을 하나씩 안건에 붙일 수 있나 | 12회의, 주입, 학생 luna·teacher sol, 기준(Sonnet) 소속 | 기준끼리 소속 59% → 83%(지시문 점검 뒤). assign4: 회의 뒤 배치 83%·86%(천장 84%), 실시간 학생 39%·41%, teacher 57%·56%. 같은 회의가 회차에 따라 16~93% | 기각. 하룻밤에 자를 네 번·정의를 세 번 바꿔 회차 무효 → 설계 v2 를 먼저 고정 | 보드 `70-실시간-안건/03-일지.md`, `08-최종-리포트.md` · 메모 live-linking-node-without-jev.md · exp/live-agenda |
| 10-10 | 실시간 안건 주기 확정(증분) | 회의 뒤 확정을 회의 중에 주기적으로 돌리면 | 13회의(AMI 8·운영 5, 요약 27~266개) 2회차, 판정자 넷(Sonnet 셋·sol 하나), B-cubed F1. 19회의 확장 | 천장 0.73. 회의 뒤 0.64·0.66(88·90%), 증분 주기 0.65·0.69(89·94%), luna medium 0.67. 19회의 86~88%(긴 운영 회의 73~78%). 흔들림 0.09→0.02. 입력: 전부 8.8천(0.66) → 대표 3개 + 근거 3.4천(0.74, 채택). 근거를 빼면 2.1천·0.57(버린 조건). 호출 중앙 11초 | 증분 주기 확정 채택 → APP-1054(1f0a092dc). 빈 답은 실패로 보고 최대 3회 | 보드 `70-실시간-안건/08-최종-리포트.md`, `50-실험-현황/04-전과정-결론.md` |

### 2-3. 2026-10-10 ~ 10-31

표기: `메모:` = 작업 메모(`~/.claude/projects/-home-min-Projects-HeyMoa-heymoa-ai/memory/` 의 파일명), `보드:` = `heymoa-ai/.sticky/`, `로컬:` = `~/heymoa-experiments/`, `S3:` = 결과 버킷 안 prefix(버킷 이름·계정 번호 생략). 「·」로 나란히 적은 두 숫자는 같은 설정의 두 회차다. 수치는 전부 출처 문서의 값이고, 출처에 없으면 「수치 없음」이라 적었다.

| 날짜 | 실험·캠페인 이름 | 물음 | 설정(데이터·표본 수·모델·판정) | 결과(수치·분모) | 결정 | 출처 |
|---|---|---|---|---|---|---|
| 10-09 밤~10-10 새벽 | 실시간 안건 옛 설계 기준선(base4·assign4) | 붙이기·묶기·기다리기(승격) 방식이 요약의 안건 소속을 맞히나 | 12회의, student(luna)·teacher, 기준 = Sonnet 정답(기준끼리 소속 일치 59% → 지시문 점검 뒤 83%), 주입 조각 | 회의 뒤 배치 소속 83%(s·t, 자의 천장 84%), r2 s 86%·t 82%. 실시간 s 39·41%, t 57·56%. 이탈 정답 유효 8/12 | 옛 설계는 두 회차로 마감, 재설계 v2로 | 보드 `70-실시간-안건/03-일지.md`·`02-진행.md`, 브랜치 `origin/exp/live-agenda` |
| 10-10 | 연결 노드(설계 v2, Jev 제외) 대 주기 확정 | 요약을 하나씩 붙이는 LLM 연결 노드가 되나 | 4회의, luna | 연결 노드 소속 일치 30~46%, 같은 회의가 회차마다 16~93%. 대기 요약 재검토를 고치면 48→78% 이나 흔들림 유지 | 연결 노드 기각. 「회의 뒤 확정을 회의 중 주기 실행」으로 전환 | 보드 `70-실시간-안건/08-최종-리포트.md`·`05-설계-v2.md`, 메모 `live-linking-node-without-jev.md` |
| 10-10 | 실시간 주기 확정 13회의 본 측정 | 주기 확정이 판정자 일치 수준에 닿나 | 13회의(AMI 8·운영 5, 요약 27~266), 판정자 넷(Sonnet 3·sol 1), B-cubed F1, 천장 = 판정자끼리 0.73, 두 회차 | 회의 뒤 확정 0.64·0.66(88·90%), 실시간 전부 넣기 0.65·0.66(89·90%), **증분(안건마다 최근 3 + 근거) 0.65·0.69(89·94%)**, 회의 뒤 medium 0.67(92%). 호출 중앙 11초·p95 29초. 13회의 원장 차이: 새 소속 1,048·옮김 10·떼어냄 2·이름 바뀜 47 | 채택 → APP-1054(8묶음·대표 3·빈 답 재시도 3, dev `1f0a092dc`) | 보드 `08-최종-리포트.md`·`09-1054-결정.md`·`09-안건-결과.md`, `docs/issues/APP-1054-live-agenda-settle/` |
| 10-10 | 주기 확정 입력·손잡이 절제 | 무엇이 정확도를 받치고 토큰을 줄이나 | 4회의(천장 0.82), 입력 구성 7종 + 손잡이 6종 | 전부 넣기 0.66(81%)·입력 평균 8.8천, 근거 빼기 0.58(71%), 대표 3 근거 없음 0.57(70%), **대표 3 + 근거 0.74(90%)·3.4천**, 대표 2 0.69, 대표 8(RRF) 0.69. 주기 8→4묶음 0.68, 근거 200자 0.67, 4번째마다 전부 0.61. 4회의 한 회차 흔들림 ±0.04 | 근거 발화 한 줄 유지, 대표는 최근성 3개. 나머지 손잡이 버림 | 보드 `08-최종-리포트.md` |
| 10-10 | 커버리지 19회의와 긴 회의 흔들림 | 표본을 넓혀도 버티나 | 19회의(AMI 12·운영 7), low·medium 한 회차 + 긴 7회의 medium 2회차 | 짧은 12: 회의 뒤 0.69(93%)/실시간 0.69(93%). 긴 7: 회의 뒤 0.60(81%)/실시간 **0.54(73%)**. 긴 회의 회차 간 차 평균 0.09(3,083줄 회의 0.45/0.82). 「요약 60 미만은 출발점 없이 새로」 뒤 0.093→0.023, 짧은 12는 93→93·92%. 확정 실패 0/19 | fresh-until 60 채택(APP-1054 D11). 「안건 없음」을 정상 답으로 | 보드 `08-최종-리포트.md` |
| 10-13 | 명제·구조 평가 계획(초안) | 운영 44회의 관찰을 숫자로 확인하고 APP-924 전후를 같은 자로 | 계획: 운영 5 + AMI 3회의, 판정 sol + Sonnet, 덮음·잡음·압축·안건 크기 | 수치 없음(루브릭 확인 대기 상태로 끝남) | 10-16 명제 재현도 자가 이 역할을 이음(추정) | 보드 `80-명제-구조-평가/01-계획.md` |
| 10-15 | 실시간 worker 기준선(Grafana 7일, 10-08~15) | worker CPU 부하가 분리의 근거인가 | 운영 지표, 10-14 동시 녹음 25 부하 구간 포함 | loop lag p99 ≈ 1ms(동시 25 때 0.43~0.72초), cycle p95 12.6초, 체감 32.5초 = 배치 대기 20.9초 + 모델. 호출 context 4,656·precision 683·관계 0. 캐시 context 80%·precision 49%. ai CPU 지표 없음 | 지연은 배치 대기·모델이 지배. CPU 근거는 따로 재기로 | 메모 `live-worker-baseline-1015.md` |
| 10-15 | live-link 한 호출(안건 + 관계) 22단계 | 확정 호출 하나에 관계를 얹을 수 있나 | 13회의 + 새 운영 5회의, luna medium(구독 Codex), 판정 Sonnet + sol(둘 다 MUST·USEFUL = 맞음), 주입 66개 통과 0, 무작위 쌍 65개 둘 다 맞음 5% | 안건 4묶음 89~95%(기준선 8묶음 89%), 새 5회의 83%, 시간 축은 긴 회의 77%. 관계 7종 맞음 31~36%·틀림 33~37%. 「인사이트→결정 근거」만 맞음 70%·틀림 9%. 인용 대조 뒤 맞음 65~68%·틀림 18~23%. 판정자끼리 일치 ≈ 63%(정답 37·넓게 80) | 관계를 「결정의 근거」 하나로 좁힘, 구조 장치(holds·인용 대조) 채택, 시간 축·사유 확장·관계 노드 분리 버림 | `origin/exp/live-link:docs/reports/live-agenda/20261015T013000Z-live-link/report.md`, 보드 `90-…/04-실험-기록과-최종안.md`, 메모 `live-relations-only-decision-basis-holds.md` |
| 10-15 | 결정의 이유 개선 루프 1~7회 + 운영 경로 smoke | 둘 다 맞음 ≥ 57%·재현 ≥ 50% 에 닿나, 운영에서 도나 | 13회의 2회차씩, judge_reason2/judge_core. 결선은 OpenRouter luna medium·strict·60초 | 5회(stance, 결정의 이유만): Sonnet 맞음 82~85%·둘 다 맞음 60~76%·둘 다 틀림 10~12%·재현 31~37%. 6회(인용 다시 잡기)는 안건 71~73%로 탈락. 7회 60초 초과 7~16회. **운영 smoke: 출력의 52~78% 가 추론, 짧은 회의도 뒤 6회 전부 60초 초과** | 한 호출 구조 폐기 → 안건 ∥ 관계 두 호출, 둘 다 추론 none | 보드 `90-…/05-개선-루프.md`, 메모 `live-relations-merge-into-settle.md`·`production-equivalence-before-adoption.md` |
| 10-15 밤~10-16 | 안건 트랙(병렬 구조) | 추론 없는 회의 중 확정을 배포선 90%로 올릴 수 있나 | 13→21회의 × 2, luna none, 정답 `reference`→`reference_seg`→b3→d9→d11(천장 0.74→0.82→0.77), 판 a1~a15·b·d 계열 | 옛 정답: a3 90·92%. 새 정답 seg: a8 80%·a10 82~85%. d11 정답 21회의: 회의 중 a8·d6·d11~d14·a15 **84~86% 정체**(a8 85.5%, d6 84.5%). 6회의 6승0패가 21회의에서 사라짐. 회의 뒤 운영 settle 87·89%, **대안 C(전사 전체 한 번) 90·90%**. 구간을 출력 칸으로 내면 90·90%(10-16 오후의 중간 측정은 91·90%) | 회의 중 호출은 그대로, 회의 끝 `live/agenda_close`(전사 전체 새 확정) 신설 → APP-924 | 보드 `90-…/06-병렬-트랙-개선.md`, 메모 `agenda-track-loop-state.md`·`production-bar-95-lenient.md`, S3 `experiments/live-agenda/agenda-track-1015`·`agenda-track-1016` |
| 10-15 밤~10-16 | 관계 트랙(결정의 이유, 추론 없음) | 관대(둘 다 틀리지 않음) 90% 와 재현을 함께 올릴 수 있나 | 5→13→21회의, luna none, 판 cfg·v2~v7i, 정답지 judged-gold-v2-13(35쌍)·-last, judge_reason3 | 리트리버: 운영 3축 @8 79%·@12 90%(21회의 정답 58쌍), 가중합으로 정답 후보 안 57→93%. 5회의 v7 관대 92%·재현 36% → 13회의 v7d 61·57%·재현 40·46%. 판 아홉 모두 관대 75% 미만. 판정자도 마지막 근거만 보게 하면 v7d 74·68%. 최종 ③ v7d + 결정 앞: **관대 82·81%, 재현 13·11/35**. 추론 low 는 v3 80%·지연만 증가 | ③ 채택(사용자 「80%안」) → `live/relate` relate_v7d. 평가를 운영 조건(`LIVE_JUDGE_LAST_ONLY=1`)으로 고정 | 보드 `06-병렬-트랙-개선.md`·`07-결정의-이유-개념.md`, 메모 `relation-eval-under-production-info.md`·`realtime-no-reasoning.md`, S3 `…/relation-track-1016`(2,042개·171MB) |
| 10-16 | 명제 재현도 트랙(fidelity) | 명제가 회의를 압축하면서 재현하나 | 자 `fidelity.py`: 판정자 둘이 내용 단위(핵심·보조) → 담김·일부·없음, 명제별 맞음·뒤틀림·지어냄. base 13회의(일부 표는 11회의), 반복은 AMI 5회의(S5), 판 base·accept·conclude·biz·biznp·carry·carryw | base: 압축 15%·핵심 담김 39%·일부 35%·틀린 명제 2%. 비즈니스 핵심 담김 28%(102/362). 종류별 핵심 담음 DECISION 89%(35)·INSIGHT 50%(745). S5: base 정확도 95%·recall 31%·재현 41%·압축 17%·쓸모 67%(명제 240) → carry recall 49%·재현 52%·정확도 95%(227), carryw 43%·48% | 과녁을 「비즈니스 핵심 담김 80%」로 정함. 채택한 버전의 기록 없음(S5 최고 carry 49%로 과녁 미달) | 보드 `06-병렬-트랙-개선.md` 뒷부분, 로컬 `live-agenda/fidelity/*__5.json`, 메모 `proposal-fidelity-core-not-kind-ratio.md`, S3 `…/proposal-track-1016` |
| 10-16 | APP-924 최종 확인과 착륙 | 두 트랙 결론을 제품 입력 꼴로 넣어도 같은가 | 안건 21회의 × 2, 관계 13회의 × 2, 화자 없는 입력, 판정 빠짐 0·두 번 채점 같음 | 회의 끝 안건 87·89%(회의 중 마지막 확정 85~86%), 관계 관대 81·82%·재현 14·15/35. 화자 있는 입력은 82·81%·13·11/35 | 둘 다 배포선 90 아래임을 알고 착륙(dev `201012679`, server APP-1116). 긴 회의 60초 측정은 미실시 | 보드 `90-…/08-최종-변경안.md`, 메모 `app-924-structure-done-awaiting-prompts.md`, `docs/issues/APP-924-live-link/` |
| 10-16 | agenda-links 고정 입력 만들기 | 회의 안·밖 안건 연결 실험의 입력을 고정 | 220회의·안건 1,340·명제 10,473, smoke 2회 + cache-check | 수치 없음(입력 준비·smoke) | T2·APP-604 안건 연결 실험의 입력으로 씀(추정) | 로컬 `agenda-links/manifest.json`, S3 `experiments/agenda-links` |
| 10-17 | 최종 요약 T1(요약 글) | 안건 해석 간소화 + 헤드라인·정리 단일 지시문이 더 읽히나 | 회의 4 × 2회차, 지시문 v1~v16, 판정 Codex + Claude(핵심 이해), effort none | 회의 핵심 이해 Codex 3.12→3.62·Claude 2.88→3.38, 안건 핵심 이해 8승 0패(p=0.008), 사실성 2점 이하 16/663→3/137, 회의당 p50 7.0초(기존 low 11.7초). none 에서 혼잣말 누출 32벌 중 1벌 | v16b 채택 → APP-604(출력 거르기 필수) | 로컬 `final-summary/HANDOFF-APP-604.md`·`t1/`, 보드 `02-최종-요약-실험-일지.md`, 브랜치 `exp/final-summary-t1`(`f1817c8bd`) |
| 10-17 | T2 안건 사슬(회의 안·밖) | 목록 판정 + 사슬 줄이기로 안건을 잇나 | 회의 21 × 3회차, luna medium, 묶음 3 + 사슬 끝 후보(b3t) | 회의 안 정밀 136/147·재현 136/150, 회의 밖 20/27·20/27(기존 10/97·10/27), 무관 연결 39→15, 연결 단계 p50 30초·p95 49~61초. 안건 요약을 입력에 넣으면 재현 하락 | b3t 채택 → `meeting/agenda-chain`. effort 낮추기 비채택 | `HANDOFF-APP-604.md`, 로컬 `final-summary/t2/`, 브랜치 `exp/final-summary-t2`(`96714f5e2`) |
| 10-17 | T3 같은 회의 충돌·해결 | 안건 범위 짝 판정이 충돌 주입을 잡나 | 같은 회의 충돌 주입 60, 무관 22, effort medium, 판 nA~nE | 주입 재현 44/60(73%), 무관 오검출 1/22, 회의 안 연결 17·틀림 0. low 는 쓸모 22→15. 화자 있으면 틀림 8%·없으면 18%(10-12 재생) | nC 채택(요청 B, 화자 분리 뒤) | `HANDOFF-APP-604.md`, 보드 `01-최종-요약-병렬-구조.md`, 브랜치 `exp/final-summary-t3` |
| 10-17 | T4 회의 사이 연결 정답지 + 리트리버 | 실제 회의 정답지에서 후보 검색·판정이 어떤가 | 묶음 12, 현재 명제 629, 판정자 둘 일치 연결 74(강한 16), 조건 a(지금)·e(RRF12)·f(+시간 구분), 로컬 e5 임베딩 | 검색 담김 3-gram@5 69% → RRF@12 96%. 강한 재현 a 4/16, e·f 4~5/16, 정밀 0.5~0.67, 어떤 연결이든 재현 a 42%·f 47~50%(부호 검정 유의 없음). 공용 키 약 $12 | f 채택(검색 담김 이득·손해 없음). 회의 사이 강한 연결은 보조 정보로 | `HANDOFF-APP-604.md`, 로컬 `final-summary/t4/` |
| 10-17 | 채팅 OpenRouter rerank probe | 외부 리랭커가 RRF 보다 관계 후보 순위를 잘 매기나 | `synthetic-knowledge-hop-cases-24` 의 12사례 × 후보 12개(정답 1~3), 임베딩 text-embedding-3-small·실제 `pg_trgm`·제품 `fuse_lists`(k=60), 리랭커 셋 각 1회, 실비 $0.0176 | Recall@3 / nDCG@3: pg_trgm 0.778/0.747, 임베딩 0.889/0.843, RRF 0.944/0.850, qwen3-reranker-8b 0.861/0.842, voyage rerank-2.5-lite 0.861/0.800, cohere rerank-v3.5 0.931/0.875. 리랭킹 HTTP 중앙값 0.50~0.90초. 결론 「RRF를 기본값으로 유지」 | APP-1160 plan 은 「새 reranker 를 넣지 않는다」로 적음 | S3 `lanes/chat/runs/20261017-openrouter-rerank-probe`, `docs/issues/APP-1160-retrieval-stopping/plan.md` |
| 10-17~18 | APP-604 transfer(제품 코드 비교 실험) | 실험 채택값이 제품 경로에서도 최선인가 | 사전등록, 안건 연결 11회의·합의 80안건 + 미사용 15회의, 같은 회의 후보 4/8·묶음 12/6, 이전 회의 27회의·9회의 B–C–C–B, 누적 상한 $10 | 무료 선별: 주입 양성 30 중 후보 4개 29·8개 30. 안건 연결 3개/low·6개/medium·1개/medium 모두 비채택. 같은 회의 강한 쌍 9/10·종류 2/2. 이전 회의 지침 보완 27회의 2/6→4/6 이나 9회의 반복 2/3·2/3·1/3·2/3 으로 비채택. SUMMARY 대표 3회의 31호출 $0.027·32~60초 | 3개/medium·후보 4·묶음 12·후보 12 유지 → dev `d44b14a75` | `origin/dev:docs/issues/APP-604-final-summary/plan.md` §7·§8, 브랜치 `origin/exp/app-604-transfer`, 로컬 `final-summary/transfer/` |
| 10-18 | APP-604 안건 제목 품질 | 회의 뒤 안건이 과분할·잔여 묶음 없이 제목이 서나 | 재구성 RAG 사례 + 동결 3회의(명제 40/48/218), 후보 1~6, 반복 2 | 종료/회의 뒤 안건 수: 기준 6/6·1/1, 초기 후보 10/10·3/2, 최종 후보 5/5·2/2. 104호출 $0.14 | 후보6 채택(`2d406835`) | plan §8.3, S3 `lanes/agendas/runs/app-604-agenda-titles-20261018-v6` |
| 10-18 | APP-604 안건 주제·시간 연결 v5 | 같은 주제 재논의를 시간축으로 잇나 | 25회의·165안건 완료(사전등록 26회의·189안건), 기존 안건·명제 고정 | 같은 주제 성분 일치 14/21→19/21, 오합침 0/6→0/6, 최신 선택 92/121→123/123, 성분 수 68→42. 실비 $0.398, HTTP 164·예산 거절 53 | v5 + 최신 관련 선택기 채택. 26회의 완료 기준은 미충족으로 기록 | `origin/exp/app-604-agenda-boundary-links:docs/reports/agendas/20261018-app604-topic-time/report.md`, S3 `…/app-604-agenda-links-20261018-topic-time-v5` |
| 10-19 | 노트 삭제 사이드 이펙트 재현 | 회의 삭제 뒤 AI 데이터·연결이 깨끗한가 | 격리 pgvector PG17 + 제품 DAO, 모델 대역, 시나리오 9 | 기본 삭제 대조군 통과. 다른 회의 보관본에 삭제 원문 잔존, 48시간 지난 표식 뒤 늦은 쓰기 3행 잔존, 삭제 표식 1·100·1,000개에 SQL 14·311·3,011회 | APP-1253 의 정리 범위·잠금·삭제 표식 설계 근거(dev `414f1555b`) | `exp/note-deletion-side-effects:docs/reports/meeting_links/20261019T053142Z-…/report.md` |
| 10-19 | 삭제 뒤 재연결 API + 온톨로지 정합성 | 남은 근거로 관계를 안전하게 다시 판정하나 | 합성 사례, 운영 YAML luna medium + embedding-3-small, 카세트 녹음·재생 | 재연결 API: HTTP 검증 17, 실모델 합성 6/6. 온톨로지: 안전 기준 기존 경로 2/4·모든 쌍 판정 3/4, 총 $0.0035. v0.2 명시 삭제 API 검증 13/13 | 「첫 후보 하나만 남기는 구조가 복수 충돌을 놓침」「부분 대체를 wire 로 구분 못 함」 기록 → APP-1253 영향 그룹 재연결 | 같은 브랜치 `20261019T054016Z-…`·`20261019T055329Z-deletion-ontology/report.md`, S3 `lanes/meeting_links/runs/ai-deletion-sol3·sol20-20261019` |
| 10-20 | chatbot·worker 부하·격리 용량 시험 | 채팅과 worker 를 다른 실행기로 나눌 근거가 있나 | 로컬 격리 환경, 합성 입력·고정 모델 대역, k6 constant-arrival-rate, 60초 단계 + 분석 180초 유지 | 최고 통과: 채팅 7.0턴/초(8.0 실패), 복합 6.0/초, 실시간 16.0 발화/초, 분석 0.4 Job/초. 복합 간섭: 첫 토큰 p95 2.06→4.06초·완료율 100→93.65%. 180초 0.8 Job/초 144/144 완료이나 미완료 44로 판정 실패. 각 lane 24/초는 통합·분리 모두 실패(채팅 성공률 70.92%·72.24%) | 분리 근거는 있으나 「분리로 감당했다」고는 못 함 | `~/.cache/heymoa-loadtest/worktree/loadtest/results/capacity-20261020T054639Z/report/report.md`, S3 `loadtests/capacity-20261020T054639Z` |
| 10-20~21 | 실시간 관계 복구(7종) | 고정 명제·기존 리트리버로 7종을 복구하고 보수 정밀도 80%를 넘나 | 13회의·스냅숏 39·질의 248(개발 87·검증 149), 생성 luna none/low, 정답 sol 단일, 평가표 r1~r49, 예산 $15 | 검증 am/none: TP/FP/FN 25/8/69·24/9/70, 보수 정밀 69.4%·60.0%, 재현 26.6%·25.5%. am/low 51.7%·58.8%, 재현 33.0%·31.9%. 대조 r/none 22.4%·18.9%. sol 반복 양성 F1 개발 86.7%·검증 57.1% | 목표 미달로 종료. 7종 복원 자체는 품질 측정 없이 사용자 판단으로 배포(APP-1271 `ef22c8dee`) | 로컬 `relation-recovery-20261021/results/final-report-ko.md`·`manifest.json`, S3 `experiments/live-relations/recovery-20261021`, 메모 `live-relations-single-type-too-sparse.md` |
| 10-21 | APP-1273 관계 출력 축약(hotfix) | 60초 시간 초과를 출력 축약으로 없애되 품질이 버티나 | 질의 24·후보 448(양성 22·음성 426), OpenRouter luna none·60초, 채점 sol. 운영 WARN 회의 28발화 전체 재생 | 기존 검사표 정밀 77.78%·재현 31.82%·질의당 출력 1,833·중앙 13.93초. 채택안(inline) 57.14%·36.36%·569·5.48초. 재생: 기존은 관계 11회 중 7회 취소, inline 은 7/7 완료·최장 47.95초, 90초 설정 최장 39.67초 | 처음엔 검사표 유지(#279) → 사용자가 정밀도 하락을 수용해 inline 채택, 관계 제한 90초·점유 300초 | `origin/dev:docs/issues/APP-1273-compact-relation-verdicts/evaluation.md`, 로컬 `relation-recovery-20261021/hotfix-app1273/` |
| 10-22 | relation-precise(명시적 연결 v6·v7) | 명시적 근거만 잇게 하면 정밀이 오르나 | 질의 61(개발 29·검증 32, 같은 8회의), 판정 1,095, 구성 base·explicit·v7·v7b × 2회차, 예산 $3 | 기존 정답: base 개발 정밀 73.3·61.1%/재현 40.7%, v7 80.0·83.3%/14.8·18.5%, 검증 v7 100·83.3%/44.4·27.8%. 실비 $0.35 | `live/relate_inline` 을 v7 로(커밋 본문: 정밀 50~53→77~83%, 재현 62→34%), dev `c77f871e2` | 로컬 `s3-relation-audit-20261026/relation-precise-score-v7.txt`, `relation-precise-20261022/manifest.json` |
| 10-22 | agenda-bracket | 입력 칸 표기 `[A]·[B]` 가 판정을 바꾸나 | T2 tune 5묶음·11회의, luna medium, base 3회차·bracket 2회차(무효 회차 2 보존), 상한 $2 | 쌍별 일치 94.5~95.0%, 재실행 흔들림 95.1~95.3% | 표기 수정 채택(`c77f871e2`) | 로컬 `agenda-bracket-20261022/definition.yaml`, 커밋 `c77f871e2` 본문 |
| 10-22 | 캐시·추론 강도 운영 실측(APP-1322) | 안건·관계 호출이 캐시를 타나, minimal 은 무엇인가 | 운영 7일 지표·OpenRouter 청구 대조, 같은 요청 강도별 5회 | 입력 비용 배수 안건 1.18·관계 1.25·명제 0.30. 수정 뒤 2회째부터 안건 1,215·관계 2,966 토큰 읽음. 추론 토큰 none 0·minimal 평균 610·low 601. 실시간 네 호출 실청구 하루 약 $0.48 | 번호 enum 제거 + user 메시지 분리(#280·#281). APP-1371(원장 재배치)은 이득이 작아 취소 | 커밋 `1005cbcda`·`c77f871e2`, 메모 `gpt56-implicit-cache-writes-whole-request.md`·`openrouter-luna-minimal-equals-low.md` |
| 10-22 | APP-1358 운영 입력 모양 재생 | enum 을 푼 뒤 모델이 번호 대신 본문을 적는 결함이 고쳐졌나 | 내부 회의 3개, 운영 입력 모양(화자 빈 값·근거 한 줄), 실험 키 | 수정 전 93회 중 10회 → 수정 뒤 83·84회 중 0회. 운영에서는 30분에 15번 재호출 | 지시문 한 문장 + 없는 번호 소속만 버림(dev `eb009a5bb`) | 커밋 `eb009a5bb`, 메모 `enum-removal-needs-prompt-label-rule.md` |
| 10-22~23 | APP-1387 회의 중·끝 통일(agenda-unify) | 회의 끝을 「이어 붙이기」로 통일하면 띠가 덜 바뀌나 | 21회의(6회의 진단), luna none, 정답 d11 + 주제 정답 t1(판정자 일치 0.774·0.747), 블라인드 쌍 비교, 조건 C0·C0T·A·B·E·rt 계열 | C0 운영: 최종 91.0%(d11)·93.9%(t1)·끝 띠 변화 45%. 이어 붙이기 계열 70~74%·끝 변화 5%·안건/정답 2.0~2.4, 합친 쌍 0/27. C0 끝 변화 분해 합쳐짐 51%·나뉨 24%·옮겨감 12%·안팎 13%. 블라인드 C0T 10:5 C0, 실시간 판 2:9. 생성 약 $2.6 | 운영 그대로(C0). 구현 커밋은 dev 에 안 넣음. 정의는 주제 스코프로 통일 | 로컬 `live-agenda/app-1387/CONCLUSION.md`·`README.md`, 브랜치 `exp/live-agenda-unify`, S3 `experiments/live-agenda/agenda-unify-1023`, 메모 `live-agenda-end-change-half.md` |
| 10-23 | 굵게 묶은 안건의 정보 손실(coarse) | 큰 안건에서 결정·할 일이 요약에 남나 | 6회의, 운영 `meeting/agenda-prose`, 판정 sol + Claude 일치만(66건) | 요약 20건 이하 91%(21/23), 20건 넘음 **33%(14/43)**, 정답대로 나누면 63%(12/19). 큰 안건 결정 61%(11/18)·할 일 12%(3/25). 제목 검색 C0 74% | 굵게 묶는 해법은 이 손실을 같이 재기로. 후처리 묶기 실험은 진행 중으로 끝남(상한 OA d11 92.3%) | `app-1387/CONCLUSION.md`·`coarse/` |
| 10-23 | relation-split(호출 분리) | 관계군별로 나누면 품질을 지키며 싸지나 | 개발 ES2008c(명제 27·후보 426·정답 12), 검증 IS1003b(명제 33·후보 471), luna none, 정답 sol + 교차 opus, 379호출 $0.29 | A-baseline 6/12/6(P 0.333/R 0.500), 반복 0.300/0.250·0.312/0.417, G0 0.400/0.500·실비 $0.0051(기준 $0.0148). 검증에서 G0 재현 0.5→0.2 | 부정 결과, 운영 변경 없음 | 로컬 `relation-split-20261023/report.md`·`manifest.json`, S3 `experiments/live-relations/split-20261023` |
| 10-23 | relation-refine(42차까지) | 정밀 90%·재현 50% 를 함께 넘는 구성이 있나 | 개발 ES2008c·IS1003b·TS3005d, luna none, 판정 gemini·terra·sonnet 상대평가 + 정답지 v2, 누적 $1.39(41차까지 $1.36) | 40차 정밀 100%·재현 45.5%(미확정을 오답으로 세면 정밀 71.4%), 41차 45.5%, 42차 55.6%. 34차를 세 회의로 넓히면 60%·34.6%. 기준선 자체가 정답지 v2 에서 50%·45.5% | 미달, 배포 없음 | 로컬 `relation-refine-20261023/latest-report.md`·`manifest.json`, S3 `…/refine-20261023` |
| 10-23 | live-relation recall-1023 | 재현율 가설(입력 과다·안건 귀속·7종 동시) 확인(추정) | 회의 4개(운영 2·AMI 2) × 창 2, 정답 sol·claude | 수치 없음(집계 파일 없음) | 미상 | 로컬 `live-relation/recall-1023/` |
| 10-25 | relation-compression(입력 압축 + 30회의 검증) | 명제 사전 압축·3군 분리가 배포 기준선을 대체하나 | ES2004c 3회 반복 + 개발 10회의 + 검증 30회의(후보 15,522·정답 607, 3반복), luna none | ES2004c: 기준선 42.9%/20.0%·$0.0208, 압축·단일 44.4%/26.7%·$0.0129. 30회의: 기준선 TP 339/FP 205/FN 1,482, 정밀 61.64%·재현 18.62%·$1.17. boundedv42 762/1,258/1,059, 37.37%·41.85%·$0.95 | boundedv42 비채택 | 로컬 `relation-compression-20261025/adoption-report.md`, `relation-compression-final-archive-20261025-v1/final-validation-report.md`, S3 `…/compression-20261025` |
| 10-26 | 검색·판별 공동 개선 v2 + 최종 후보 대조 | 정밀 90%·재현 35% 를 세 반복 통과하는 구성이 있나 | 개발 10회의 66구간, 후보 5,542(정답 174·보류 33, 기준 v4.2), 3반복, 792갱신 계획 중 755 실행 | 공동 v2: 기준선 61.04%/27.01%, v4.2 37.31%/43.10%, 새 판별안 33.33%/6.90%, 재현 상한 59/191 = 30.89%. 대조: 기준선 63.13%/23.95%, v7b 58.58%/26.82%, v7b·G0 56.12%/14.94%, v4.2 3군 34.14%/40.61%. 지연 p95 기준선 32.07초·v42 20.34초 | 전부 비채택, 배포 없음 | 로컬 `relation-compression-research-archive-20261026-v2/joint-optimization-report.md`·`latency-cache-supplement.md`, `…-final-shortlist-archive-20261026-v1/final-shortlist-report.md` |
| 10-26 | 관계 정의 경계 분리 시험 | 정의 구체화와 출력 변경 가운데 무엇이 효과인가 | 3회의 6구간(ES2009c·TS3005d·Bed012), 72갱신 계획 중 57 실행 | 기준선 61.5%/25.8%(24/15/0/69), 기존 3군 35.7%/26.9%, 정의만 변경 52.3%/24.7%, 정의·출력·절차 변경 9.1%/1.1% | 배포 후보 없음 | 로컬 `relation-definition-boundaries-archive-20261026-v1/definition-boundaries-report.md` |
| 10-26 | S3 관계 실험 재확인(감사) | 지난 관계 실험 수치가 같은 기준으로 비교되나 | 버킷 132,841객체 목록, 관계 관련 1,250객체·보관본 164,341파일 열람, 재채점만(모델 호출 0) | S3 `relate-inline-v7` = 현재 기준선(SHA 동일). v7b 전체 61질의 69.44%/43.10%, v7 80%/34.48%. 웜 비용 차 「6.1%」는 옛 base 대비였고 현재 기준선 대비 0.17%. 보수 관리 비용 합 $18.19 | 「현재 안이 모든 S3 안보다 우수하다」도, 교체안도 입증 안 됨 → 최종 대조 실험으로 | 로컬 `s3-relation-audit-20261026/report.md` |
| 10-22 | 영어 실시간 배선 확인 2건 + 커버리지 | 영어 데이터로 실행→채점→지표가 끝까지 도나 | `ami-en-live-gold-tune-28`(회의 28·일치 단위 945)·holdout-12(505)·`live-pool-en-310`(기대값 652), 한국어 지시문 주입, 회의 1개씩, luna, 정답 sol + Sonnet | 실행 실패 0·판정 빠짐 0. 천장 tune sol 0.81·Sonnet 0.71. 번역 셋 360 중 359 통과. 배치당 약 $0.0004(캐시 읽기 78%), 한 회차 AMI 약 $0.85 | 배선 통과, 기준선으로 진행 | `docs/reports/live/20261022T125318Z-…`·`20261022T133009Z-…`·`20261022T133500Z-en-live-coverage/report.md` |
| 10-22~25 | 영어 실시간 기준선과 개선 반복 | 옮긴 영어 지시문이 쓸 만한가, 후보가 흔들림을 넘나 | AMI tune 28회의 × 2, 후보 c1·c2·c3, 번역 합본 310건 한·영 규칙 대조, 예산 $15 중 약 $13.5 | 핵심 회수(담김) 0.511·0.484(차 2.7%p), 담김+일부 0.836, 틀린 명제 1.67·2.43%, 회의당 명제 61.9·58.7. 후보 핵심 담김 차 +0.1·+1.5·−1.1%p. 규칙 만족 EVENT 한 0.45·영 0.36, FORBID 0.27·0.34 | 옮긴 지시문 그대로 확정, 후보 셋 기각, holdout 미실행 | `docs/reports/live/20261025T024500Z-en-live-baseline-loop/report.md`, `…T133526Z-en-live-baseline-ami/`, 로컬 `en-live/`, S3 `lanes/live/runs/e004~e013` |
| 10-25 | 영어 회의 요약 기준선과 개선 | 영어 요약 지시문에서 정보 손실을 줄일 수 있나 | `ami-en-meeting-gold-tune-28`, 주장 판정 10회의 표본(gemini-2.5-flash), 핵심 이해 sol + Sonnet 28회의, 기준선 2회 + c1·c2 2회씩 | 정보 손실 0.553·0.562, 근거 없음 0.079·0.122(차 4.3%p). c2 손실 0.496·0.556(평균 −3.2%p, 부호 6:3 p 0.51), c1 +1.0%p. 대체 발생 0/28 | c2(회의 정리 3~5문장) 채택, 근거 약함을 알고 10-26 사용자 확정 | `docs/reports/meeting_summary/20261025T083014Z-en-summary-baseline-loop/report.md`, S3 `lanes/meeting_summary/runs/e001~e008` |
| 10-25 | 영어 채팅 번역 기준선(대역 결함) | 옮긴 영어 채팅 지시문 기준선 | `chat-agent-pool-en-201`(201케이스·222턴), luna, 판정 Codex sol, 2회차, 실비 $1.23 | 회수율 0.521(113/217)·0.516, 거짓 부재 0.410(71/173), 거짓 존재 0.056(2/36). 222턴 중 53턴이 조회 실패. 굽은 아포스트로피 고치기 전 거짓 존재 29/36 | 「이 기준선은 지시문 품질을 못 잰다」— 채팅 대역을 v2 조회로 고친 뒤 재측정 | `docs/reports/chat/20261025T135625Z-en-chat-baseline/report.md`·`…-en-chat-base-1/` |
| 10-26 | 영어 채팅 base-4 · 한국어 base-1 | 대역 수정 뒤 영어와 한국어가 같은 코드에서 어떤가 | 같은 201케이스(영·한), 분모 217/173/36 | 영어 base-4 표: 회수율 0.6406(기준선 칸)·0.6728(후보 칸), 거짓 부재 0.2197·0.1908. 한국어 0.7143·0.2081·0.0833. 커밋 본문은 영어 0.694·한국어 0.714 | 옮긴 영어 지시문 그대로 → APP-1297(dev `1fc794df3`) | `docs/reports/chat/20261026T035031Z-en-chat-base-4/`·`20261026T050546Z-ko-chat-base-1/` |
| 10-28~30 | 영어 전체 파이프라인 실측 | 영어 회의가 운영 경로 전체를 끝까지 지나가나 | 짝 compose + OpenRouter 실험 키, AMI ES2010a–d·ES2003a–d 영어 + ES2003 한국어 번역(12회의), 2배속·게이트 절반, 채팅 13턴, 판정자 없이 사람이 읽음, $1.04 | 영어 8회의 전 단계 성공, 회의 끝→검토 가능 20~71초. ES2010b 결정 8 중 7·할 일 3/3. 채팅 5문 중 4. 통찰 비율 영 63~85%·한 43~67%, 지연 p95 영 12~19초·한 14~16초 | 「해외 사용자를 받아도 되는 수준」, 지시문 수정 없음. 결함: 관계 라벨 한국어(APP-1471 `30334984d`), 프로젝트 밖 회의 섞임 | `docs/reports/pipeline/20261028T135515Z-en-full-pipeline/report.md`, 커밋 `6c2b697a2`, 메모 `full-pipeline-paid-pair-run.md` |

### 2-4. 2026-11-01 ~ 11-12

약어: `FR/`=fr-results/, `R/`=origin/dev:docs/reports/, `LOG`=.sticky/40-최종보고서-벤치마크.log, `메모`=작업 메모 final-report-benchmark-budget-300usd.md, `LX/`=~/heymoa-experiments/cross-meeting-links(-ext)/runs/. 제품 모델은 전부 openai/gpt-6-luna(게이트웨이), 별도 표기 없으면 판정자는 Codex gpt-6-sol(과금 없음). "합산"은 각 실행 폴더 units.jsonl·grades.jsonl 을 그대로 더한 값이다. 전 캠페인이 APP-1501, 브랜치 exp/final-report·exp/final-report-chat·exp/sept-baseline.

| 날짜 | 실험·캠페인(e-번호) | 물음 | 설정 | 결과(수치·분모) | 결정 | 출처 |
|---|---|---|---|---|---|---|
| 11-02 | 실시간 정밀 판정 파일럿 1·2 (e001·e002) | 정밀 판정 둘째 단계가 틀린 명제를 줄이나 | ours 대 single-pass(`live.precision_judge.enabled:false`), 학생 codex:gpt-6-luna(구독 $0), 회의 3개씩. 1=meetings-sessions-161, 2=server-meeting-replay-sessions-61 | 1: 배치 등급 5.00 대 5.00(n=3/3). 2: 3.39 대 3.40(n=71/72, 쌍 18:19:34). 캐시 적중 60.5% | 차이 없음 → 유료 본 실행으로 | LOG 15:16, FR/e001·e002 grades.jsonl, ea4153201·07a4ba896 |
| 11-02 | KO 채팅 전체 기준선 (e007) → holdout 61 기준선 r1·r2 (e011·e012) | 채팅 기준선 품질 | chat-agent-pool-201 전체는 90분 상한에 163/201 에서 끊김($0.53) → 고정 부분집합 holdout-61 두 회차 | 등급 4.72(n=68)·4.73(n=67, 케이스 1 실패). 규칙 위반 25/71(r1) | 전체 대신 holdout-61 을 채팅 비교 단위로 고정 | LOG 17:27·21:23, FR/e011·e012, 1c20e89f7 |
| 11-02 | 채팅 후보 c1(관계 종류 일곱 개 한정)·c2(거절 표현) r1·r2 (e013–e016) | 지시문 한 줄이 등급·규칙을 올리나 | holdout-61, c1=chat/scoped+explorers/knowledge 덮어쓰기, c2=providers/rejection | c1 4.82·4.79(n=68) 대 기준선 4.72·4.73, 부호검정 9:6 p=0.61. 규칙 층 차이 없음. c2 는 등급 채점 기록 없음(수치 없음). 누적 $1.25 | 유의 아님 → 보류, 판정 계열 추가로 재확인 | LOG 17:33~21:23, R/chat/20261102T083140Z-fr-chat-ko-hold-c1-r1, d1fa5ea2e |
| 11-04 | 채팅 3판정 다수결 재채점 (e011·e013 -gemini/-sonnet) | 계열을 늘려도 c1 이 나은가 | 같은 기록을 gemini-2.5-flash·claude-sonnet-5 로 다시 채점, 단위별 중앙값 | 다수결 base 4.85 / c1 4.88 (4:3, p=1.0). 계열별 평균 base: gemini 5.00·sonnet 4.72, c1: 4.96·4.81(각 n=68). 판정 비용 $0.26+$1.10, $0.26+$1.14 | 이 시점 미채택 확정 → 회차 추가 | LOG 11-04, FR/e011-…-gemini·-sonnet grading.json, FR/tools/majority.py |
| 11-04 | 채팅 c1 r3·r4 + 기대 수정 뒤 재채점 -v2 (e025–e028) | 4회차·고친 기대에서 c1 이 유의한가 | holdout-61 ×4회차 짝 비교(같은 턴끼리), 지운 개념 요약 도구 기대·거절 수동형 수정(e9f294773) 뒤 -v2 재채점 | 수정 전 합산 17:6 p=0.035 → 수정 뒤 18승 4패 p=0.004. Codex 평균 4.67→4.83, 근거 없는 명제 2.7%→3.0%. 규칙 위반 223→211 | **채택**: ko chat.yml 한 줄, #302 dev 53bfdb8c3, 11-05 운영 배포. 영어는 미측정·미변경 | LOG 11-04, FR/pr-1501.md, docs/issues/APP-1501-benchmark-currency/artifact.html |
| 11-02 | KO 실시간 기준선 tune-29 r1·r2 / holdout-13 r1·r2 (e008·e020 / e017·e021) | 운영 회의에서 핵심 회수·틀린 명제율, 정밀 판정 효과 | ops-ko-live-gold-tune-29·holdout-13, ours 대 single-pass, 배치 6줄, gold-v1, 배치 등급은 gemini-2.5-flash(e021 은 Sonnet 5 도) | 합산(gold-v1) tune ours 핵심 170/500(0.34)·틀린 19/970, 21/1012; holdout ours 74/274·70/274, 틀린 6/441·9/427. 배치 등급 tune 4.28 대 4.24, holdout 4.21 대 4.31. LOG: 틀린 ~2%, 담김+일부 0.62~0.69 | 정밀 판정 방향이 회차·셋마다 뒤집힘 → 효과 측정 안 됨 | FR/e008·e017·e020·e021, LOG 11-04, 159d6d9db |
| 11-02~04 | 실시간 후보 c1(WINDOW 제안 수락)·c2(자기 계획) tune r1·r2 (e022·e023), holdout r1·r2 (e029·e030) | live/context 규칙이 핵심 담김을 올리나 | 한 실행에 ours·c1·c2 세 조건, 판정선 「두 회차 평균 +3%p, 틀린 +1%p 이내, 같은 방향」 | tune(gold-v2 짝 비교) c1 +4.2%p(32:17 p=.044)·c2 +4.8%p(23:10 p=.035). holdout c1 −5.0%p 두 회차 모두(6:12), c2 +2.3·+2.0%p 이나 회의별 11:9 p=.82 | c1 **기각**(tune 과적합), c2 **미채택**(문턱 미달). 실시간 lane 누적 $11.10 | LOG 11-04, FR/e022·e023·e029·e030, R/live/20261105T085535Z…c1-tune-29-r1 판정선 |
| 11-04 | 정답 gold-v2 재대조 (-g2 접미사: e008·e017·e020·e021·e022·e023) | 영어로 쓰인 정답이 담김을 깎았나 | gold.py 지시문 EN 고정 → 회의 언어로(90e5c2c55), gold-v2 전부 한국어, 기존 기록을 다시 대조(무료) | 영어 정답 담김 24% 대 한국어 41%. 재대조 뒤 기준선 tune 0.33~0.34 로 거의 그대로(합산 e020 ours 190/559) | 이후 모든 실시간 측정은 gold-v2 | LOG 11-04, FR/gold-ops-ko-v2.log, units-v1.jsonl 대 units.jsonl |
| 11-04 | 운영 크기 배치 b2 holdout r1·r2 (e032·e031) | 6줄 고정 배치가 운영을 낮게 재나 | settings batch_lines 6→2(운영 게이트 20초·끊김 6초, 발화 간격 p50 7초, 평균 1.7줄) | 핵심 담김 0.266→0.333(회의 11:0, p=.001), 명제 36→51/회의, 틀린 2.2% 그대로. 합산 핵심 73/255·93/242, 틀린 14/628·12/554 | **채택**: 벤치마크 배치 2줄(f6813393f, #302) | LOG 11-04, FR/e031·e032, 작업 메모 benchmark-must-match-production-shape.md |
| 11-04~05 | b2-c2 tune r1·r2 (e033·e034) | 운영 크기 배치에서도 c2 가 나은가 | tune-29, ours 대 c2, 2줄 | 평균 +2%p, 회의별 p=.47. 합산 핵심 ours 192/542·178/542, c2 197/542·195/542. 기준선 핵심 0.33~0.35·틀린 1.4~1.8% | c2 **미채택** | LOG 11-05, FR/e033·e034 |
| 11-05 | b2-prec holdout r1·r2 (e035·e037), b2-c1 tune r1·r2 (e036·e038) | 운영 크기에서 정밀 판정·c1 재확인 | holdout-13 ours 대 single-pass / tune-29 ours 대 c1. 실패 2/26, 2/58 | 정밀 판정: 틀린 2.65%(33/1246)→2.34%(28/1199), 기준 1%p 미달. c1 회의별 평균 −4.2%p(13:24, 단위 합산 −1.2%p). 발행 r1: 핵심 회수 0.2922(510)·틀린 0.02318(1251) / 0.3441(1084)·0.01404(2565) | 둘 다 효과 없음·기각. 보고서 2건 발행 | LOG 11-06, R/live/20261105T085525Z…·085535Z…, c2db0e44d |
| 11-02~04 | KO 요약 base 1·2 대 K1 1·2 (e009·e010 / e018·e019, -sonnet·e009g/e018g-gemini), holdout 기준선 (e024) | 회의 정리를 3~5문장으로 넓히면 등급이 오르나 | ops-ko-meeting-gold-tune-29, K1=meeting/meeting-overview 덮어쓰기, 판정선 「회의 정리 +0.3, 전체 안 내려감, 근거 없는 주장 +1%p 이내」 | Codex 평균 base 4.41(n=195)·4.44(203), K1 4.45(198)·4.40(184). 3판정 다수결 base 4.53 / K1 4.60(12:9, p=0.66). Sonnet 은 상한 $5 에서 멈춰 97/195·100/198 만 채점. holdout-13 기준선 4.23(n=88) | K1 **미채택** | LOG 11-04, R/meeting_summary/20261102T085512Z-fr-ko-summary-k1-1, FR/e009·e018 grading.json |
| 11-02~05 | 회의 간 연결 제품 경로 (product-base-r1·holdout-r1) + 충돌 포함 재판정 | 제품 RELATIONS 경로의 연결 품질 | 실험 자체 지시문 → 제품 경로 실행기(3b184d8c9). tune 연결 125건·holdout 18건 | 재판정 뒤 엉뚱한 연결 tune 6.4%·holdout 11.1%(2/18). summary.json(11-02 첫 판정본, 재판정 뒤 다시 만들지 않음)은 짝 틀림 8/125·1/18, 3분류 틀림 47/125·7/18. 11-09 재판정된 links.jsonl 로는 엉뚱한 연결 8/125·2/18, 등급 「틀림」 57/125·5/18 | 판정 목록·집계·3분류에 「충돌」 추가(7eb44cbde·9d5aacf25) | LOG 11-05, LX/20261102-155926…·163823…, FR/rejudge-links.log, review.md |
| 11-06 | 9월 코드 실시간 holdout-13 r1·r2 (e039·e040) | 9월 말 코드 대비 지금이 나아졌나 | exp/sept-baseline(09-30 409212c3c 위, 배치 2줄), 같은 holdout·gold-v2 | 합산 9월 틀린 49/789(6.21%)·42/743(5.65%), 핵심 110/287·93/287. LOG: 틀린 6.05%→2.27%(holdout 12, 11:1 p=.006), 핵심 담김 차이 없음 | 최종보고서 전후 비교 근거 | LOG 11-07, FR/e039·e040, cd55df6fd |
| 11-06 | 9월 코드 채팅 holdout-61 r1·r2 (e043·e045) | 채팅도 9월 대비 나아졌나 | 같은 holdout-61 | 등급 4.65·4.72(각 n=68). 현 기준선 r3·r4 4.65·4.65 | 「채팅 개선 근거 없음」으로 보고 | LOG 11-07, FR/e043·e045, 8ce1ef2aa |
| 11-06 | KO 배포 지시문 채팅 전체 201 r1·r2 (e041·e044) | 배포본 절대 성능 | chat-agent-pool-201, 판정 단위 222 | 등급 4.86·4.75. r1: 정답 회수 0.7327(217), 거짓 부재 0.1792(173), 주장 헛것률 0.04436(789), 인용 정확도 0.5523(612), 캐시 읽기 0.6693, 등급 분포 5:206·4:5·3:7·2:4 | 보고서 수치(#310) | R/chat/20261106T124137Z…, FR/e041·e044 |
| 11-06 | 운영 경로 재측정 pipeline-1106 | 배포 이미지(server+ai)로 전 파이프라인이 끝까지 도는가 | 짝 compose + OpenRouter, AMI ES2003a–d 영어·한국어 번역, 재생 2배속(배치 문턱 절반), 채팅 질의 포함 | 8/8 성공, $0.78(월 사용 54.68→55.46). 지연 p95 영어 10.5~14.1초 / 한국어 15.6~16.7초, 세 영역 모두 SUCCEEDED | 체크리스트 「운영 경로 재측정」 근거 | LOG 11-07, FR/pipeline-1106/metrics.txt·usage-*.txt |
| 11-06~07 | 운영 holdout 23 절대 성능 r1·r2 (e052·e056) → 재시도 포함 재실행 (e058·e061) | 새 운영 회의 23개의 절대 성능 | ops2-ko-live-gold-holdout-23, 2줄. 재시도 없는 판은 6/23·9/23 회의 실패 | 재시도 판 22/23 성공. 발행 r1: 핵심 회수 0.3823(395), 일부 담김 0.3873, 틀린 0.02194(1914), 종류 일치 0.8069(435). r2 합산 틀린 46/1824 | 실패 배치 재시도 3회 추가(4b976d2c2 → #304 aca4ab9c2) | R/live/20261106T235344Z…retry-r1, FR/e052·e056·e058·e061, FR/pr-1501b.md |
| 11-06~07 | 9월 코드 운영 holdout 23 r1·r2 (e053–e055·e057) | 같은 23개에서 9월 대비 | e053·e054 는 시작 실패(나옴 0), e055 21회의·e057 20회의 | 합산 틀린 115/1942(5.92%)·123/1832(6.71%). 메모: 9월 대비 틀린 6.37→2.26%(32회의, 29:3) | 보고서 핵심 전후 수치 | FR/e055·e057, 메모 11-08, b2b6c80a7 |
| 11-06~07 | 절대 성능 ParlaMint 한국어 번역 s1-5 (e042) → s2-30 (e059) | 공개 회의록(국회)에서 절대 성능 | parlamint-ko live-gold holdout, 정답은 sol·Sonnet 일치 단위 | s1: 핵심 73/152·틀린 6/747. s2(28/30 성공): 핵심 회수 0.4531(907), 담김+일부 0.822, 틀린 0.01859(3711), 종류 일치 0.69(671), 실비 $1.60 | 표본 30 으로 마감 | R/live/20261107T003736Z…, FR/stage-s1·s2.log |
| 11-06~07 | 절대 성능 AMI 한국어 번역 s1-5 (e046) → s2-10 (e060) | 〃 | ami-ko live-gold holdout | s1: 핵심 64/164·틀린 5/252. s2: 핵심 0.4255(275), 담김+일부 0.782, 틀린 0.01633(490), 실비 $0.48 | 표본 10 으로 마감 | R/live/20261107T030340Z…, FR/e046·e060 |
| 11-06~07 | 절대 성능 AMI 영어 s1-5 (e047) → s2-20 (e062) → s3-60 (e067) | 〃(영어) | ami-en live-gold holdout, CC BY 4.0 | s1 핵심 67/114, s2 283/516·틀린 26/1323. s3: 핵심 0.5367(1487), 담김+일부 0.827, 틀린 0.02431(3332), 종류 일치 0.6871(1029), 실패 0/60, 실비 $2.84 | 발행 | R/live/20261107T115742Z…, FR/stage-s3.log |
| 11-06~07 | 절대 성능 W3C TAG s1-5 (e048) → s2-20 (e063) → s3-40 (e069) | 〃 | w3ctag-en | s1 핵심 108/262·틀린 12/337(3.56%). s3: 핵심 0.4238(2107), 담김+일부 0.740, 틀린 0.02152(3021), 종류 일치 0.6544, 캐시 0.7195, 실비 $1.17 | 발행 | R/live/20261107T172450Z… |
| 11-06~07 | 절대 성능 TC39 s1-5 (e049) → s2-20 (e064) → s3-40 (e071) | 〃 | tc39-en, 회의당 명제 175~193 | s3: 핵심 0.4857(1929), 담김+일부 0.810, 틀린 0.01226(7013), 종류 일치 0.6157(1374), 실비 $2.62 | 발행 | R/live/20261107T213921Z… |
| 11-06~07 | 절대 성능 WebAssembly s1-5 (e050) → s2-20 (e065) → s3-50 (e068) | 〃 | wasm-en | s3: 핵심 0.4851(1107), 담김+일부 0.806, 틀린 0.01014(2368), 원장 위반 0.01437(2714), 실비 $0.85 | 발행 | R/live/20261107T153304Z… |
| 11-07 | 절대 성능 Ethereum ACD s1-5 (e051) → s2-20 (e066) → s3-40 (e070) | 〃 | eth-en, 각 단계 1회의 실패 | s3(39/40): 핵심 0.4312(1533), 담김+일부 0.790, 틀린 0.0181(2984), 종류 일치 0.751, 실비 $1.20 | 발행 | R/live/20261107T193100Z… |
| 11-09 | 절대 성능 TC39 ECMA-402 s4-60 (e077) | 넷째 단계: 새 원천 추가 | ecma402-en-s4, ELITR 은 정답 생성 실패로 건너뜀(QMSum 은 s1 에서 이미 실패, stage-s1.log) | 핵심 0.4735(2627), 담김+일부 0.754, 틀린 0.01471(4758), 종류 일치 0.7333(1830), 실패 0/60, 실비 $1.68 | 발행(#310). 실시간 합계 391회의(운영 64·공개 327) | R/live/20261109T022901Z…, FR/stage-s4.log, 메모 11-09 |
| 11-08 | 요약 절대 성능 운영 23 (e072) | 운영 회의 요약 등급 | ops2-ko-meeting-gold-holdout-23, 정답 명제 457 | 등급 4.40(n=185: 5:135·4:7·3:25·2:18). 단위별 회의 정리 3.435(23)·안건 4.712(139) | 발행 | R/meeting_summary/20261108T010407Z…, FR/summary-stage.log |
| 11-08 | 요약 절대 성능 AMI 한국어 10 (e073) | 〃 | ami-ko-meeting-gold-10, 정답 명제 167 | 4.145(n=55), 회의 정리 3.3(10)·안건 4.457(35)·헤드라인 3.9 | dev 발행 폴더 없음 | FR/e073, FR/summary-stage.log |
| 11-08 | 요약 절대 성능 AMI 영어 18 (e074) | 〃(영어) | ami-en-meeting-gold-18(60·20 후보는 사람 요약 없는 회의로 카드 실패), 정답 명제 331 | 4.398(n=113). 핵심 이해(회의) sol 4.556·sonnet 4.667(n=18), (안건) 4.805·4.844(n=77) | 발행 | R/meeting_summary/20261108T020533Z… |
| 11-09 | 요약 절대 성능 WebAssembly 50 (e076) | 〃 | wasm-en-meeting-gold-50, 정답 명제 831 | 4.458(n=310: 233·6·51·20). 핵심 이해는 판정 빠짐 2건으로 결측 | 발행(#310) | R/meeting_summary/20261109T012536Z… |
| 11-09 | 요약 절대 성능 Ethereum 40 (e078) | 〃 | eth-en-meeting-gold-40, 정답 명제 1239 | 4.584(n=428). 핵심 이해 판정 빠짐 26건 결측 | 발행 | R/meeting_summary/20261109T030525Z… |
| 11-09 | 요약 절대 성능 TC39 40 (e079) | 〃 | tc39-en-meeting-gold-40, 정답 명제 1358 | 4.549(n=514, 결측 1). 핵심 이해 판정 빠짐 48건 결측 | 발행 | R/meeting_summary/20261109T050918Z… |
| 11-09 | 요약 절대 성능 W3C TAG 40 (e080) | 〃 | w3ctag-en-meeting-gold-40, 정답 명제 1378 | 4.612(n=528). 핵심 이해 판정 빠짐 42건 결측 | 발행. LOG: 영어 4셋 4.46~4.61 | R/meeting_summary/20261109T112219Z… |
| 11-09 | EN 배포 지시문 채팅 전체 201 r1 (e075) | 영어 채팅 절대 성능 | chat-agent-pool-en-201, 판정 단위 222 | 등급 4.68(5:188·4:9·3:13·2:12). 정답 회수 0.6912(217), 주장 헛것률 0.05767(763), 인용 정확도 0.6003(628), 캐시 0.6167 | 발행(#310) | R/chat/20261109T012108Z…, 25583c566 |
| 11-06~08 | 회의 간 연결 확장(공개 묶음 ext·운영) | 연결 품질을 넓은 표본에서 | product-base-ext-r1(연결 6)·ib40(13) 등 | 연결 162건 틀림 8.6%(운영 3.4%) | 보고서 수치 | LOG 11-08, LX/20261107-203114…, FR/links-ext.log |
| 11-09~10 | 명제 연결 판정 정의 정렬 + 후보 c1(같은 대상 기준)·c2 (links-c1·links-c2·links-c1h) | 검토 화면 명제 연결의 큰 틀림을 줄이나 | 판정의 해결·승계 정의를 제품 정의에 맞춤(6d52023a3). tune 49묶음×2회차, holdout 14묶음×2 + ext 12묶음. 지시문 relation-candidate·pairs·verify | 정의 정렬로 3분류 틀림 32.7→22.2%. tune 짝 틀림 base 8/124·8/144 → c1 0/87·0/100, 쓸모 있는 연결 70·81 → 39·52. c2 3/99·1/105(base 5/138·6/127). holdout: 큰 틀림 18.6%→6.8%, 쓸모 있는 연결 −24% | 11-09 c1·c2 기각 → 11-10 사용자 A안(틀린 연결을 더 비싸게)으로 c1 **채택** #312 84430e11d | LOG 11-09, LX/20261109…lk-*·20261110…lkh-*, FR/links-c1/overrides.json |
| 11-09 | 연결 지도 안건 연결 신규 측정·agenda-chain 후보 (map-c1, map-tune/holdout/ops) | 웹 연결 지도의 안건 연결이 맞는가(첫 측정) | SUMMARY 를 묶음 순서로 돌려 agenda_links 기록, 정답=Codex sol·Sonnet 이 같은 앞 안건을 고른 것만. tune 19묶음(안건 337)·holdout 13묶음(216)·운영 holdout(53) | 줄기 정확도 tune 112/149(75%)→117/150(78%), holdout 70/92(76%)→72/85·74/85(85·87%), 운영 62~68%→73·75%. 줄기 회수 holdout 76~77%→78·80%. 판정 애매 41%→27%(같은 회의 절 추가) | cand2 **채택** #308 b54f0c346(ko meeting/agenda-chain), cand1 은 회수 −4%p 로 기각. 운영 배포는 사용자 실행 대기 | FR/pr-map.md, FR/links-map/definition.md, LX/20261109-121138-map-*/score-*.json, review-308.md |
| 11-02~09 | 정답 단위 구축 (gold-*.log, gold-meeting-*.log) | 측정용 정답 셋 만들기 | 실시간: 회의마다 sol·Sonnet 추출 단위의 일치로 확정. 요약: 사람 요약에서 명제 카드 | 실시간 셋: ops tune-29·holdout-13(v1·v2), ops2-23, parlamint-ko 5·30, ami-ko 5·10, ami-en 5·20·60, w3ctag 5·20·40, tc39 5·20·40, wasm 5·20·50, eth 5·20·40, ecma402 60. ELITR·QMSum 은 미완. 요약 카드 7셋 성공, ParlaMint·AMI 60/20 실패 | — | FR/gold-*.log, FR/stage-s*.log |

## 3. 측정 방법에서 배운 것

### 3-1. 2026-07-21 ~ 09-28

| 날짜 | 드러낸 실험 | 함정 | 고친 방법 | 출처 |
|---|---|---|---|---|
| 07월 | 골든셋 첫 실행 | 뜻이 아니라 철자를 검사 | 기대값을 고치기 전에 프롬프트 문제가 아닌지 확인 | `docs/llmops/eval.md` |
| 07-24 | APP-149 | 비율 하한(hit@1)은 상쇄된다 | 질문별 기준선 | `191bf3c5b` |
| 08-03 | APP-333 | 절대 점수 문턱이 정상 분포 한복판 | 문턱을 두 분포의 골에, 게이트와 숫자 분리 | `ISS/APP-333-…/spec.md` |
| 08-18 | v43·v49 | 기록의 뜻을 안 보고 셈(조인 한쪽 run_id, `None`) | 새 종류를 세기 전 1건을 실제 상태와 대조 | REGULATIONS §4 |
| 08-18 | v50·v51 | 규칙을 만든 자료로 채점, 비율만 보고 정밀을 안 봄 | 홀드아웃, 정밀·재현 같이. 손으로 지은 어휘 목록은 잣대로 안 씀 | REGULATIONS §1·§7·§8 |
| 08-18 | v52 | N<100 단위로 통과·미통과 선언 | "측정 불가 · 표본 n" 으로 적음 | REGULATIONS §2 |
| 08-18 | v53·v57 | 미커밋 33줄로 prompt_hash 가 달랐고, 크기를 안 재고 해석을 갈아탐 | 커밋 후 실행, 산출물에서 해시 재확인, 오염 크기 먼저 측정 | REGULATIONS §7 |
| 08-18 | v54 | 무작위 표본으로 드문 것을 찾음, 그물 안 비율을 모집단 비율로 | 무작위=비율, 표적=존재. 분모는 모집단 | REGULATIONS §2·§3 |
| 08-18 | v60 | 한 잣대에서만 사는 설명(범주 범위) | 같은 지표를 밖의 잣대로 한 번 더 | REGULATIONS §7 |
| 08-18 | 철회 17건 | 혼자 점검으로 잡은 것 1/19 | 상대·두 번째 판, 기계 검사 `check_retracted.py` | REGULATIONS §1 |
| 08-25 | 탐침 golden | 단위 golden 54건 통과인데 wire 스키마 결함(긍정 delta 94% drop). 작업 트리가 실행 중 편집됨 | worktree 로 커밋 고정, 더러운 트리 거부 | `probe-ontology-golden.md` |
| 08-25 | replay B1/C1 | 판정선이 재실행 폭 안, `--heymoa-ai` 미배선 | 복제 쌍 필수, 집계 전 head 확인 | `replay-probe-live-B1.md` |
| 08-26 | v082·v083 | 바닥을 한 쌍으로 잡음. `?`끼리 같다고 복제로 묶은 검사 | 복제 두 쌍 중 큰 값 | NUMBERS §21.1, v082 report §5 |
| 08-26 | v083 | 후보 단위 무작위 표집이 긴 세션에 지배됨(43%), 한 숫자에 분류기·STT·도메인이 섞임 | 세션(노트) 층화 | v083 report |
| 08-26 | v085·v082 | 변할 수 없는 값을 지표로 사전등록(0.0%). 실패 cycle 을 침묵으로 셈(25.8% → 8.4%) | 지표가 변할 수 있는지 코드로 확인, 오류는 분모에서 제외 | v085 report, NUMBERS §0 |
| 08-31 | 캐시 3% | Langfuse 진단의 처방 2/3 가 게이트웨이에서 무의미 | 처방 전 대상 환경에서 재측정 | `MEM/prompt-cache-hit-rate-is-3-percent.md` |
| 08-31 | APP-518·520 | 외부 계약 결함은 리뷰가, 공유 자원 충돌은 eval 이 못 봄 | eval 실행을 판정에 포함, 못 돌리면 "판정 못 함" | `MEM/eval-catches-what-code-review-cannot.md`, `MEM/eval-harness-does-not-assemble-production.md` |
| 09-01 | NUMBERS 정정 | 세션을 회의로 셈 | 노트 단위 층화·분모 | NUMBERS §14 |
| 09-02 | v090 | 전송 층 누락으로 150/549 cycle 유실, 자식 프로세스 생존으로 중복 실행($0.35) | 공통 수리 후 기준선 재실행, 원본 superseded 보존 | v090 report §4.2 |
| 09-03·04 | APP-554·539 | 케이스 단위 회차 편차(10/20, 16~17/20 뒤집힘) | 5회 다수결, 한 회차로 판정 안 함 | 각 `docs/eval.md` |
| 09-12 | APP-561 | 목 게이트웨이가 스키마를 안 봐 gemini 정수 enum 결함 통과 | 새 판정자 스키마는 실 게이트웨이 스모크 | `MEM/gemini-integer-enum-tool-schema-empty-args.md` |
| 09-18 | E1 | 케이스 하나를 안 찍고 226×2 실행 | 첫 케이스 `ok` 확인 뒤 전체 | `overnight-report.md` §3 |
| 09-19 | 조건 넷 | 기준선 1회차(34/42 가 천장) | 기준선도 같은 회차 수, 케이스별 회차 깊이 맞춤 | `MEM/baseline-needs-same-run-count.md` |
| 09-19 | 평가 셋 감사 | 문형 하나·표면 단서 셋을 분모로 | 문형 빈도·단서 z 검정·부정 라벨 유무 검사 | `MEM/borrowed-eval-sets-need-own-checks.md` |
| 09-19 | 자기 일치 측정 | 즉석 매칭 네 번이 33·80·50·93% | 대조는 채점기로만 | `MEM/use-the-scorer-not-adhoc-matching.md` |
| 09-19~20 | 동시 실행 8 | 배치 오류가 삼켜져 "덜 만든" 조건으로 보임 | 오류 행 수 먼저 확인, 동시 3까지 | `MEM/swallowed-stage-errors-look-like-clean-runs.md` |
| 09-19 | 리트리버 회차 | 대역 색인이라 축 하나만 잼 | 판정 전 어느 port 구현이 꽂혔는지 확인 | `MEM/benchmarks-shortlist-index-is-a-stub.md` |
| 09-25 | 학생 확인 | 회차 수가 다른 대조에서 깊이 5 평균이 무효 | 가장 얕은 깊이로 맞춤. `estimated_usd`($31.44)와 `actual_usd`($13.01) 구분 | `worklog.md` 09-25 |
| 09-25 | E1-1 | 실험 조건(배치 6줄)이 운영(평균 2.85줄)에 없던 모양 | 운영 게이트 재생으로 조건 대응 확인 | `worklog.md` 09-25 12:20 |

### 3-2. 2026-09-29 ~ 10-12

| 날짜 | 드러낸 실험 | 함정 | 고친 방법 | 출처 |
|---|---|---|---|---|
| 09-29 | APP-736 재생 | 옛 재생은 선별 색인이 대역(surface 0·semantic None)이라 축 하나로 돌았음. 뒤쪽 회차는 큐 넷이 겹쳐 지연·관계 수치가 오염 | 실제 색인으로 재고, 재생 큐는 둘 이하, 지연은 1·2회차만 믿음 | 메모 app-736-before-after-replay.md |
| 09-29 | Jev 물음 재작성 | 같은 96건을 보고 기준을 고쳐 AUC 가 오름(과적합). 조건을 알고 매긴 판정 | lane 재생 + 블라인드 판정을 검증으로, 개수보다 갈린 명제 내용을 먼저 읽음 | 같은 메모 |
| 09-30 | 회의 뒤 모듈 | 요약 손실 판정은 항목이 언급됐는지만 봐서 방향 오류·표시 문제를 못 잡음 | 렌더러로 펼쳐 읽기와 자동 표시 검사를 판정 단계로 | docs APP-603 spec · 메모 inspect-real-outputs-in-pipeline.md |
| 09-30 | 모듈 시간 측정 | Codex 가 운영 모델보다 약 3배 느려 절대 시간이 다름. 비율로 한 추정이 미측정으로 남음 | 시간은 게이트웨이 운영 모델로 따로 재기로 | docs APP-603 spec |
| 10-01 | APP-773 v4~v6 | 5회의 한 회차는 흔들림(±3건)과 차이를 못 가름. 작은 표본으로 판정 기준 완화를 제안함 | 프롬프트 문장 실험은 처음부터 회의 10개 이상·두 회차 | 메모 live-prompt-narrowing-loses-recall.md |
| 10-01 | 평가 루브릭 | 빈칸 개수만 세면 76%에 경고가 붙지만 대부분 애초에 할 일이 아님 | 개수 전에 내용을 읽고 축을 정함 | 메모 evaluation-countable-axes-in-code.md |
| 10-01 | APP-764 스모크 | 등급 평균·인용 비율로는 「잘린 전사만 읽고 없다고 답함」이 안 보임(14/26턴) | 채점과 별도로 질문·도구 결과·답을 기대값과 한 줄씩 대조 | 메모 inspect-real-outputs-in-pipeline.md |
| 10-01 | APP-764 | 답을 본 뒤 정규식·동의어·케이스 겨냥 줄 11개를 넣어 점수를 맞춤. 금지 정규식이 부정문에 걸리는 거짓 양성 | 전부 되돌림. 답을 본 뒤에는 기대값을 고치지 않고 거짓 양성은 기록만 | 메모 ideal-on-by-default-no-score-hacks.md · APP-764 artifact |
| 10-01 | 채팅 실험 계획 | 재생 모드 세 회차는 같은 답 셋(카세트는 키당 응답 하나). 첫 글자 지연은 녹음 transport 로 못 잼 | 회차는 녹음 모드로 카세트 폴더를 따로, 지연은 짝 검사·운영 지표로 | `docs/issues/APP-764-agent-execution/docs/experiments.md` 0절 |
| 10-02 | 채팅 ADR | 실시간 lane 의 「p95 15초」를 채팅 되돌림 조건에 옮겨 적음 | 다른 lane 수치를 옮길 때 출처 lane 확인. 채팅은 첫 글자 p95 하나 | 메모 chat-latency-is-ttft-only.md |
| 10-02 | APP-834 | 같은 실험 키를 옆 세션이 써 잔액 차이로 비용을 읽으면 섞임 | 원장으로 자기 실행분 확인($0.41 대 $3.09) | 메모 app-764-landed.md |
| 10-07~08 | 회의 간 연결 compare·pool | 운영 DB 가 내려간 회차가 회의별 평균을 깎음. 주입 재현율 분모를 지금 주입 파일에서 다시 읽음. 운영 4%는 분모 47의 운 | 그 회의가 든 회차 수로 나눔. 회차마다 실제 넣은 사례(`injected.jsonl`)를 저장해 셈 | 보드 `40-회의간-분석/03-아침에-볼-것.md` |
| 10-09 | 회의 간 연결 주입 | 같은 결론을 묶음 안에 여러 번 심어 재현율이 깎임(267/1043 중복) | Sonnet 판정으로 중복을 분모에서 뺌 | 보드 `50-실험-현황/01-후보.md` · `50-실험-현황/08-오늘-후보-결과.md` |
| 10-09~10 | APP-928 | 날짜가 다른 회차를 견줘 거짓 부재가 늘어 보임(같은 기준선 코드가 14 와 16). 측정 대역이 상황 블록과 모순 | 기준선과 후보를 같은 시각에 띄우고 공통 턴만 짝 비교. 같은 코드 두 회차의 폭(21 대 26)보다 작은 차이는 결론으로 안 씀 | docs APP-928 measurement.md |
| 10-09~10 | 실시간 안건 | 다수결 채점은 판정 하나가 튀면 안건 전체가 빠짐. 빈 답이 형식상 정상이라 성한 회차처럼 보임. 자와 정의를 밤새 여러 번 바꿔 회차 무효 | B-cubed 로 교체, 판정자끼리 값을 천장으로. 빈 답은 실패. 설계·자를 먼저 고정한 뒤 실험 | 보드 `70-실시간-안건/08-최종-리포트.md` · 메모 live-linking-node-without-jev.md |
| 10-09~10 | 프롬프트 개선 루프 | 갈린 사례를 정의 문장·예시로 넣으면 데이터셋 표적이 됨 | 일반 원리만, 실험 데이터에서 뽑은 예시 금지 | 메모 minimal-guidelines-not-example-targets.md, cross-meeting-teacher-student-loop.md |
| 10-10 | SE 회차 | 검증기가 호출마다 Codex 앱 서버를 새로 띄워 22.7GB 사용, OOM. run 을 멈춰도 2~3GB 고아가 남음 | 앱 서버를 한 번만 만들고, 멈출 때 부모 pid 로 고아를 찾아 끔 | 보드 `50-실험-현황/08-오늘-후보-결과.md` · 메모 codex-orphans-on-kill.md |
| 10-10~12 | 회의 간 연결 재채점 | 관계 정의를 고친 뒤 회차만 새 정의로 채점돼 「판정 흔들림」으로 오독. 이어 재채점에 `MEETING_LINKS_JUDGE=v3` 를 빠뜨려 14회차를 옛 프롬프트로 매김(등급 33% 바뀜) | 실행 스크립트의 env 줄을 그대로 복사, rejudge 는 변수 없으면 멈춤, 결과를 적기 전 판정 프롬프트 확인. 캐시 적중이 비정상적으로 빠르면(943건 7초) 의심 | 메모 meeting-links-judge-needs-v3-env.md · 정정 보고서 |
| 10-12 | APP-827 재생 | 옛 실험 회차(cdlm-r4)와는 명제 id 가 달라 맞댈 수 없음 | 기준선은 같은 데이터에 실험 구현을 함께 돌림 | 메모 app-827-landed-dev.md |

### 3-3. 2026-10-10 ~ 10-31

| 날짜 | 드러낸 실험 | 함정 | 고친 방법 | 출처 |
|---|---|---|---|---|
| 10-10 | 주기 확정 | luna 가 넷 중 둘꼴로 빈 안건·빈 소속을 냈는데 형식상 정상이라 실패로 안 잡힘. 반대로 「안건 없음」을 빈 답으로 보고 6번 중 5번 실패 처리 | 빈 답은 실패로 보고 최대 세 번, 「안건 없음」은 정상 답으로 구분 | 보드 `08-최종-리포트.md` |
| 10-10 | 주기 확정 | 다수결 채점은 판정 하나가 튀면 안건 전체가 빠짐 | B-cubed + 판정자끼리 값을 천장으로 | 같은 문서 |
| 10-15 | live-link | 출력에 「아님」을 놓을 칸이 없으면 모델이 가장 가까운 칸에 넣음. 스키마 오류를 실험 코드가 삼켜 빈 결과처럼 보임 | 문장보다 출력 칸(성립 여부·사유·인용 대조)부터 봄 | 메모 `live-relations-only-decision-basis-holds.md` |
| 10-15 | 개선 루프 | 구독 경로 성적이 운영 경로에서 재현 안 됨 | 채택 전 운영 동등 조건으로 한 번 잼 | 메모 `production-equivalence-before-adoption.md` |
| 10-16 | 관계 21회의 | 판정자 호출이 빠진 간선이 「잡음·갈림」으로 들어가 관대 값이 85~86% 로 보임(다 채우면 74~75%) | 채점을 두 번 이상 돌려 값이 같고 「판정 빠짐 0」일 때만 보고 | 메모 `missing-judgments-inflate-lenient.md` |
| 10-16 | 관계 트랙 | 판정자는 결정 인용 전부를, 운영 모델은 마지막 근거 한 줄만 봄(관대 약 12%p 차) | 판정자·정답지도 운영 입력과 같은 정보만 | 메모 `relation-eval-under-production-info.md` |
| 10-16 | 안건 트랙 | 밤새 정답지를 여섯 번 바꿔 개선을 확인 못 함. 옛 정답 기준 「배포선 통과」가 새 정답에서 무효 | 자를 고정하고 숫자 옆에 어느 정답인지 적음 | 메모 `agenda-track-loop-state.md`·`production-bar-95-lenient.md` |
| 10-16 | 안건·관계 트랙 | 바닥만 고른 작은 표본은 평균회귀로 속음(4회의 +5%p → 21회의 비김, 5회의 79% → 13회의 61·57%). 같은 판 두 회차가 69↔100% | 단계 확장(1→6→21회의), 판마다 두 회차, 사후 거름 수치는 결론으로 안 씀 | 보드 `06-병렬-트랙-개선.md` |
| 10-16 | 관계 10·11회 | 포매터가 판 목록을 여러 줄로 바꾼 뒤 문자열 치환이 실패해 새 판이 옛 스키마로 돎 | 판 목록 검사 추가, 무효 표시 후 재실행 | 같은 문서 |
| 10-17 | T4 | 합성 주입으로 잰 리트리버 진단(「RRF 이득 없음」)이 낙관치였음 | 실제 회의 정답지로 다시 잼(69→96%) | `HANDOFF-APP-604.md` |
| 10-17~18 | APP-604 transfer | 동시 16 호출의 최대 비용 예약이 잔액에 걸려 회차가 중단됨 | 무효 회차로 보존, 품질 전용 비교(호출 상한 8)와 지연 측정을 분리 | `APP-604-final-summary/plan.md` |
| 10-21 | 관계 복구 | 전부 「관계 없음」이면 정확도가 높음(전부 불성립 기준 95.09%). 빈 출력의 정밀도 | 보수 정밀도(보류도 오답), 빈 출력 정밀도는 미정, 종류를 꺼서 올리지 않음 | `final-report-ko.md`, APP-1273 `evaluation.md` |
| 10-22 | APP-1358 | 스키마 enum 이 지시문의 빈칸을 가려 옴 | 제약을 풀 때 지시문이 필드 형식을 말하는지 보고, 운영 입력 모양으로 재생 | 메모 `enum-removal-needs-prompt-label-rule.md` |
| 10-22 | APP-1322 | 자동 캐시 경계에 대한 docstring 가정이 실제와 다름 | Loki `cache_write_tokens` 와 청구액을 먼저 봄 | 메모 `gpt56-implicit-cache-writes-whole-request.md` |
| 10-23 | APP-1387 | 최종 정확도만 보면 「끝 띠 50% 바뀜」 증상을 놓침 | 끝 띠 변화량을 1급 지표로, 정답지 없는 지표·블라인드 비교 병행 | 메모 `live-agenda-end-change-half.md`·`agenda-is-discussion-segment.md` |
| 10-23 | relation-refine | 상대평가 자료에서 일부 system 메시지가 빠지고, 검색 제외 후보가 호출 실패로 표시됨 | 원본 보존 후 corrected 평가, 불완전 평가는 근거에서 제외 | `latest-report.md` |
| 10-25 | 영어 채팅 | 영어 부재 표현 표가 곧은 아포스트로피만 알아 거짓 존재가 29/36 으로 나옴. 채팅 대역이 v2 조회를 모름 | 채점 표·대역 수정 뒤 재측정 | `en-chat-baseline/report.md` |
| 10-25 | 영어 실시간·요약 | 판정 응답 하나가 사용량 없이 오면 상한 장치가 실행·채점을 통째로 멈춤(다섯 번). 판정자에 따라 근거 없음 0.19 대 0.05 | 가장 비싼 호출 값으로 세고 이어감(`ffd367324`), 절대값이 아니라 차이로 읽음 | `en-live-baseline-loop`·`en-summary-baseline-loop` report |
| 10-26 | S3 감사 | 같은 이름 baseline 이 시점마다 다른 지시문, 정답 버전이 바뀌어 생긴 재현 상승을 성능 향상으로 읽음 | SHA 로 동일성 확인, 정답 버전을 숫자 옆에 | `s3-relation-audit-20261026/report.md` |

### 3-4. 2026-11-01 ~ 11-12

| 날짜 | 드러낸 실험 | 함정 | 고친 방법 | 출처 |
|---|---|---|---|---|
| 11-04 | b2 holdout (e031·e032) | 벤치마크 배치 6줄 고정이 운영(평균 1.7줄)과 달라 핵심 담김을 0.266 으로 낮게 잼 | batch_lines 2, 데이터셋 `finalized_after_ms` 로 운영 게이트 모사 | LOG, benchmark-must-match-production-shape.md |
| 11-04 | gold-v2 재대조 | 정답 추출 지시문 영어 고정 → 한국어 회의 정답 Sonnet 몫 85%가 영어, 담김이 일부로 깎임 | 회의 언어로 추출(90e5c2c55), 전부 재대조 | LOG 11-04 |
| 11-04 | 실시간 c1·c2 tune | 다른 실행의 기준선과 맞대 「효과 없음」으로 기각 → 짝 비교에선 +4%p | 같은 실행 안 조건끼리 회의별 짝 비교. 그래도 holdout 으로 재확인 | 같은 메모 |
| 11-04 | 실시간 c1 holdout (e029·e030) | tune 에서 유의(p=.044)해도 holdout 은 −5%p | holdout 두 회차 같은 방향을 채택 조건으로 유지 | LOG 11-04 |
| 11-02~04 | 채팅 holdout | 지운 knowledge_summary 도구 기대 ~10건·거절 핵심어 수동형 누락으로 맞는 답을 위반 처리, 요약 대역이 늘 「요약 없음」 | 기대·대역 수정(e9f294773·856d38c57), 규칙 위반 223→211 | LOG 18:07, pr-1501.md |
| 11-04 | 3판정 다수결 | gemini-2.5-flash 가 5점에 몰림(e011 평균 5.00) | 관대한 계열은 다수결 한 표로만, 방향 일치는 Codex·Sonnet 으로 확인 | LOG, FR/e011-…-gemini |
| 11-04 | 요약 Sonnet 채점 (e009·e018 -sonnet) | 상한 $5 에서 멈춰 97/195 만 채점 — 부분 채점 평균이 전체처럼 보임 | grading.json 의 missing·stopped_by 확인 | FR/e009-…-sonnet/grading.json |
| 11-04 | Sonnet 5.5 판정 시도 | 강제 tool_choice 400, 오류에 사용량이 없어 「잔액을 셀 수 없음」으로 멈춤 | claude-sonnet-5 사용, cassette body 부터 확인 | sonnet-55-no-forced-tool-choice.md |
| 11-04 | 재채점 일반 | `grade --datasets` 가 카드를 못 찾아도 exit 0 → 옛 등급으로 κ=1.000. rejudge 는 태그가 아니면 0건을 조용히 끝냄 | 복사본의 grades·claims 먼저 삭제, 태그만 넘김 | benchmark-cli-silent-pitfalls.md |
| 11-05 | 회의 간 연결 재판정 | 제품의 「충돌」 관계가 판정 목록·집계·3분류에 없음, 호출 수를 고정 1 로 보고 | 교차 리뷰 3회로 추가, 호출 수는 미측정으로 비움 | review.md |
| 11-07 | 공개 s1·운영 23 (e052·e056) | 배치 하나 실패 = 회의 전체 탈락, 긴 회의만 골라 빠짐(23개 중 6~9개) | 재시도 3회(#304) 뒤 22/23 | pr-1501b.md |
| 11-08 | 요약 확장 (summary-stage.log) | 회의록 id 의 `/` 가 하위 폴더가 돼 카드 쓰기 실패(wasm·eth·tc39), ParlaMint 는 사람 요약 없음 | `/`→`%2F`(#307). ParlaMint 요약은 포기 | 67304a70b, FR/gold-meeting-*.log |
| 11-09 | 영어 요약 4셋 | 핵심 이해 판정 빠짐(2·26·48·42건)이 있으면 그 회차 지표를 내지 않음 | 결측으로 표기, 등급 평균만 보고 | R/meeting_summary/20261109T* |
| 11-06~09 | stage 스크립트 | 미커밋 파일이 있으면 run 이 거부(커밋 안 한 ops2 정답 카드·색인(stage-s1.log), 작업 중인 agenda_map.py(summary-stage.log)) | 워크트리를 깨끗이, 실패 줄을 로그로 확인 | FR/stage-s1.log, summary-stage.log |
| 11-09 | 명제 연결 판정 | 판정자의 해결·승계 정의가 제품 정의와 달라 틀림을 부풀림(32.7% 대 22.2%) | 판정 정의를 제품 정의에 맞추고 기존 실행 재판정 | 6d52023a3, FR/rejudge-links-def.log, LOG 11-09 |
| 11-09 | 연결 지도 리뷰 | relink 가 생성 때와 다른 안건 제목 사용, 실패 회의를 미연결로 채점, 변형마다 다른 회의 표본 | 제목 기록, 어느 변형에서든 실패한 회의는 모든 변형에서 제외 | review-308.md |
| 11-02~09 | 발행 보고서 전반 | 사용량을 못 읽은 호출이 1회라도 있으면 비용·토큰·캐시 지표 전체가 결측 | 실비는 manifest 로 따로 확인 | R/live/20261107T115742Z… 관측 표 |

## 4. S3 버킷 현황

2026-11-12 에 읽기 전용 목록(`aws s3 ls`, 한두 단계)으로 확인했다. 버킷은 `.env` 의 `BENCHMARK_RESULTS_BUCKET`(이름 `heymoa-prod-benchmarks-<계정>`)이고, `_meta/bucket.json` 이 2026-09-14 에 생겼다(버킷이 선 날로 읽힌다 — 추정). 객체는 지울 수 없게 되어 있다(`docs/design/experiments.md` 「결과 보관」). 실행 수는 `lanes/<lane>/runs/` 바로 아래 폴더 수이고, 기간은 실행 이름에 박힌 날짜다.

### 4-1. `lanes/` — `python -m benchmarks` 실행기가 자동으로 올린 결과

| 접두사 | 내용 | 실행 수 · 기간 |
|---|---|---|
| `lanes/live/runs/` | 실시간 명제 분류. 09-17 한국어 정제 95(`live-korean-curated-95-b/c/d`)·병렬 스모크, 09-18 종류 정의(`e1-kind-definition`·`e2-feature-derivation`·`e4-kind-definition-fixed`), 10-22~25 영어(`en-live-wiring-*`·`baseline-ami`·`baseline-pool`·`c1`·`c2`·`c3`·`ko-live-baseline-pool`·`codex-live-smoke`), 11-02~09 최종보고서(`fr-live-*` 정밀도 파일럿·tune-29·holdout-13·cand·b2·b2-c1·b2-c2·b2-prec, `sept-live-*`, `fr-abs-*` 데이터셋별 정답 holdout) | 78 · 2026-09-17 ~ 2026-11-09 |
| `lanes/chat/runs/` | 채팅. 09-17 `chat-golden11`, 10-03 `app848-progress-screen`(3), 10-06~09 `app928-*`(smoke·full·states2·ctl-default/review/meeting/meeting-low·prompt-new/old, 13), 10-10 `app1050-pool201-baseline/candidate`·`app929-injection`, 10-17 `openrouter-rerank-probe`, 10-25~26 `en-chat-pilot`·`base-1~4`·`ko-chat-base-1`, 11-02~09 `fr-chat-ko-hold-base/c1/c2`(회차 r1~r4, `-v2`·`-sonnet`·`-gemini` 재채점 포함)·`sept-chat-ko-holdout-61`·`fr-chat-ko-deployed-pool`·`fr-chat-en-deployed-pool` | 55 · 2026-09-17 ~ 2026-11-09 |
| `lanes/meeting_modules/runs/` | 회의 뒤 분석 모듈 실험. `modules-smoke`·`r1~r3`(+`codex`)·`tm`·`cap10/12/15`·`conc8/12/16`·`norel`·`concl`·`readon`·`synth`·`final`·`fast`·`fix`, 우리 회의 `ours-scale/final/fast/fix` | 43 · 2026-09-29 ~ 2026-09-30 |
| `lanes/meeting_summary/runs/` | 회의 요약. 09-17 `msum-edge27`, 10-25 `en-summary-wiring/base-1·2/c1-1·2/c2-1·2/final-replay`, 11-02~04 `fr-ko-summary-base-1·2/k1-1·2/base-holdout-1`(+`-sonnet`·`e009g/e018g-gemini`), 11-08~09 `fr-sum-ops2-ko/ami-ko/ami-en/wasm-en` | 25 · 2026-09-17 ~ 2026-11-09 |
| `lanes/series_modules/runs/` | 회의 묶음(시리즈) 단위 모듈. `series-m7-r1~3`·`series-dev-r1~3`·`replay-series-prod-s12-1~3`·`replay-series-fin-s12-1` | 10 · 2026-09-29 |
| `lanes/live_input/runs/` | 실시간 입력 재현. `live-input-smoke/r1~r3`·`series-live-input-r1~r3`·`latest-smoke`·`live-codex-smoke` | 9 · 2026-09-29 |
| `lanes/meeting_current/runs/` | 현행 회의 뒤 분석 기준선. `current-smoke/r1`·`r1~r3-codex`·`ours-scale-cur-r1` | 6 · 2026-09-29 ~ 09-30 |
| `lanes/relation_replay/runs/` | 관계 재생. `relation-replay-smoke/r1~r3` | 4 · 2026-09-30 |
| `lanes/meeting_relation/runs/` | 회의 안 관계(APP-922 에서 퇴역한 자리). `meeting-relation-smoke`·`mrel-edge27`·`mrel-prop22` | 3 · 2026-09-17 |
| `lanes/agendas/runs/` | APP-604 안건 실험. `app-604-agenda-links-20261018-topic-time-v5`·`app-604-agenda-titles-20261018-v6` | 2 · 2026-10-18 |
| `lanes/meeting_links/runs/` | 회의 삭제 뒤 재연결. `ai-deletion-sol3-20261019`·`ai-deletion-sol20-20261019` | 2 · 2026-10-19 |
| `lanes/meeting_evaluation/runs/` | 회의 평가. `meval-edge27` | 1 · 2026-09-17 |
| `lanes/project_relation/runs/` | 프로젝트 관계. `prel-projrel26` | 1 · 2026-09-17 |
| `lanes/project_summary/runs/` | 프로젝트 요약(APP-827 이 걷어낸 자리). `psum-projsum24` | 1 · 2026-09-17 |

합계 14 lane, 240 실행(2026-11-12 업로드 반영). 각 lane 에 `index/` 가 따로 있다(`lanes/chat/index/` 53 객체, `lanes/live/index/` 77 객체).

### 4-2. `experiments/` — 실행기 밖 연구 폴더를 손으로 보관한 것

| 접두사 | 내용 | 규모 · 기간 |
|---|---|---|
| `experiments/cross-meeting-links/` | 회의 간 연결. `runs/` 75 폴더, `summary-runs/` 20 폴더, `reviews/` 17 객체, 그 밖에 `series`·`series-ops`·`sections`·`classified`·`injections`·`injections-v2`·`translated`·`translated-ko`·`topic-hierarchy`·`relation-summary`·`_snapshots`, 루트에 `LOOP.md`·`journal.md`·`history.json`·`README.md` | 루트 파일 시각 2026-10-07 ~ 10-10 |
| `experiments/live-agenda/` | 실시간 안건·명제·관계 트랙. `agenda-track-1015`·`agenda-track-1016`·`proposal-track-1016`·`relation-track-1016`·`agenda-unify-1023` | 5 묶음 · 10-15 ~ 10-23 |
| `experiments/agenda-links/` | 회의 안 안건 연결. `cache`·`datasets`·`prepared`·`runs`(1 폴더) | 10 월 중순 (추정: 브랜치 `exp/agenda-links` 10-16) |
| `experiments/final-summary/` | 최종 요약 T1~T4 와 `_branches`, `HANDOFF-APP-604.md`(2026-10-17) | 트랙 4 · 10-17 |
| `experiments/live-relations/` | 실시간 관계. `recovery-20261021`·`refine-20261023`(8,260 객체)·`split-20261023`(3,292)·`compression-20261025`·`archive-20261025` | 5 묶음 · 10-21 ~ 10-25 |
| `experiments/en-live/` · `en-summary/` · `en-chat/` · `en-prompts/` | 영어 벤치마크(PRO-59). `baseline`·`loop`·`replay`·`results`(en-live 13 · en-summary 10 · en-chat 6 폴더)·`wiring`, 지시문 번역본(`analysis`·`chat`·`live`·`summary`·`phrases-and-labels`) | 10-22 ~ 10-26 |
| `experiments/APP-1160-chatbot-requirements/exports/` | 챗봇 요구사항 결과 보관 2 폴더. `20261019T054657Z`(파일 7,004·tar 163MB), `20261019T164327Z`(파일 13,329·원본 1.27GB → tar 222MB, 업로드 16:45Z 검증 완료). 둘 다 「실제모델 추가실행이나 새 품질 판정이 아닙니다」(README), `new_model_calls: 0` | 2026-10-19 (폴더 이름·`upload-receipt.json`) |
| `experiments/_archives/` | 2026-10-22 에 한꺼번에 올린 `tar.zst` 7 개: `relation-recovery-20261021`(약 3.0 GB)·`final-summary`(약 322 MB)·`live-agenda`(약 55 MB)·`agenda-bracket-20261022`(약 25 MB)·`cross-meeting-links`(약 22 MB)·`agenda-links`(약 3.6 MB)·`relation-precise-20261022`(약 0.4 MB) | 7 개 · 2026-10-22 |

### 4-3. 나머지

| 접두사 | 내용 | 규모 |
|---|---|---|
| `cassettes/` | 요청 본문 해시를 이름으로 한 모델 응답 녹음(`<sha256>.json`). 실험끼리 나눠 쓴다 | 209,784 객체(17.2GB, 2026-11-12 업로드 뒤 `aws s3 ls --summarize` 로 셈. 업로드 전 조사 때는 206,430). 가장 이른 수정 시각은 2026-09-17(10-26 목록 기준), 가장 늦은 것은 2026-11-12 |
| `datasets/` | 데이터셋 본문. 86 종 — 한국어 회의(`aihub-sessions-8872`·`meetings-sessions-88/161/161-curated`·`meetings-segments-2222`·`meetings-retraction-cases-60`·`ours-series-meetings-20`·`server-*`), 영어 공개 회의(`ami-meetings-171`·`hf-meetingbank-sessions-100`·`ethereum-acd-meetings-345`·`tc39-plenary-meetings-274`·`w3ctag-meetings-534`·`wasm-cg-meetings-808`·`nodejs-tsc-meetings-400`·`openjs-cpc-meetings-213`·`parlamint-es-meetings-30` 등), 질의(`qmsum-specific-queries-1576`·`elitr-en-queries-2482`), 채팅(`chat-agent-pool-177/201/en-201`·`chatbot-golden-11-en`), 합성(`synthetic-*` 14 종·`hardcase-*-en` 6 종·`temporal-contract-cases-240`), 11 월 정답 셋(`*-live-gold-tune/holdout-*`·`*-meeting-gold-*`, 단계 s1~s4) | 86 폴더 |
| `loadtests/capacity-20261020T054639Z/` | 부하·격리 용량 시험 1 회. `analysis.json`·`baseline.json`·`runs.csv`·`manifest.json`·`data-integrity.json`·`browser-verification.json`·`validation.json`·`report/`·`sources/`·`toolkit.tar.gz` | 1 회 · 2026-10-20 |
| `_meta/bucket.json` | 버킷 메타 | 1 객체 · 2026-09-14 |

11-12 추가 업로드 뒤 로컬 `fr-results/` 에만 있는 실행은 업로드 영수증(`storage.json`)이 없는 e006(`ko-chat-base-1`, 10-26)과 e007(`fr-chat-ko-base-r1`, 163건에서 끊긴 실행), 그리고 scratch 폴더뿐이다. 조사 시점에 빠져 있던 e039·e078~e080 은 11-12 에 올렸다.

## 5. 확인 못 한 것 · 추정

### 5-0. 조사 전체에 걸친 것

- S3 에만 있던 실행은 2026-11-12 에 작은 파일(`definition.yaml`·`manifest.json`·`grading.json`·`grades.jsonl`·`report.md`·`summary.json`)을 열어 확인했다. 09-17 여섯 자리 기준선, 10-17 rerank probe, 10-19 `ai-deletion-sol3/sol20` 의 수치는 해당 행에 옮겼다. 09-29~30 의 `live_input` 9·`meeting_current` 6·`relation_replay` 4 는 폴더마다 `definition.yaml`·`manifest.json`·`records.jsonl` 셋뿐이라 채점 수치가 버킷에 없다(측정·기록된 적 없음, 확정).
- `cassettes/` 는 객체 수만 셌다(업로드 전 206,430, 업로드 뒤 209,784). 어느 실험의 녹음인지는 가르지 않았다.
- 기간 경계가 겹치는 10-10 ~ 10-12 의 행(회의 간 연결 결론, 실시간 안건 첫 설계)은 2-2 와 2-3 양쪽에 있을 수 있다. 수치가 다르면 발행 보고서(`docs/reports/meeting_links/`)가 정본이다.
- Linear 이슈와 docs 레포의 spec 본문은 일부 구간(회의 뒤 모듈, APP-928)에서만 읽었다. 이슈 댓글에만 남은 측정은 빠졌을 수 있다.
- 최종 보고서 본문(Claude Docs 「HeyMoa AI 최종보고서 — 벤치마크와 개선 근거」)은 2026-11-12 에 읽고 영역 보고서와 두 차례 맞대어 본문을 고쳤다. 수락을 기다리는 제안 다섯 건(공개 회의 327개·모두 391개, 평가 데이터 64건·327건과 holdout 35회의, 오타 셋, 「영어는 다시 재지 않았다」 항목 삭제, 실험 키 지출 $99.6)은 아직 본문에 들어가지 않았다.

### 5-1. 2026-07-21 ~ 09-28

- S3 `lanes/live` e004/e006/e007-live-korean-curated-95-b/c/d, e005-live-parallel-smoke: S3 `definition.yaml` 은 조건이 `baseline` 하나인 녹음 실행이다(`meetings-sessions-161-curated`, 한도 $60). 버킷 폴더에 `records.jsonl` 뿐이고 채점 파일이 없어 품질 수치는 측정·기록된 적 없음(확정). 레포의 "초반 kind 실험" 한 줄과 달리 조건 비교는 없다.
- S3 meeting_evaluation/meeting_relation/meeting_summary/project_* 의 `…-edge27`·`prop22`·`projrel26`·`projsum24`: S3 `definition.yaml` 로 확인했다 — 여섯 모두 `kind: baseline`·`mode: record`, 데이터셋은 APP-595 합성 셋, 판정 gemini-2.5-flash. 등급 평균은 2-1 표 09-17 행에 옮겼다. 레포·메모에는 없고 버킷에만 있다.
- E4 비용이 `experiment-charter.md` $1.66 과 `mistakes.md:650` $2.30 으로 갈린다. 어느 쪽이 맞는지 미확인.
- e5 표본이 문서마다 50건·55 케이스로 다르다. 관계 pilot 의 실행 날짜도 문서에 없다(파일은 09-29 에 커밋).
- `ISS/APP-600-…/findings.md`(570KB)·`mistakes.md`(220KB)·`overnight-report.md`(193KB)는 목차와 일부 절만 읽었다. 09-19 의 세부 측정(두 번 뽑기 −30~33%, 관계 문턱, 종류별 안정성 등)은 행으로 못 옮겼다.
- ontology v1~v42, v44~v48, v58, v61~v71, v074, v077~v081, v087~v089 는 아카이브에 보고서가 없다. NUMBERS 가 인용한 값만 08-18 묶음 행에 넣었다.
- 측정 없이 내린 ADR: `2026-07-23-embedding-in-mvp`(질문 유형 정성 비교), `2026-07-31-no-analysis-concurrency-cap`("잴 수 없다"), `2026-08-03-responses-api-without-server-state`(되돌림 문턱 0.5·0.25 만), `2026-08-08-section-timeout`(12 → 55초, 사용자 한계선), `2026-09-28/29 live-stream·polling`(목표 p95 15·30초만). 수치 없음.
- APP-150·APP-365(병렬 도구)·v086 프롬프트 수정은 문서가 스스로 "eval 미실행/미검증"이라 적었다. 이후에도 검증은 없다(확정). APP-150: ragas 문턱 캘리브레이션 커밋이 없고 07-31 `d258afae0` 가 AnswerRelevancy 를 게이트에서 뺐다. APP-365: ADR 이 지금도 active 인 채 「이 결정은 eval로 검증되지 않았다」로 남아 있고, 병렬 설정은 10-02 APP-605 구조 개편 뒤에도 유지된다(전후 맞댐 없음). v086: NUMBERS §21.4 가 「고쳤으나 검증 못 했다」로 끝나고, APP-452 문서와 v088·v090 어디에도 「있다는데 안 냄」 비율을 다시 잰 기록이 없다.
- 골든셋 첫 실행의 날짜와 "셋이 실패"의 셋째 사례는 `eval.md` 에 없다(불릿은 둘).
- S3 버킷 이름은 계정 번호가 들어 있어 적지 않았다.

### 5-2. 2026-09-29 ~ 10-12

- S3 실행 이름과 조건의 대응은 추정이다. cap10/12/15 = 주제 상한, conc8/12/16 = 동시 실행 수, norel = 관계 없이 경계, concl = `conclusion_kinds`, synth = `decision_synthesis`, modules-tm = 시간 축 병합, ours-* = 우리 회의 15개로 읽었고, 근거는 exp/meeting-modules-dev 커밋 제목과 APP-603 spec 뿐이다. readon·final·fast·fix 의 조건은 확인하지 못했다.
- lanes/live_input 9회, lanes/meeting_current 6회, lanes/relation_replay 4회는 커밋 제목 말고 결과 수치를 찾지 못했다. series_modules 는 「36건 중 5건 틀림·해결 3/3 틀림」 한 줄뿐이다.
- APP-773 v1~v6 의 버전별 수치는 저장소에 없다. 메모에 범위(잡음·없는 결정 55~70% 감소)와 표본 확대 결과만 있다. v1 의 「6시간」은 메모 기록이다.
- APP-764 보류 셋 표의 열 이름은 아티팩트 HTML 에서 순서로 읽었다(정답 수·거짓 부재·첫 글자 p95·턴 p50/p95·걸음 수 순으로 추정). APP-848 20케이스 표는 열을 가르지 못해 두 문장만 옮겼다.
- APP-829 는 판정자가 gemini 인 발행 보고서와 아티팩트 표의 값이 서로 다른 지표다(보고서는 회수율·주장 라벨, 아티팩트는 등급·범위 밖). 같은 실행인지는 확인하지 못했다(추정: 같은 e071).
- 회의 간 연결 10-06~10-10 회차의 본문·journal.md·LOOP.md 는 로컬에 없다. `~/heymoa-experiments/cross-meeting-links/runs/` 에는 11월 회차만 남았고 `cross-meeting-links-ext` 도 11월이다. 10월 수치는 보드와 발행 보고서에서만 옮겼다.
- `~/heymoa-experiments/morning-questions.md` 는 10-23 밤 기록이라 이 구간 밖이다.
- exp/quality-bigtest, exp/load-isolation-capacity 는 dev 대비 고유 커밋이 없다. 빅 테스트 결과는 #213 본문의 Codex 한 회차 수치로 본다(추정).
- exp/app-922-baseline 은 문서 커밋 둘뿐이고 벤치마크 수치가 없다. APP-922 plan 의 수치(다듬기 41호출/4 변경, 준비 117초·35만 쌍, 요약 60→11초 추정)는 10-06 운영 로그에서 잰 것이다.
- APP-1050 새 셋(웹이 필요한 질문 약 20개)의 엔진 비교, APP-928 의 두 계열 판정 채점, 회의 간 연결 확인용 운영 회의 5개는 이 구간에 돌지 않았다.
- 09-30 열린 시도 가드 ADR 의 부하 수치는 표본·회차 기록이 없다.

### 5-3. 2026-10-10 ~ 10-31

- 채팅 rerank probe(10-17)는 S3 `report.md` 를 읽어 2-3 표에 옮겼다. 보고서가 「APP-1160은 그래프 이웃에 RRF를 적용할지 검증하고 … 추가 리랭킹이 필요하지 않습니다」라고 적어 APP-1160 의 reranker 미도입과 직접 이어진다. 12사례·모델당 1회의 탐색이라 우열을 확정하지 않는다고 보고서가 스스로 적는다.
- S3 `ai-deletion-sol3·sol20-20261019` 의 `report.md` 를 읽었다. sol3 는 Codex gpt-6-sol(medium) 을 12사례 묶음으로 3회 독립 실행해 exact 33/33·부분 변경 제약 3/3, 12사례 전부 세 실행 일치다 — APP-1253 plan 의 「Sol 독립 3회 검증」이 이것이다. sol20 은 새 의미 사례 12 + 변형 8 = 20입력 × 3회로 exact 51/54·제약 6/6, 안건 연결 재현 102/105(0.971), 제목이 헷갈리는 사례(case05)가 세 실행 모두 안건 연결을 놓쳤고 APP-1253 artifact 가 이 수치를 인용한다. 「그룹 실험 4/4」는 그 앞의 Luna 그룹 실험으로 sol3 정답지의 출처이며 버킷에는 없다.
- `live-relation/recall-1023`, `agenda-links` smoke, 10-13 명제·구조 평가 계획은 집계 결과 문서가 없어 수치를 못 적었다.
- 명제 재현도 트랙은 보드 기록이 「일곱 판 재현도」 실행 대기에서 끝난다. 로컬 `fidelity/*__5.json` 값은 옮겼으나 어느 판을 채택했는지는 기록에 없다.
- 영어 채팅 base-4 의 「기준선·후보」 칸이 각각 어느 회차인지, 커밋 본문의 0.694 가 어느 회차 평균인지는 대조하지 못했다.
- `exp/relation-recovery`·`relation-split`·`relation-refine`·`relation-compression`·`live-relation-recall`·`load-isolation-capacity`·`agenda-links` 로컬 브랜치는 dev 대비 커밋이 0개다. 실험 본체는 로컬 홈과 S3 에만 있다.
- S3 내용은 10-26 시점 목록(`bucket-inventory.json`)으로만 확인했다. 10-27 이후 올라간 것(영어 전체 파이프라인 등)은 목록에 없다.
- 10-22 `_archives` 묶음의 목적(로컬 정리)과 APP-1054 시점 실험 날짜 경계(10-09 밤 시작)는 추정이다.
- APP-1160(10-20, 챗봇 조회 경로)의 「실제 모델 품질 감사 FAIL/PARTIAL/NOT_RUN」과 S3 `experiments/APP-1160-chatbot-requirements`(390MB)는 이 표에 넣지 않았다. 390MB 는 10-19 의 결과 보관 묶음 둘(163MB·222MB)이고 README 가 「실제모델 추가실행이나 새 품질 판정이 아닙니다」라고 적는다(tar 본문은 열지 않았다). 품질 감사는 `review.md` 에 있다: 성공 기준 12개 중 FAIL 1·NOT_RUN 1·한정 PASS 1·PARTIAL 9(검색 부록 4절), 실제 모델 비교는 8~10회 단위이고 「실제 모델의 성공 기준12개 충족을 선언하지 않는다」.
- 10-14 부하 시험(LT-* 노트 28개, 동시 녹음 25)은 다른 문서에 언급만 있고 자체 보고서를 찾지 못했다.

### 5-4. 2026-11-01 ~ 11-12

- 최종 보고서 본문(Docs)은 2026-11-12 에 읽었다(위 항목 참고). 「391회의·지출 $99.6」은 이후 확인했다: 영역 보고서가 실행 폴더로 운영 64 + 공개 327 = 391 을 다시 셌고, 지출은 `fr-results/stage-s4.log` 의 `usage=99.5526`(11-09)이다. 「332회의」는 11-08 시점의 중간 값이다.
- LOG 의 짝 비교 수치(11:0, 32:17, 18:4, p 값, 0.266→0.333, 6.05%→2.27%, 6.37→2.26%)는 FR/tools/paired.py·sept_vs_now.py 산출로 보이나 출력 파일이 없어 재계산하지 않았다. 표의 「합산」 값과 분모·평균 방식이 달라 숫자가 조금 다르다.
- 추정: `-v2` 접미사는 기대 수정(e9f294773) 뒤 재채점이다(-v2 네 회차 평균 4.67·4.83 이 아티팩트 수치와 일치). e012·e015 의 -v2 는 주장 판정 0건이다.
- 확인: #312 의 holdout 수치(18.6%→6.8%, −24%)는 links-c1h(h1·h2·ext) 합산이다. 쓸모 있는 연결 42→32 와 후보 짝 틀림 3/44 는 맞지만 기준선 18.6%(13/70)는 summary.json 의 짝 틀림(11/70)이 아니라 「큰 틀림」(엉뚱한 연결 + 닫음·바꿈 오판)이다. 회의 간 연결 영역 보고서가 links.jsonl 에서 13/70 → 3/44 로 다시 셌다(Fisher p=0.10).
- 회의 간 연결 162건은 네 실행의 합이다: tune 125, holdout 18, AMI 비시나리오 확장 6·13. 엉뚱한 연결은 지금 파일로 8/125(6.4%)·2/18·1/6·2/13, 합 13/162(8.0%)이고 작업 로그의 8.6%(14/162)는 재현되지 않는다. 운영 회의에서 나온 연결만 세면 2/59(3.4%)다(tune 실행 안 57건, holdout 실행 안 2건). summary.json 은 11-02 첫 판정본이고 재판정은 links.jsonl 에만 있다.
- 채팅 c2(e014·e016)는 등급 파일이 없어 수치 없음. e007 은 manifest 없음(FR/scratch-e007 에 기록만).
- 요약 보고서 한계 절의 「데이터셋 본문이 아니라 샘플로 물러선 표본」은 표본 차이가 아니다. 실행 기록의 `dataset_origin` 이 `samples` 일 때 발행기가 자동으로 붙이는 줄이고(`provenance.py`), 그 데이터셋들은 본문을 `samples/` 폴더에 전부 두는 형식이다. 이 문구가 든 발행 보고서 16개 모두 표본 수가 기대와 같다(기대 N·나옴 N).
- AMI 한국어 요약 10(e073)은 dev 에 발행 폴더가 없다. #306 본문은 「실시간 9」라 적었지만 그 시점 live 폴더는 10개다(합계 14 는 일치).
- 체크리스트의 「실시간 안건·관계 본 실행」은 미완으로 남았다(벤치마크 실시간 경로가 안건·관계를 안 잼). pipeline-1106 이 대신한 범위는 4회의×2언어뿐이다.
- 11월의 비-벤치마크 측정: 11-05 5개 동시 회의 검증(APP-1506, 수치는 docs 레포 PRO-48 문서라 이 레포에 없음), 11-10 RDS 여유 메모리 경보 최저 96MB(APP-1545 커밋 본문, 원인은 「추정」으로 적힘). 실험으로 설계된 것은 아니다.
- e006(10-26 KO 채팅 기준선 4.83, n=222)은 fr-results 에 있으나 이 구간 밖이다.
