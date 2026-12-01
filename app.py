import os
import re
import json
import calendar
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import List, Optional

import requests
import urllib3
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

load_dotenv()

# 사내망 SSL 경고 숨김 (VERIFY_SSL=false 인 경우)
VERIFY_SSL = os.getenv("VERIFY_SSL", "false").lower() == "true"
if not VERIFY_SSL:
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

# 선택적 Gemini SDK 로드
genai_client = None
if GEMINI_API_KEY and GEMINI_API_KEY != "your_gemini_api_key_here":
    try:
        from google import genai
        genai_client = genai.Client(api_key=GEMINI_API_KEY)
    except Exception as e:
        print(f"[WARN] Gemini 클라이언트 초기화 실패 (Fallback 모드로 동작): {e}")

app = FastAPI(title="POSMO AI 뉴스 큐레이션 & 신문 생성기")
templates = Jinja2Templates(directory="templates")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

# 한국어 감성 분석용 기본 키워드 (API 미사용 시 Fallback)
POSITIVE_WORDS = [
    "성장", "확대", "수주", "계약", "투자", "혁신", "친환경", "호조", "기대",
    "상승", "개발", "성공", "선도", "지원", "육성", "협약", "도약", "강화",
    "탄소중립", "활성화", "최대", "신기록", "개선", "협력", "유치", "증가"
]
NEGATIVE_WORDS = [
    "적자", "축소", "중단", "논란", "반대", "갈등", "지연", "위기", "하락",
    "부진", "우려", "소송", "철회", "파산", "사고", "결함", "비판", "악화",
    "감소", "손실", "부담", "규제", "취소", "반발", "침체", "타격", "불투명"
]


class CollectRequest(BaseModel):
    month: str  # YYYY-MM
    keyword: str
    max_articles: int = 12


class ArticleItem(BaseModel):
    id: str
    title: str
    source: str
    published_at: str
    link: str
    summary: str
    body_snippet: str
    sentiment_score: int  # 0 (매우 부정) ~ 100 (매우 긍정)
    sentiment_label: str  # 긍정 / 중립 / 부정
    sentiment_reason: str


class NewspaperRequest(BaseModel):
    month: str
    keyword: str
    articles: List[ArticleItem]


def get_month_date_range(month_str: str):
    """YYYY-MM 문자열을 (시작일, 종료일) YYYY-MM-DD 튜플로 변환"""
    try:
        year, month = map(int, month_str.split("-"))
        last_day = calendar.monthrange(year, month)[1]
        start_date = f"{year:04d}-{month:02d}-01"
        end_date = f"{year:04d}-{month:02d}-{last_day:02d}"
        return start_date, end_date
    except Exception:
        raise HTTPException(status_code=400, detail="월 형식이 올바르지 않습니다. (예: 2026-11)")


def clean_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def format_pub_date(pub_date_str: str) -> str:
    try:
        dt = datetime.strptime(pub_date_str, "%a, %d %b %Y %H:%M:%S %Z")
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return pub_date_str[:16] if pub_date_str else "-"


def fetch_google_news_rss(keyword: str, month_str: str, max_articles: int = 12):
    """구글 뉴스 RSS를 통해 특정 월의 기사 수집 (사내망/Render 모두 경량 동작)"""
    start_date, end_date = get_month_date_range(month_str)
    query = f"{keyword} after:{start_date} before:{end_date}"
    encoded_q = urllib.parse.quote(query)
    rss_url = f"https://news.google.com/rss/search?q={encoded_q}&hl=ko&gl=KR&ceid=KR:ko"

    try:
        resp = requests.get(rss_url, headers=HEADERS, timeout=15, verify=VERIFY_SSL)
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        raise HTTPException(
            status_code=502,
            detail=f"구글 뉴스 수집 중 네트워크 오류가 발생했습니다. 사내망 프록시 또는 인터넷 연결을 확인하세요: {str(e)}",
        )

    root = ET.fromstring(resp.content)
    items = root.findall(".//item")

    articles = []
    for idx, item in enumerate(items[:max_articles]):
        raw_title = item.findtext("title", default="제목 없음")
        link = item.findtext("link", default="")
        pub_date = format_pub_date(item.findtext("pubDate", default=""))
        description = clean_html(item.findtext("description", default=""))
        source_el = item.find("source")
        source = source_el.text.strip() if source_el is not None and source_el.text else "언론사"

        # 구글 뉴스 제목 끝의 " - 언론사명" 정리
        title = raw_title
        if " - " in raw_title:
            parts = raw_title.rsplit(" - ", 1)
            title = parts[0].strip()
            if source == "언론사":
                source = parts[1].strip()

        snippet = description if description and description != title else f"{title} 관련 {source} 보도 기사입니다."

        articles.append({
            "id": f"art-{idx + 1}",
            "title": title,
            "source": source,
            "published_at": pub_date,
            "link": link,
            "body_snippet": snippet,
        })

    return articles


