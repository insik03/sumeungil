# Hybrid AI 구현 계획 및 운영

## 2026-12-18 운영 복구 기록

- 서울 GCP 배포에서 코스 생성 모델은 `GEMINI_MODEL=gemini-3.1-flash-lite`로 지정했다. 예시 코스에서 장소별 이유, 제목, 요약 생성을 확인했다. 일반 관광지와 축제 요약은 로컬 Ollama를 계속 사용한다.
- 배포 시 `deploy/.env`와 런타임용 `deploy/.backend.env`의 설정을 일치시킨다. 지도용 공개 ID가 바뀌면 프런트엔드를 다시 빌드한다. Gemini 키와 로그인 비밀키는 프런트엔드에 전달하지 않는다.
- 관리자 AI 사용량 탭에서 서버 재시작 이후 Gemini 요청 수와 평균 응답 시간을 확인한다. 재시도도 별도 요청으로 집계한다. 일일 코스 요청 상한과 외부 API 호출 횟수는 서로 다르다.
- 매일 한국 시간 03시 30분에 시작하는 작업은 요약 저장소의 `refresh-report.json`에 최근 실행 상태와 집계를 남긴다. 첫 실행 전에는 대기 상태다. 관광지 신규 등록은 기존 시드 갱신 절차가 필요하다.

## Phase 1 — 저장소 분석

- Python/FastAPI 백엔드, Next.js/React/TypeScript 프론트엔드.
- 사용자·프로필·코스·커뮤니티는 PostgreSQL, 관광지는 TourAPI 수집 후 `spots_seed.json`과 `JsonSpotRepository` 사용.
- 축제는 TourAPI와 표준데이터를 `festival_service`에서 합쳐 메모리에 캐시. 날짜·주소는 구조화된 원천 필드.
- 기존 `LLM_PROVIDER`가 온보딩, 관광지 요약, 팁, 코스 전부를 전환.
- 관광지 상세는 사전 생성 JSON → 메모리 캐시 → 실시간 추론. 기존 배치는 ID만 확인해서 원문 변경을 감지하지 못함.
- 코스는 최대 후보 수 제한, ID 화이트리스트 검증, 원천 레코드 결합을 이미 구현. Haversine/2-opt 및 Tmap도 존재.
- Docker Compose 단일 서버, uvicorn worker 1, Ollama와 PostgreSQL은 내부망. 검증은 `backend/scripts/verify_*.py`.

## Phase 2 — 변경 계획

- 수정: AI factory·deps·courses API, 설정/환경변수, 관광지/축제 상세 및 코스 후보 요약 연결, 배치, Compose, README, 관련 회귀 검증.
- 신규: 공용 로컬 추론 전송 계층, 버전/해시 기반 영구 요약 캐시, 축제 배치, Hybrid 회귀 테스트.
- DB 스키마 변경 없음. 기존 JSON 저장 구조를 확장하고 `/app/data/ai-summaries` 볼륨에 원문·요약·메타데이터 저장.
- 일반 AI는 Ollama 전용. 코스 선택·설명은 Gemini 전용. 기존 전역 스위치가 남아 있어도 일반 AI가 Gemini로 전송되지 않도록 factory를 분리.
- 요약 실패는 제한된 배치 재시도 후 다음 항목으로 진행. 상세 요청에서는 추론하지 않고 원문 발췌로 폴백.
- 로컬 호출은 concurrency 1, 대기 포함 timeout, context/output 제한. 배치 간 OS 파일 잠금과 Ollama 서버의 직렬 처리도 적용.
- 검증: 외부 호출 없는 stub 기반 정상/실패/중복/변경/배치 테스트 및 기존 코스/팁/보안 회귀.

## 모델과 런타임 근거

기존 Ollama 컨테이너/HTTP 연결을 유지한다. 별도 런타임을 도입할 필요가 없고 모델을 프로세스에 상주시킬 수 있다.
기본 모델은 `qwen3:4b-instruct-2507-q4_K_M` (4.02B, Q4_K_M). 모델 파일 크기는 실행 시 RAM 사용량과 다르다.

