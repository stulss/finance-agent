# finance-agent

회사 이름을 넣고 질문하면 공시를 찾아 근거와 함께 답하는 에이전트. 학습·포트폴리오용 개인 프로젝트이며, 끝나면 프로젝트 결과보고서를 만든다.

현재 상태: 1단계(공시 수집) 완료. 확장 계획은 `docs/진행계획서.md` 7장.

## 폴더 구조

설계와 전체 구조는 `docs/01_기획.md`에 있다.

```text
app/
  dart/        OpenDART 호출
  storage/     DB 저장·조회
  services/    수집·조회 기능
  collector/   기존 dart.py (dart/로 나눠 옮긴 뒤 삭제 예정)
tests/         테스트
docs/          문서
```

## 설치와 실행

Python 3.13, Docker Desktop, OpenDART 인증키가 필요하다. 프로젝트 폴더의 PowerShell에서 순서대로 실행한다.

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\pip install -r requirements.txt
```

`.env.example`을 `.env`로 복사해 값을 채운다 (이미 `.env`가 있으면 덮어쓰지 않는다).

```powershell
docker compose up -d --wait
```

```powershell
.venv\Scripts\python -m app.services.sync init
```

```powershell
.venv\Scripts\python -m app.services.sync companies
```

```powershell
.venv\Scripts\python -m app.services.sync disclosures 삼성전자
```

```powershell
.venv\Scripts\python -m pytest -q
```

- PC를 다시 켜면 Docker Desktop을 켜고 `docker compose up -d`를 먼저 실행한다.
- 5432 포트를 다른 PostgreSQL이 쓰고 있으면 실행되지 않는다.
- `POSTGRES_PASSWORD`는 DB를 처음 만들 때 정해진다. 나중에 `.env`만 바꾸면 접속이 안 된다.

## 규칙
- 코드는 사용자가 직접 입력하고, AI는 설명과 검토를 맡는다. 1단계 코드는 사용자 요청으로 AI가 작성했다.
- 작업할 때마다 `작업내역_체크리스트.md`에 기록한다.
- API 키는 `.env`에만 두고 문서와 코드에 쓰지 않는다.

## 문서

| 파일 | 내용 |
|---|---|
| `작업내역_체크리스트.md` | 진행 상황, 결정, 작업 로그 |
| `docs/진행계획서.md` | 목적, 범위, 단계와 일정, 위험 |
| `docs/00_요구사항_매핑.md` | 공고 요건과 프로젝트 단계의 대응 |
| `docs/구조별_체크리스트.md` | 구조 부분별 구현·보안 점검 |
| `docs/diagrams/` | 시스템 구조도, 진행 흐름도 (원본 JSON, HTML, PNG) |
| `docs/01_기획.md` | 설계: 흐름, 폴더, 데이터, 도구, 구현 순서, 미확인 항목 |
| `docs/1단계_코드설명.md` | 1단계 코드 읽는 법 |
| `docs/1단계_검토기록.md` | 검토와 토론 결과 |
| `docs/05_배포.md` | 배포 방식 |
| `docs/검증안내서.md` | 통과 기준 |
| `docs/트러블슈팅.md` | 겪은 문제와 해결 |
| `docs/AI_3줄.md` | AI와 나의 역할 |
| `docs/포트폴리오_추가용_소개글.md` | 소개글 |
| `CLAUDE.md` | AI 작업 지침 |