def heuristic_analyze(articles: list, keyword: str) -> List[dict]:
    """Gemini API 키가 없거나 호출 실패 시 동작하는 로컬 휴리스틱 분석"""
    results = []
    for art in articles:
        text = f"{art['title']} {art['body_snippet']}"
        pos_cnt = sum(1 for w in POSITIVE_WORDS if w in text)
        neg_cnt = sum(1 for w in NEGATIVE_WORDS if w in text)

        score = 55 + (pos_cnt * 12) - (neg_cnt * 15)
        score = max(10, min(95, score))

        if score >= 62:
            label = "긍정"
            reason = f"{keyword} 관련 성장·확대·긍정적 동향이 감지됨"
        elif score <= 42:
            label = "부정"
            reason = f"{keyword} 관련 우려·갈등·리스크 키워드가 포함됨"
        else:
            label = "중립"
            reason = f"{keyword} 관련 일반 동향 및 사실 전달 중심 보도"

        summary = (
            f"[{art['source']}] {art['title']}. "
            f"{art['body_snippet'][:140]}"
            + ("..." if len(art["body_snippet"]) > 140 else "")
        )

        results.append({
            **art,
            "summary": summary,
            "sentiment_score": score,
            "sentiment_label": label,
            "sentiment_reason": reason,
        })
    return results


def ai_analyze_articles(articles: list, keyword: str) -> List[dict]:
    """Gemini API를 활용한 일괄 요약 및 감성(긍/부정) 분석"""
    if not articles:
        return []
    if genai_client is None:
        return heuristic_analyze(articles, keyword)

    compact_input = [
        {
            "id": a["id"],
            "title": a["title"],
            "source": a["source"],
            "snippet": a["body_snippet"][:300],
        }
        for a in articles
    ]

    prompt = f"""
당신은 포스모(POSMO) 마케팅 부서의 수석 애널리스트입니다.
아래 '{keyword}' 관련 뉴스 기사 목록을 분석하여 반드시 JSON 배열 형식으로만 응답하세요. (마크다운 코드블록 없이 순수 JSON만 출력)

각 항목은 아래 키를 포함해야 합니다:
- "id": 입력된 기사 id 그대로
- "summary": 임원 보고용 2~3문장 핵심 요약 (한국어, 명확하고 간결하게)
- "sentiment_score": 0~100 사이의 정수 (0에 가까울수록 '{keyword}' 산업/사업에 매우 부정적, 50은 중립, 100에 가까울수록 매우 긍정적)
- "sentiment_label": "긍정" (60 이상), "중립" (41~59), "부정" (40 이하) 중 하나
- "sentiment_reason": 감성 판단 근거 1줄 (25자 이내)

기사 목록:
{json.dumps(compact_input, ensure_ascii=False)}
"""
    try:
        response = genai_client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
        )
        raw_text = (response.text or "").strip()
        raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
        raw_text = re.sub(r"\s*```$", "", raw_text)
        parsed = json.loads(raw_text)
        parsed_map = {item["id"]: item for item in parsed if isinstance(item, dict) and "id" in item}

        enriched = []
        for art in articles:
            ai_info = parsed_map.get(art["id"])
            if ai_info:
                score = int(max(0, min(100, ai_info.get("sentiment_score", 50))))
                label = ai_info.get("sentiment_label") or (
                    "긍정" if score >= 60 else ("부정" if score <= 40 else "중립")
                )
                enriched.append({
                    **art,
                    "summary": ai_info.get("summary", art["title"]),
                    "sentiment_score": score,
                    "sentiment_label": label,
                    "sentiment_reason": ai_info.get("sentiment_reason", "AI 분석 완료"),
                })
            else:
                enriched.extend(heuristic_analyze([art], keyword))
        return enriched
    except Exception as e:
        print(f"[WARN] Gemini 분석 오류 (Fallback 모드로 전환): {e}")
        return heuristic_analyze(articles, keyword)


