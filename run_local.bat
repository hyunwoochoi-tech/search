@echo off
chcp 65001 > nul
echo ======================================================
echo  POSMO AI 뉴스 큐레이션 & 신문 생성기 (로컬 실행)
echo ======================================================

if not exist venv (
    echo [1/3] 가상환경(venv) 생성 중...
    python -m venv venv
)

echo [2/3] 필수 패키지 확인 및 설치 중...
call venv\Scripts\activate.bat
pip install --trusted-host pypi.org --trusted-host files.pythonhosted.org -r requirements.txt

echo [3/3] 서버 시작 중... 브라우저에서 http://127.0.0.1:8000 으로 접속하세요.
start http://127.0.0.1:8000
uvicorn app:app --host 127.0.0.1 --port 8000 --reload
pause
