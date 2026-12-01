# POSMO AI 뉴스 큐레이션 & 신문 생성기

포스모(POSMO) 마케팅 부서의 월간 키워드 기사 수집, AI 감성(긍/부정) 필터링, 그리고 상무님 보고용 **AI 스타일 HTML 신문 생성**을 자동화하는 경량 웹 애플리케이션입니다.

## 주요 특징
- **사내망 노트북 + Render 동시 호환**: 무거운 브라우저 드라이버(Selenium 등) 대신 **Google News RSS** 방식을 사용해 포스코 사내망 노트북과 Render 무료 티어 모두에서 가볍고 빠르게 동작합니다.
- **사내망 SSL 오류 자동 대응**: `.env`의 `VERIFY_SSL=false` 옵션으로 사내 방화벽/보안 인증서 환경에서도 안정적으로 수집합니다.
- **Gemini AI 요약 & 감성 분석 (+ Fallback 모드)**: `GEMINI_API_KEY`를 설정하면 Gemini가 2~3줄 요약과 긍/부정 점수(0~100%)를 분석하며, API 키가 없어도 자체 키워드 분석 모드로 즉시 테스트할 수 있습니다.
- **상무님 보고용 AI 신문(HTML) 생성**: 선택한 기사만 모아 1~2면 분량의 컴팩트한 신문으로 편집하며, **단일 HTML 파일 다운로드** 및 **PDF 인쇄**를 지원합니다.

---

## 1. 포스코 사내 노트북(Windows)에서 바로 실행하기
1. 압축을 푼 폴더에서 `.env.example`을 복사해 `.env`로 이름을 바꾼 뒤, `GEMINI_API_KEY`를 입력합니다. (없으면 생략 가능)
2. `run_local.bat` 파일을 더블클릭합니다.
3. 자동으로 패키지가 설치되고 브라우저에서 `http://127.0.0.1:8000`이 열립니다.

---

## 2. GitHub 업로드 & Render 배포하기
1. GitHub에 새 저장소(Repository)를 생성하고 압축을 푼 파일들을 모두 업로드합니다. (`.env` 파일은 업로드하지 마세요!)
2. [Render](https://render.com) 대시보드 → **New +** → **Web Service** → 해당 GitHub 저장소 연결
3. 아래 설정 확인:
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn app:app --host 0.0.0.0 --port $PORT`
4. **Environment Variables** 탭에서 환경변수 추가:
   - `GEMINI_API_KEY`: Google AI Studio에서 발급한 API 키
   - `GEMINI_MODEL`: `gemini-2.5-flash`
   - `VERIFY_SSL`: `true`
5. **Create Web Service** 클릭 후 `Live` 상태가 되면 배포된 URL로 접속해 사용합니다.