- [Ollama 모델 정보](https://ollama.com/library/qwen3:4b-instruct-2507-q4_K_M)
- [Structured Outputs](https://docs.ollama.com/capabilities/structured-outputs)
- [Ollama FAQ: context, keep_alive, concurrency 및 queue](https://docs.ollama.com/faq)

2 vCPU에서의 실제 처리량, 메모리 피크, 한국어 요약 품질은 대상 서버에서 측정해야 한다. JSON 스키마와 프롬프트는 사실 정확성의 보증이 아니므로 공모전 시연 데이터는 원문 대조 검수가 필요하다.

## 운영 실행

로컬 개발은 `backend/.env.example`, Docker는 `backend/.env.production.example`을 참고한다.
기존 Gemini 모델 설정은 유지했다. 계정에서 사용 가능한 모델인지 운영 환경에서 확인해야 한다.

```bash
# deploy/에서, 배포 승인 후 수행하는 운영 절차
docker compose up -d --build backend ollama frontend
docker compose exec ollama ollama pull qwen3:4b-instruct-2507-q4_K_M
docker compose exec -T backend python scripts/refresh_summaries.py
docker compose exec backend python scripts/build_spot_summaries.py --limit 50
docker compose exec backend python scripts/build_festival_summaries.py --limit 50
docker compose exec backend python scripts/build_spot_summaries.py --all --report-only
docker compose stats --no-stream
```

Docker Compose의 백엔드는 매일 한국시간 03:30에 `refresh_summaries.py`를 실행한다.
배포 직후 바로 처리하려면 위의 수동 실행 명령을 한 번 실행한다. 자동 실행을 중지하려면 Compose의 `.env`에 `SUMMARY_REFRESH_ENABLED=false`를 설정한 뒤 백엔드를 다시 생성한다.

축제 배치는 TourAPI와 표준데이터의 현재 축제 목록에서 한 번에 최대 25건을 확인한다. 관광지 배치는 TourAPI 동기화 목록에서 최근 3일 수정분 중 숨은길에 등록된 장소를 최대 60건 먼저 확인하고, 기존 관광지 목록도 최대 100건씩 순회한다. 전체 장소를 확인하는 데 걸리는 시간은 원천·Ollama 응답과 목록 크기에 따라 달라진다. 새 관광지를 추천 목록에 추가하는 작업은 기존 `spots_seed.json` 수집 및 배포 절차를 따른다.

확인 위치는 `/app/data/ai-summaries/refresh-positions.json`에 원자적으로 보관한다. 원천 쿼터 소진이나 실행시간 제한 때 완료한 위치부터 다음 실행에서 이어간다. 자동 배치는 설명당 재시도를 생략하며 연속 추론 실패가 나면 중단한다. 동일 원문은 요약을 재사용하며, 새로 생성한 요약은 검증을 통과했을 때만 표시한다. 생성 대기 중에는 상세 화면에 원문 발췌를 표시한다.

두 배치는 같은 OS 파일 잠금을 사용한다. 중복 실행은 즉시 실패하며 프로세스 종료 시 잠금이 해제된다.
원문과 처리 상태는 추론 전에 저장하고, 성공·실패마다 파일을 원자적으로 교체한다.
실패한 항목은 다음 배치에서 재처리한다. TourAPI 429가 제한 재시도 후에도 계속되면 배치를 중단한다.
LLM 실패는 항목마다 최대 한 번만 재시도한다. 원천이 바뀌지 않아도 변경 감지를 위해 원천 API 조회는 수행한다.

영구 캐시: `SUMMARY_STORE_DIR/{spot|festival}/{id}.json`.
주요 필드: `source`, `sourceHash`, `status`, `updatedAt`,
`result.summary`, `result.sourceHash`, `result.modelName`, `result.promptVersion`, `result.generatedAt`.
원문은 HTML 제거·유니코드/공백 정규화 후 보존한다. 프롬프트나 출력 검증 규칙 변경 시 `SUMMARY_PROMPT_VERSION`을 올린다.
새 모델 가중치로 같은 태그를 덮어쓰는 운영은 피하고 모델 태그/프롬프트 버전도 함께 변경한다.
과거 `spot_summaries.json`은 이 메타데이터가 없어 자동 이관하지 않는다. 새 배치가 끝날 때까지 원문 발췌가 표시된다.

`/app/data` 볼륨을 유지해야 재배포 후에도 캐시가 남는다. 사용자 DB 마이그레이션은 없다.
캐시는 재생성할 수 있지만 느린 CPU 추론 비용을 고려하면 볼륨 백업에 함께 포함하는 편이 좋다.

## API/UI 변경

- 관광지 `ai_summary`: 유효한 로컬 배치 요약, 없으면 원문 발췌. `ai_provider="ollama"`이면 AI, `null`이면 발췌로 표시.
- 축제 상세: 기존 `description`을 보존하고 선택 필드 `ai_summary`, `ai_provider` 추가. AI 요약과 원문을 함께 볼 수 있다.
- 온보딩·팁: 기존 API 계약 유지, 로컬 제공자와 기존 규칙/정적 폴백 사용. Gemini 표시를 일반 AI 표시로 변경.
- 코스: 기존 하루 코스 모델과 최대 30개 관광지 후보 검색 유지. ID 검증 뒤 원천 데이터로 조립한다.
- 관리자 AI 한도 화면과 `/health/llm`: Gemini 코스 제공자를 표시하고 새 로컬 캐시의 유효 요약 수를 집계한다.

현재 코스 API에는 다일 일정과 축제 정차 지점을 표현하는 계약이 없다. 이번 변경은 기존 하루 관광지 코스를 유지하며,
축제를 코스 정차 지점으로 통합하거나 숙박 일정을 추가하지 않는다. 이는 별도 API/화면 설계가 필요한 확장이다.
거리 계산은 기존 Haversine/2-opt(선택 장소 정렬)와 Tmap(구간 거리/시간)을 유지한다.

## 장애와 자원 한도

- 사용자 상세 조회는 LLM 장애와 무관하게 캐시/원문 발췌를 반환한다. 원문도 없으면 null.
- 로컬 요청은 프로세스당 실행 1개 + 대기 최대 4개이며, 대기 포함 전체 timeout 후 기존 기능별 폴백으로 처리한다.
- Ollama 컨테이너는 parallel 1, loaded model 1, queue 4, context 4096, memory 6GB, CPU 1.5로 제한한다.
- 생성 요청은 num_thread 2, num_ctx 4096, num_predict 512. 모델 keep_alive=-1로 반복 로딩을 줄인다.
- 메모리 한도 초과로 Ollama 프로세스가 종료될 수 있다. 요약 배치는 실패 상태를 기록하고 조회는 원문을 사용한다.
- 배치 실행 중 온보딩/팁의 로컬 요청은 대기하다 폴백될 수 있으므로 수집/요약은 사용량이 낮은 시간에 실행한다.
- Gemini 키 누락, JSON 오류, API 오류/timeout은 기존 코스 생성의 규칙 기반 결과/설명 생략으로 처리한다.
- 로그에는 요청 결과, 지연, 재시도, 배치 생성/실패 수, fallback 여부를 기록한다. 새 배치의 httpx URL 로그는 끈다.

## 검증 명령

```bash
cd backend
python -m compileall -q app scripts
python scripts/verify_hybrid_ai.py
python scripts/verify_gemini_provider.py
python scripts/verify_spot_summaries.py
python scripts/verify_course_picker.py
python scripts/verify_course_llm_caps.py
python scripts/verify_detail_images.py
python scripts/verify_course_payload.py
python scripts/verify_security_boundaries.py
# DATABASE_URL이 테스트 PostgreSQL을 가리키는 환경에서:
python scripts/verify_tips.py
cd ../frontend
npm ci
npm run lint
npm run build
```

Hybrid 테스트는 실제 API 호출 없이 JSON 오류·누락·빈값·연결 실패·timeout·5xx·모델 404,
해시/모델/프롬프트 변경, 캐시 손상, 재시도 상한, batch 잠금, 재개,
축제 두 소스, 상세 조회의 추론 미호출, Gemini ID 검증·키 누락·quota/API 오류를 확인한다.
실제 서버의 OOM 복구와 모델 다운로드, TourAPI 및 Gemini 실호출, 브라우저 시연은 배포 전 별도 확인 항목이다.