def generate_executive_briefing(keyword: str, month: str, articles: List[ArticleItem]) -> dict:
    """상무님 보고용 AI 신문 종합 브리핑 생성"""
    avg_score = round(sum(a.sentiment_score for a in articles) / len(articles)) if articles else 50
    pos_cnt = sum(1 for a in articles if a.sentiment_label == "긍정")
    neu_cnt = sum(1 for a in articles if a.sentiment_label == "중립")
    neg_cnt = sum(1 for a in articles if a.sentiment_label == "부정")

    default_briefing = {
        "headline": f"{month} {keyword} 핵심 동향 및 전략 인사이트",
        "subheadline": f"총 {len(articles)}건 엄선 보도 분석 · 긍정 지수 {avg_score}점 (긍정 {pos_cnt} / 중립 {neu_cnt} / 부정 {neg_cnt})",
        "key_takeaways": [
            f"{month} 기간 '{keyword}' 분야 주요 언론 보도를 선별한 결과, 전반적인 시장 기조는 평균 감성 지수 {avg_score}점으로 집계되었습니다.",
            f"선별된 {len(articles)}건 중 긍정 기사는 {pos_cnt}건, 중립 {neu_cnt}건으로 사업 기회 및 대외 커뮤니케이션 활용도가 높은 이슈 위주로 구성했습니다.",
            "주요 정책 변화, 수주·투자 동향 및 기술 혁신 사례를 중심으로 마케팅 및 영업 전략 연계 포인트를 하단 지면에 정리했습니다.",
        ],
    }

    if genai_client is None or not articles:
        return default_briefing

    digest = [
        {"title": a.title, "summary": a.summary, "score": a.sentiment_score}
        for a in articles[:12]
    ]
    prompt = f"""
당신은 포스모(POSMO) 마케팅 부서에서 상무님께 보고할 월간 AI 브리핑 신문의 편집장입니다.
아래 {month} '{keyword}' 선별 기사들을 바탕으로 임원 보고용 종합 브리핑을 순수 JSON 객체로만 작성하세요.

필수 키:
- "headline": 신문 1면 메인 헤드라인 (임팩트 있는 30자 이내 한국어)
- "subheadline": 부제목 (50자 이내)
- "key_takeaways": 상무님이 30초 만에 파악할 수 있는 핵심 인사이트 3개 문자열 배열 (각 70자 이내)

선별 기사:
{json.dumps(digest, ensure_ascii=False)}
"""
    try:
        response = genai_client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
        )
        raw_text = (response.text or "").strip()
        raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
        raw_text = re.sub(r"\s*```$", "", raw_text)
        data = json.loads(raw_text)
        if isinstance(data, dict) and "headline" in data and isinstance(data.get("key_takeaways"), list):
            return {
                "headline": data["headline"],
                "subheadline": data.get("subheadline", default_briefing["subheadline"]),
                "key_takeaways": data["key_takeaways"][:3],
            }
    except Exception as e:
        print(f"[WARN] 브리핑 생성 Fallback: {e}")

    return default_briefing


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "ai_enabled": genai_client is not None,
            "gemini_model": GEMINI_MODEL,
        },
    )


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "ai_enabled": genai_client is not None,
        "verify_ssl": VERIFY_SSL,
    }


@app.post("/api/collect")
async def collect_articles(req: CollectRequest):
    keyword = req.keyword.strip()
    if not keyword:
        raise HTTPException(status_code=400, detail="검색 키워드를 입력해 주세요.")

    raw_articles = fetch_google_news_rss(keyword, req.month, min(max(req.max_articles, 3), 25))
    analyzed = ai_analyze_articles(raw_articles, keyword)
    return JSONResponse(
        {
            "month": req.month,
            "keyword": keyword,
            "count": len(analyzed),
            "ai_mode": "gemini" if genai_client is not None else "heuristic",
            "articles": analyzed,
        }
    )


@app.post("/api/newspaper")
async def create_newspaper(req: NewspaperRequest):
    if not req.articles:
        raise HTTPException(status_code=400, detail="신문에 포함할 기사를 1건 이상 선택해 주세요.")

    briefing = generate_executive_briefing(req.keyword, req.month, req.articles)
    return JSONResponse(
        {
            "month": req.month,
            "keyword": req.keyword,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "briefing": briefing,
            "articles": [a.model_dump() for a in req.articles],
        }
    )
