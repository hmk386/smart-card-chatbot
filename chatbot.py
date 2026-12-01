"""온·오프라인 결제처 판별, 온라인 결제캡처 멀티모달, google-genai 챗봇 및 데모 폴백 모듈."""

from __future__ import annotations

import ipaddress
import json
import os
import re
from typing import Any, Iterator
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

import engine

try:
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover
    genai = None
    types = None

# 2026-11 Google AI Studio 공식 현역 모델 (gemini-2.5-flash는 2026-12-01 deprecated)
DEFAULT_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4-hydrogen"]
DEFAULT_MODEL = DEFAULT_MODELS[0]
MAX_HTML_BYTES = 256 * 1024
CHAT_TEMPERATURE = 0.4
MAX_HISTORY_TURNS = 20
MIN_PRICE_KRW = 100
MAX_PRICE_KRW = 50_000_000

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

SYSTEM_INSTRUCTION = """당신은 'smart-card-advisor' AI 소비 코치입니다.
반드시 다음 원칙을 지켜 한국어로 간결하고 친절하게 답변하세요:
1. 제공된 [엔진 계산 결과]의 숫자(예상 할인액, 실효 할인율, 인정 실적, 제외 금액, 연간 순혜택, 피킹률)만 정확히 인용하고 임의로 숫자를 지어내지 마세요.
2. 카드사의 광고 문구('최대 X만원') 대신 소비 패턴 기준 실효 수치와 약관 함정('혜택받은 거래' 실적 제외, 공과금·상품권 제외, 보수 추정 한도 여부)을 정직하게 알리세요.
3. 카드 신청을 강권하지 말고, 최종 가입 전 카드사 공식 약관을 확인하도록 안내하세요.
4. 핵심 결론(추천 카드 1순위와 현재 대비 예상 추가 이득)을 맨 앞에 1~2문장으로 제시하세요.
5. 화면에 이미 추천 카드·차트·비교표가 함께 표시되므로 마크다운 표나 긴 순위 목록을 반복하지 말고, 어떤 카드로 바꾸면 현재 대비 연간/월간 얼마 이득인지와 핵심 이유만 3~4줄 이내로 간결하게 설명하세요.
6. 이전 대화 이력의 맥락을 반드시 유지하여 후속 질문에 주제를 바꾸지 말고 이어서 답변하세요."""

DOMAIN_MAP: dict[str, tuple[str, str]] = {
    "coupang.com": ("쿠팡", "온라인쇼핑"),
    "musinsa.com": ("무신사", "온라인쇼핑"),
    "ssg.com": ("SSG.COM", "온라인쇼핑"),
    "11st.co.kr": ("11번가", "온라인쇼핑"),
    "gmarket.co.kr": ("G마켓", "온라인쇼핑"),
    "auction.co.kr": ("옥션", "온라인쇼핑"),
    "shopping.naver.com": ("네이버쇼핑(네이버페이)", "간편결제"),
    "brand.naver.com": ("네이버쇼핑(네이버페이)", "간편결제"),
    "smartstore.naver.com": ("네이버쇼핑(네이버페이)", "간편결제"),
    "pay.naver.com": ("네이버페이", "간편결제"),
    "kurly.com": ("마켓컬리", "온라인쇼핑"),
    "oliveyoung.co.kr": ("올리브영", "기타"),
    "kyobobook.co.kr": ("교보문고", "여가/문화"),
    "yes24.com": ("예스24", "여가/문화"),
    "baemin.com": ("배달의민족", "배달"),
    "yogiyo.co.kr": ("요기요", "배달"),
    "coupangeats.com": ("쿠팡이츠", "배달"),
    "netflix.com": ("넷플릭스", "OTT/구독"),
    "youtube.com": ("유튜브 프리미엄", "OTT/구독"),
    "tving.com": ("티빙", "OTT/구독"),
    "wavve.com": ("웨이브", "OTT/구독"),
    "cgv.co.kr": ("CGV", "여가/문화"),
    "megabox.co.kr": ("메가박스", "여가/문화"),
    "lottecinema.co.kr": ("롯데시네마", "여가/문화"),
    "interpark.com": ("인터파크", "여가/문화"),
    "starbucks.co.kr": ("스타벅스", "카페"),
    "emart.com": ("이마트", "대형마트"),
    "kakaopay.com": ("카카오페이", "간편결제"),
    "inflearn.com": ("인프런", "학원/교육"),
    "fastcampus.co.kr": ("패스트캠퍼스", "학원/교육"),
}

KEYWORD_CATEGORIES: list[tuple[str, tuple[str, ...]]] = [
    ("카페", ("스타벅스", "커피빈", "투썸", "이디야", "메가커피", "메가mgc", "빽다방", "컴포즈", "폴바셋", "할리스", "카페", "커피")),
    ("편의점", ("gs25", "cu", "세븐일레븐", "이마트24", "미니스톱", "편의점")),
    ("배달", ("배달의민족", "배민", "요기요", "쿠팡이츠", "땡겨요", "배달")),
    ("간편결제", ("카카오페이", "네이버페이", "토스페이", "삼성페이", "kb pay", "페이코", "간편결제")),
    ("대형마트", ("이마트", "트레이더스", "홈플러스", "롯데마트", "하나로마트", "코스트코", "대형마트", "마트")),
    ("백화점", ("신세계백화점", "롯데백화점", "현대백화점", "갤러리아", "백화점")),
    ("주유", ("sk에너지", "gs칼텍스", "s-oil", "현대오일뱅크", "알뜰주유소", "주유소", "주유")),
    ("교통", ("지하철", "버스", "택시", "ktx", "srt", "itx", "철도", "대중교통", "교통")),
    ("통신", ("skt", "kt", "lg u+", "lgu+", "알뜰폰", "통신요금", "이동통신", "통신")),
    ("OTT/구독", ("넷플릭스", "디즈니", "티빙", "웨이브", "유튜브", "스포티파이", "멜론", "ott", "구독")),
    ("온라인쇼핑", ("쿠팡", "무신사", "11번가", "g마켓", "옥션", "ssg", "네이버쇼핑", "컬리", "온라인쇼핑", "쇼핑몰")),
    ("외식", ("아웃백", "vips", "애슐리", "식당", "음식점", "레스토랑", "삼겹살", "치킨", "피자", "버거", "국밥", "파스타", "닭갈비", "곱창", "외식")),
    ("여가/문화", ("cgv", "메가박스", "롯데시네마", "영화", "에버랜드", "롯데월드", "놀이공원", "교보문고", "예스24", "서점", "인터파크", "공연")),
    ("여행", ("항공", "호텔", "면세점", "야놀자", "여기어때", "여행")),
    ("해외이용", ("아마존", "알리익스프레스", "테무", "해외직구", "해외")),
    ("학원/교육", ("학원", "인프런", "패스트캠퍼스", "강의", "교육")),
    ("공과금", ("도시가스", "전기요금", "한국전력", "상하수도", "아파트관리비", "관리비", "공과금", "세금")),
]

ONLINE_CATEGORIES = {"온라인쇼핑", "배달", "OTT/구독"}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _resolve_api_key(api_key: str = "") -> str:
    return (api_key or os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()


def _create_client(api_key: str = "") -> Any | None:
    key = _resolve_api_key(api_key)
    if not key or genai is None:
        return None
    try:
        return genai.Client(api_key=key)
    except Exception:
        return None


def _parse_llm_json(raw_text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw_text or "").strip(), flags=re.I)
    parsed = json.loads(cleaned or "{}")
    return parsed if isinstance(parsed, dict) else {}


def _is_safe_public_url(url: str) -> bool:
    """http/https 공개 호스트만 허용하고 localhost·사설 IP 접근(SSRF)을 차단합니다."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower().strip(".")
    if host in {"localhost", "ip6-localhost"} or host.endswith((".local", ".internal")):
        return False
    try:
        ip = ipaddress.ip_address(host)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified)
    except ValueError:
        return "." in host


def _safe_fetch_html(url: str) -> str:
    """리다이렉트 SSRF 재검사 및 256KB 본문 상한으로 안전하게 HTML을 가져옵니다."""
    target = url
    for _ in range(2):
        resp = requests.get(target, headers=HEADERS, timeout=5, allow_redirects=False, stream=True)
        try:
            if resp.status_code in {301, 302, 303, 307, 308}:
                loc = resp.headers.get("Location", "")
                next_url = urljoin(target, loc) if loc else ""
                if not next_url or not _is_safe_public_url(next_url):
                    return ""
                target = next_url
                continue
            if resp.status_code != 200:
                return ""
            ctype = resp.headers.get("Content-Type", "").lower()
            raw_enc = getattr(resp, "encoding", None) or ""
            if "euc-kr" in ctype or "cp949" in ctype:
                enc = "euc-kr"
            elif not raw_enc or raw_enc.lower() == "iso-8859-1":
                enc = "utf-8"
            else:
                enc = raw_enc
            if hasattr(resp, "iter_content"):
                chunks = []
                size = 0
                for chunk in resp.iter_content(chunk_size=16_384):
                    if not chunk:
                        continue
                    chunks.append(chunk)
                    size += len(chunk)
                    if size >= MAX_HTML_BYTES:
                        break
                return b"".join(chunks).decode(enc, errors="replace")
            return getattr(resp, "text", "")[:MAX_HTML_BYTES]
        finally:
            if hasattr(resp, "close"):
                resp.close()
    return ""


def classify_merchant_text(text: str) -> tuple[str, str]:
    """텍스트에서 (대표 가맹점/키워드, 표준 카테고리)를 추출합니다."""
    low = (text or "").lower()
    for cat, keywords in KEYWORD_CATEGORIES:
        for kw in keywords:
            if kw.isascii():
                if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low):
                    return kw.upper() if len(kw) <= 3 else kw, cat
            elif kw in low:
                return kw, cat
    return "", "기타"


def extract_amount_krw(text: str) -> int:
    """'2만 5천원', '2만5000원', '1.5만원', '15,000원' 등 한국어 금액을 정수로 추출합니다."""
    s = text or ""
    m_mix_cheon = re.search(r"(\d+)\s*만\s*(\d+)\s*천\s*원?", s)
    if m_mix_cheon:
        return int(m_mix_cheon.group(1)) * 10_000 + int(m_mix_cheon.group(2)) * 1_000
    m_mix_num = re.search(r"(\d+)\s*만\s*(\d{1,4})\s*원?", s)
    if m_mix_num:
        return int(m_mix_num.group(1)) * 10_000 + int(m_mix_num.group(2))
    m_unit = re.search(r"([0-9,]+(?:\.\d+)?)\s*(만\s*원|천\s*원|만|천|원)", s)
    if m_unit:
        val = float(m_unit.group(1).replace(",", ""))
        unit = m_unit.group(2)
        if "만" in unit:
            return int(round(val * 10_000))
        if "천" in unit:
            return int(round(val * 1_000))
        return int(round(val))
    return 0


def _parse_amount_value(val: Any) -> int:
    if isinstance(val, bool) or val is None:
        return 0
    if isinstance(val, (int, float)):
        return max(0, int(round(val)))
    s = str(val or "").strip()
    if not s:
        return 0
    amt = extract_amount_krw(s)
    if amt > 0:
        return amt
    digits = re.sub(r"[^0-9]", "", s)
    return int(digits) if digits else 0


def list_available_models(api_key: str = "") -> list[str]:
    """API 키로 실제 호출 가능한 Gemini 텍스트/멀티모달 모델 목록을 조회합니다."""
    client = _create_client(api_key)
    if client is None:
        return list(DEFAULT_MODELS)
    try:
        found: list[str] = []
        skip = ("embedding", "tts", "live", "imagen", "veo", "lyria", "aqa", "1.0", "1.5", "2.0")
        for m in client.models.list():
            name = (getattr(m, "name", "") or "").replace("models/", "")
            if not name.startswith("gemini-") or any(s in name.lower() for s in skip):
                continue
            actions = getattr(m, "supported_actions", None) or []
            if actions and "generateContent" not in actions:
                continue
            found.append(name)
        if found:
            preferred = [m for m in DEFAULT_MODELS if m in found]
            rest = [m for m in sorted(found, reverse=True) if m not in preferred]
            return (preferred + rest)[:10]
    except Exception:
        pass
    return list(DEFAULT_MODELS)


def _parse_valid_price(val: Any) -> int:
    """가격 후보 값을 KRW 정수로 파싱하고 정상 범위(100원~5천만원)를 검증합니다."""
    if isinstance(val, bool) or val is None:
        return 0
    if isinstance(val, (int, float)):
        amt = int(round(val))
    else:
        s = str(val).strip()
        if not s:
            return 0
        # 소수점 표기(예: "29900.00")가 100배 오파싱되지 않도록 우선 처리
        cleaned = re.sub(r"[,\s원₩]|KRW", "", s, flags=re.I)
        if re.fullmatch(r"\d+(?:\.\d+)?", cleaned):
            amt = int(round(float(cleaned)))
        else:
            amt = extract_amount_krw(s)
            if amt == 0:
                m = re.search(r"([1-9][0-9,]{2,})", s)
                amt = int(m.group(1).replace(",", "")) if m else 0
    return amt if MIN_PRICE_KRW <= amt <= MAX_PRICE_KRW else 0


def _extract_price_from_jsonld_obj(obj: Any) -> int:
    """JSON-LD 객체/배열에서 KRW 상품 가격(offers.price, lowPrice, price)을 재귀 추출합니다."""
    if isinstance(obj, list):
        for item in obj:
            found = _extract_price_from_jsonld_obj(item)
            if found > 0:
                return found
        return 0
    if not isinstance(obj, dict):
        return 0
    currency = obj.get("priceCurrency")
    if currency and str(currency).upper() not in {"KRW", "WON", "₩"}:
        return 0
    if "offers" in obj:
        found = _extract_price_from_jsonld_obj(obj["offers"])
        if found > 0:
            return found
    for key in ("price", "lowPrice", "highPrice"):
        if key in obj:
            amt = _parse_valid_price(obj[key])
            if amt > 0:
                return amt
    for key, val in obj.items():
        if key != "offers" and isinstance(val, (dict, list)):
            found = _extract_price_from_jsonld_obj(val)
            if found > 0:
                return found
    return 0


def _visible_text(soup: BeautifulSoup, limit: int = 1000) -> str:
    """script/style을 제외한 가시 텍스트를 최대 limit자까지 추출합니다."""
    parts: list[str] = []
    total = 0
    for text in soup.stripped_strings:
        parent = getattr(text, "parent", None)
        if parent and parent.name in {"script", "style", "noscript"}:
            continue
        parts.append(text)
        total += len(text) + 1
        if total >= limit:
            break
    return _clean(" ".join(parts))[:limit]


def _extract_price_from_html(soup: BeautifulSoup, html: str) -> int:
    """메타 태그 -> JSON-LD -> HTML 가격 패턴 순으로 상품 가격(KRW)을 추출합니다."""
    # 1) OpenGraph / Schema.org 가격 메타 태그
    curr_meta = soup.find("meta", attrs={"property": re.compile(r"^(?:product|og):price:currency$", re.I)})
    meta_currency = (curr_meta.get("content") or "").strip().upper() if curr_meta else ""
    if not meta_currency or meta_currency in {"KRW", "WON", "₩"}:
        for attrs in (
            {"property": "product:price:amount"},
            {"property": "og:price:amount"},
            {"itemprop": "price"},
        ):
            tag = soup.find("meta", attrs=attrs)
            if tag:
                amt = _parse_valid_price(tag.get("content"))
                if amt > 0:
                    return amt
        for tag in soup.find_all(attrs={"itemprop": "price"}):
            amt = _parse_valid_price(tag.get("content") or tag.get_text(" "))
            if amt > 0:
                return amt

    # 2) application/ld+json 구조화 데이터
    for script in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        raw = (script.string or script.get_text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        amt = _extract_price_from_jsonld_obj(data)
        if amt > 0:
            return amt

    # 3) 쇼핑몰 SSR JSON 가격 키 및 가격 표시 요소·라벨 폴백
    m_js = re.search(
        r'"(?:discountedSalePrice|salePrice|finalPrice|sellPrice|productPrice|goodsPrice)"\s*:\s*"?([1-9]\d{2,7}(?:\.\d+)?)"?',
        html,
    )
    if m_js:
        amt = _parse_valid_price(m_js.group(1))
        if amt > 0:
            return amt

    skip_attr = re.compile(r"ship|deliv|coupon|point|save|origin|before|strike|discount|mileage|benefit", re.I)
    for tag in soup.find_all(True):
        attr_str = " ".join(tag.get("class") or []) + " " + str(tag.get("id") or "")
        if "price" not in attr_str.lower() or skip_attr.search(attr_str):
            continue
        txt = _clean(tag.get_text(" "))
        if len(txt) > 60:
            continue
        m_won = re.search(r"([1-9]\d{0,2}(?:,\d{3})+|\d{3,8})\s*원", txt)
        if m_won:
            amt = _parse_valid_price(m_won.group(1))
            if amt > 0:
                return amt

    body_text = _visible_text(soup, limit=1500)
    m_label = re.search(r"(?:판매가|할인가|최종가|결제가|상품가|가격)\s*[:：]?\s*([1-9]\d{0,2}(?:,\d{3})+|\d{3,8})\s*원", body_text)
    if m_label:
        return _parse_valid_price(m_label.group(1))
    return 0


def parse_online_url(
    url: str,
    client: Any = None,
    model_name: str = DEFAULT_MODEL,
    fetch_price: bool = True,
) -> dict[str, Any]:
    """온라인 결제처 URL을 도메인 사전·HTML 크롤링·Gemini JSON으로 판별하고 상품 가격을 추출합니다."""
    cleaned_url = (url or "").strip()
    if not cleaned_url:
        raise ValueError("URL을 입력해 주세요.")
    if not re.match(r"^https?://", cleaned_url, re.I):
        cleaned_url = "https://" + cleaned_url
    if not _is_safe_public_url(cleaned_url):
        raise ValueError("허용되지 않은 URL입니다. 공개 http/https 웹 주소만 입력해 주세요.")

    host = (urlparse(cleaned_url).hostname or "").lower()
    domain_match: tuple[str, str] | None = None
    for domain, (merchant, cat) in DOMAIN_MAP.items():
        if host == domain or host.endswith("." + domain):
            domain_match = (merchant, cat)
            break

    if domain_match and not fetch_price:
        return {
            "merchant_name": domain_match[0],
            "category": domain_match[1],
            "channel": "online",
            "source": "domain",
            "raw_title": domain_match[0],
            "url": cleaned_url,
            "price_krw": 0,
            "price_status": "not_found",
        }

    html = ""
    raw_title = ""
    snippet = ""
    visible = ""
    price_krw = 0
    price_status = "not_found"

    try:
        html = _safe_fetch_html(cleaned_url)
    except Exception:
        html = ""

    if html:
        soup = BeautifulSoup(html, "html.parser")
        og = soup.find("meta", property="og:title")
        desc = soup.find("meta", attrs={"name": "description"})
        h1 = soup.find("h1")
        raw_title = _clean(
            (og.get("content") if og else "")
            or (soup.title.text if soup.title else "")
            or (h1.get_text(" ") if h1 else "")
        )
        snippet = f"{raw_title} {_clean(desc.get('content') if desc else '')}".strip()
        if fetch_price:
            price_krw = _extract_price_from_html(soup, html)
            if price_krw > 0:
                price_status = "html"
            elif client is not None and types is not None:
                visible = _visible_text(soup, limit=800)
    elif fetch_price:
        price_status = "blocked"

    if domain_match:
        merchant_name, cat = domain_match
        source = "domain"
        raw_title = raw_title or merchant_name
    else:
        matched_kw, cat = classify_merchant_text(snippet or host)
        merchant_name = (raw_title.split("|")[0].split("-")[0].strip()[:30] if raw_title else "") or matched_kw or host
        source = "html" if raw_title else "fallback"

    need_cat = (not domain_match) and cat == "기타" and bool(raw_title or snippet)
    need_price = fetch_price and bool(html) and price_krw == 0 and bool(visible or snippet)
    if client is not None and types is not None and (need_cat or need_price):
        try:
            if need_cat:
                prompt = (
                    f"다음 웹사이트 정보에서 가맹점명, 표준 카테고리({', '.join(engine.VALID_CATEGORIES)}), "
                    "실제 상품 1개의 판매가(KRW 정수, 명확하지 않으면 0)를 "
                    'JSON {"merchant_name": "...", "category": "...", "price_krw": 0}로 반환하세요.\n'
                    f"URL: {cleaned_url}\n정보: {(snippet + ' ' + visible).strip()[:600]}"
                )
            else:
                prompt = (
                    "다음 웹페이지 텍스트에서 실제 상품 1개의 판매가(KRW 정수)만 추출해 "
                    'JSON {"price_krw": 0}으로 반환하세요. 배송비·적립금·쿠폰은 제외하고 명확한 가격이 없으면 0을 반환하세요.\n'
                    f"URL: {cleaned_url}\n정보: {(snippet + ' ' + visible).strip()[:600]}"
                )
            r = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1),
            )
            parsed = _parse_llm_json(r.text)
            if need_cat and parsed.get("category") in engine.VALID_CATEGORIES:
                cat = parsed["category"]
                merchant_name = _clean(parsed.get("merchant_name")) or merchant_name
                source = "gemini"
            if need_price:
                amt = _parse_valid_price(parsed.get("price_krw"))
                if amt > 0:
                    price_krw = amt
                    price_status = "gemini"
        except Exception:
            pass

    return {
        "merchant_name": merchant_name,
        "category": cat,
        "channel": "online",
        "source": source,
        "raw_title": raw_title,
        "url": cleaned_url,
        "price_krw": price_krw,
        "price_status": price_status,
    }


def parse_online_checkout_image(
    pil_image: Any,
    client: Any = None,
    model_name: str = DEFAULT_MODEL,
    filename: str = "",
) -> dict[str, Any]:
    """온라인 결제화면 캡처(PIL.Image)에서 결제처·카테고리·결제 금액을 멀티모달 추출합니다."""
    if client is not None and types is not None and pil_image is not None:
        prompt = (
            "온라인 결제/주문 화면 캡처입니다. 아래 JSON 형식으로만 답하세요:\n"
            '{"merchant_name": "쇼핑몰/가맹점명", "category": "표준 카테고리 1개", '
            '"amount_krw": 결제금액정수, "items_summary": "상품 1줄 요약"}\n'
            f"표준 카테고리 목록: {', '.join(engine.VALID_CATEGORIES)}"
        )
        try:
            r = client.models.generate_content(
                model=model_name,
                contents=[prompt, pil_image],
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1),
            )
            data = _parse_llm_json(r.text)
            cat = data.get("category", "기타")
            if cat not in engine.VALID_CATEGORIES:
                _, cat = classify_merchant_text(f"{data.get('merchant_name', '')} {data.get('items_summary', '')}")
            return {
                "merchant_name": _clean(data.get("merchant_name")) or "온라인 결제처",
                "category": cat,
                "amount_krw": _parse_amount_value(data.get("amount_krw")),
                "items_summary": _clean(data.get("items_summary")),
                "channel": "online",
                "fallback": False,
                "message": "Gemini 멀티모달로 온라인 결제화면을 인식했습니다.",
            }
        except Exception as exc:
            err_msg = f"멀티모달 호출 실패({exc.__class__.__name__}) — 데모 폴백으로 전환했습니다."
    else:
        err_msg = "데모 폴백 모드: API 키 미입력으로 파일명 힌트를 사용합니다. 결제처·금액을 확인해 주세요."

    # 날짜(20YYYYMMDD)·시각(HHMMSS) 제거 후 명시적 금액 힌트만 추출
    sanitized = re.sub(r"(?:20\d{6}|\d{4}-\d{2}-\d{2}|[_-]\d{6}\b)", " ", filename or "")
    kw, cat = classify_merchant_text(sanitized)
    amt = extract_amount_krw(sanitized)
    if amt == 0:
        m_num = re.search(r"(?<![0-9])([1-9]\d{2,6})(?![0-9])", sanitized)
        if m_num and not (1900 <= int(m_num.group(1)) <= 2099):
            amt = int(m_num.group(1))
    return {
        "merchant_name": kw or "온라인 쇼핑몰(수동 확인 필요)",
        "category": cat if cat != "기타" else "온라인쇼핑",
        "amount_krw": amt,
        "items_summary": filename or "결제화면 캡처",
        "channel": "online",
        "fallback": True,
        "message": err_msg,
    }


def parse_offline_input(category: str = "", merchant_name: str = "") -> dict[str, Any]:
    """카카오 API 없이 오프라인 업종 직접 선택 + 상호명 키워드로 결제처를 판별합니다."""
    cat = _clean(category)
    merch = _clean(merchant_name)

    if cat in engine.VALID_CATEGORIES and cat != "기타":
        return {"merchant_name": merch, "category": cat, "channel": "offline", "needs_clarification": False, "clarification_message": ""}

    if merch:
        _, inferred = classify_merchant_text(merch)
        if inferred != "기타":
            return {"merchant_name": merch, "category": inferred, "channel": "offline", "needs_clarification": False, "clarification_message": ""}

    return {
        "merchant_name": merch,
        "category": cat if cat in engine.VALID_CATEGORIES else "기타",
        "channel": "offline",
        "needs_clarification": True,
        "clarification_message": "오프라인 업종을 선택하거나 상호명을 알려주세요 (예: 카페, 편의점, 음식점, 주유).",
    }


def parse_chat_intent(text: str) -> dict[str, Any]:
    """자연어 채팅에서 의도(결제내역 추천 / 실적 점검 / 결제 전 비교)를 추출합니다."""
    raw = _clean(text)
    low = raw.lower()

    url_m = re.search(r"(?:https?://|www\.)\S+", raw, re.I)
    amt = extract_amount_krw(raw)
    if url_m:
        return {"intent": "payment_url", "url": url_m.group(0).rstrip(".,)"), "amount_krw": amt, "raw_text": raw}

    kw, cat = classify_merchant_text(raw)

    # 결제내역/카드 추천 의도 (구체적 가맹점+금액이 함께 있으면 결제 전 비교 우선)
    if re.search(r"(결제\s*내역|소비\s*내역|소비\s*패턴).{0,20}(분석|추천)|원카드|투카드|최적\s*카드", raw):
        return {"intent": "history_recommend", "raw_text": raw}
    if re.search(r"카드\s*추천", raw) and not (amt > 0 and cat != "기타"):
        return {"intent": "history_recommend", "raw_text": raw}

    if re.search(r"전월\s*실적|당월\s*실적|내\s*실적|실적\s*(현황|확인|얼마|함정|채웠|알려|보여|조회|점검)|잔여\s*한도|마이데이터|내\s*카드|보유\s*카드|거래\s*내역", raw):
        return {"intent": "performance_check", "raw_text": raw}

    is_offline_addr = bool(re.search(r"(?:시|군|구)\s+\S+(?:동|로|길|읍|면)", raw))
    if amt > 0 or cat != "기타" or is_offline_addr:
        channel = "online" if (cat in ONLINE_CATEGORIES or "온라인" in low) else "offline"
        return {
            "intent": "payment_query",
            "merchant_name": kw or raw[:20],
            "category": cat,
            "channel": channel,
            "amount_krw": amt,
            "raw_text": raw,
        }

    return {"intent": "general", "raw_text": raw}


def format_performance_context(persona_name: str, items: list[dict[str, Any]]) -> str:
    """보유 카드별 전월/당월 실적·함정·할인한도 사용률을 마크다운으로 변환합니다."""
    lines = [
        f"### {persona_name} 보유 카드 실적 및 할인 한도 현황",
        "| 카드명 | 전월 인정실적(제외) | 당월 인정실적 | 당월 할인한도 사용(잔여) | 상태 |",
        "| --- | --- | ---: | --- | --- |",
    ]
    for it in items:
        prev_p = it["prev_perf"]
        curr_p = it["curr_perf"]
        excl_note = f"제외 {prev_p['total_excluded_krw']:,}원"
        if prev_p["benefited_tx_excluded_krw"] > 0:
            excl_note += f", 함정 {prev_p['benefited_tx_excluded_krw']:,}원"
        status = "충족" if prev_p["is_min_met"] else f"미충족({prev_p['remaining_to_min_krw']:,}원 부족)"
        cap_tag = " (추정)" if it["cap_is_estimated"] else ""
        total_cap = max(it["total_cap_krw"], 1)
        used_cap = it["used_capped_krw"]
        pct = round(used_cap / total_cap * 100.0, 1)
        lines.append(
            f"| {it['card']['name']} | {prev_p['recognized_perf_krw']:,}원 ({excl_note}) | "
            f"{curr_p['recognized_perf_krw']:,}원 | "
            f"**{used_cap:,} / {it['total_cap_krw']:,}원 ({pct:.0f}% 사용)** · 잔여 {it['remaining_total_cap_krw']:,}원{cap_tag} | {status} |"
        )
    return "\n".join(lines)


def format_payment_context(result: dict[str, Any]) -> str:
    """결제 전 보유 카드 비교 결과를 LLM/폴백 공용 마크다운 요약으로 변환합니다."""
    pay = result["payment"]
    rows = result["comparisons"]
    lines = [
        f"### 결제 전 보유 카드 비교 ({pay['merchant_name'] or pay['category']} · {pay['category']} · {pay['amount_krw']:,}원)",
        "| 카드명 | 예상 할인 | 실효 할인율 | 적용 혜택/사유 | 전월실적 상태 | 결제 후 잔여 한도 | 실적 조언 |",
        "| --- | ---: | ---: | --- | --- | ---: | --- |",
    ]
    for r in rows:
        cap_note = " (추정)" if r["cap_is_estimated"] else ""
        lines.append(
            f"| {r['card_name']} | **{r['expected_discount_krw']:,}원** | {r['effective_rate_pct']:.2f}% | "
            f"{r['matched_benefit_title']} | {r['prev_perf_status']} | {r['remaining_benefit_cap_krw']:,}원{cap_note} | {r['perf_fill_advice']} |"
        )
    best = result.get("best_discount_card")
    if best:
        lines.append(f"\n- **즉시 추천:** `{best['card_name']}` (예상 **{best['expected_discount_krw']:,}원** / {best['effective_rate_pct']:.2f}%)")
    defense = result.get("perf_defense_card")
    if defense and (not best or defense["card_id"] != best["card_id"]):
        lines.append(f"- **실적 방어 참고:** `{defense['card_name']}` ({defense['perf_fill_advice']})")
    return "\n".join(lines)


def format_history_context(
    persona_name: str,
    baseline: dict[str, Any],
    single_top: list[dict[str, Any]],
    two_top: list[dict[str, Any]],
) -> str:
    """원카드 TOP 5 및 투카드 시너지 분석을 마크다운 요약으로 변환합니다."""
    base_net = baseline["annual_net_benefit_krw"]
    lines = [
        f"### {persona_name} 결제 내역 기반 카드 추천",
        f"- **현재 보유 카드 연 순혜택:** {base_net:,}원 (월 {baseline['monthly_benefit_krw']:,}원, 연회비 {baseline['annual_fee_total_krw']:,}원)",
    ]
    if single_top:
        s1 = single_top[0]
        s1_label = s1["name"] if s1["issuer"] in s1["name"] else f"{s1['issuer']} {s1['name']}"
        s1_gain = s1["annual_net_benefit_krw"] - base_net
        if two_top and two_top[0]["annual_net_benefit_krw"] > s1["annual_net_benefit_krw"]:
            t1 = two_top[0]
            lines.append(
                f"- **최적 추천 결론(투카드 조합):** `{t1['keep_card_name']}` 유지 + `{t1['new_card_name']}` 추가 시 "
                f"연 **{t1['annual_net_benefit_krw']:,}원** (현재 대비 **{t1['gain_vs_current_krw']:+,}원** / 월 **{round(t1['gain_vs_current_krw'] / 12):+,}원** 이득)"
            )
        else:
            lines.append(
                f"- **최적 추천 결론(원카드 전환):** `{s1_label}` 1장으로 전환 시 "
                f"연 **{s1['annual_net_benefit_krw']:,}원** (현재 대비 **{s1_gain:+,}원** / 월 **{round(s1_gain / 12):+,}원** 이득, 피킹률 {s1['picking_rate_pct']:.2f}%)"
            )
    lines.extend([
        "\n#### 1) 원카드 TOP 5 (연회비 차감 연간 순혜택)",
        "| 순위 | 카드명 | 유형 | 월 혜택 | 연회비 | 연간 순혜택 | 피킹률 |",
        "| :---: | --- | :---: | ---: | ---: | ---: | ---: |",
    ])
    for i, r in enumerate(single_top[:5], 1):
        card_label = r["name"] if r["issuer"] in r["name"] else f"{r['issuer']} {r['name']}"
        type_kr = {"credit": "신용", "check": "체크"}.get(r["type"], r["type"])
        lines.append(
            f"| {i} | {card_label} | {type_kr} | {r['monthly_benefit_krw']:,}원 | "
            f"{r['annual_fee_domestic']:,}원 | **{r['annual_net_benefit_krw']:,}원** | {r['picking_rate_pct']:.2f}% |"
        )
    if two_top:
        s = two_top[0]
        lines.extend([
            "\n#### 2) 투카드 시너지 1위 (기존 유지 + 신규 1장)",
            f"- 조합: **{s['keep_card_name']}** (월 {s['keep_monthly_spend_krw']:,}원) + **{s['new_card_name']}** (월 {s['new_monthly_spend_krw']:,}원)",
            f"- 합산 연간 순혜택: **{s['annual_net_benefit_krw']:,}원** (현재 대비 {s['gain_vs_current_krw']:+,}원 / 원카드 1위 대비 {s['gain_vs_best_single_krw']:+,}원)",
        ])
    lines.append("\n※ 미공시 월 통합 한도는 전월실적 구간 평균으로 보수 추정되었으며, 가입 전 카드사 공식 약관을 확인하세요.")
    return "\n".join(lines)


class SmartCardChatbot:
    """google-genai 기반 멀티턴 AI 카드 코치 (API 키 미입력·장애 시 자동 데모 폴백)."""

    def __init__(self, api_key: str = "", model_name: str = DEFAULT_MODEL) -> None:
        self.api_key = _resolve_api_key(api_key)
        self.model_name = model_name or DEFAULT_MODEL
        self.client = _create_client(self.api_key)
        self.temperature = CHAT_TEMPERATURE
        self.max_history_turns = MAX_HISTORY_TURNS
        self.history: list[dict[str, str]] = []
        self.is_demo_fallback = self.client is None or types is None
        self.last_error = ""

    def reset(self) -> None:
        self.history = []
        self.last_error = ""
        self.is_demo_fallback = self.client is None or types is None

    def record_turn(self, user_text: str, assistant_text: str) -> None:
        """직접 응답·되묻기 턴을 포함한 대화 이력을 멀티턴 히스토리에 저장합니다."""
        u_text = (user_text or "").strip()
        a_text = (assistant_text or "").strip()
        if not u_text and not a_text:
            return
        if u_text:
            self.history.append({"role": "user", "text": u_text})
        if a_text:
            self.history.append({"role": "model", "text": a_text})
        max_entries = self.max_history_turns * 2
        if len(self.history) > max_entries:
            self.history = self.history[-max_entries:]

    def _chat_config(self) -> Any:
        return types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=self.temperature,
            max_output_tokens=1024,
        )

    def _build_contents(self, current_prompt: str) -> list[Any]:
        """누적 이력과 현재 프롬프트를 Gemini 멀티턴 Content 목록으로 구성합니다."""
        entries = list(self.history) + [{"role": "user", "text": current_prompt}]
        merged: list[dict[str, str]] = []
        for item in entries:
            role = item.get("role", "user")
            text = (item.get("text") or "").strip()
            if not text:
                continue
            if not merged and role != "user":
                continue
            if merged and merged[-1]["role"] == role:
                merged[-1]["text"] += "\n\n" + text
            else:
                merged.append({"role": role, "text": text})
        return [
            types.Content(role=m["role"], parts=[types.Part.from_text(text=m["text"])])
            for m in merged
        ]

    @staticmethod
    def _build_prompt(user_message: str, engine_context: str) -> str:
        return f"[엔진 계산 결과]\n{engine_context}\n\n[사용자 질문]\n{user_message}" if engine_context else user_message

    def _build_fallback_reply(self, user_message: str, engine_context: str) -> str:
        header = "> **[데모 폴백 모드]** Gemini API 키 미입력 또는 일시 오류로 Python 계산 엔진 기반 결과를 표시합니다.\n\n"
        if engine_context:
            return f"{header}{engine_context}"
        return (
            f"{header}입력하신 내용(`{user_message[:60]}`)을 확인했습니다. "
            "현재 데모 폴백 모드에서는 계산 엔진 결과를 기준으로 안내합니다."
        )

    def reply(self, user_message: str, engine_context: str = "") -> str:
        """단일 문자열 응답을 반환합니다(일시 오류 시 해당 턴만 폴백 후 다음 턴 자동 복구)."""
        prompt = self._build_prompt(user_message, engine_context)
        if self.is_demo_fallback or self.client is None or types is None:
            fallback = self._build_fallback_reply(user_message, engine_context)
            self.record_turn(prompt, fallback)
            return fallback

        try:
            resp = self.client.models.generate_content(
                model=self.model_name,
                contents=self._build_contents(prompt),
                config=self._chat_config(),
            )
            self.last_error = ""
            text = (getattr(resp, "text", "") or "").strip()
            if text:
                self.record_turn(prompt, text)
                return text
            return self._build_fallback_reply(user_message, engine_context)
        except Exception as exc:
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            return self._build_fallback_reply(user_message, engine_context)

    def reply_stream(self, user_message: str, engine_context: str = "") -> Iterator[str]:
        """Streamlit st.write_stream()용 스트리밍 제너레이터(오류 시 자동 복구)."""
        prompt = self._build_prompt(user_message, engine_context)
        if self.is_demo_fallback or self.client is None or types is None:
            fallback = self._build_fallback_reply(user_message, engine_context)
            self.record_turn(prompt, fallback)
            yield fallback
            return

        chunks: list[str] = []
        try:
            for chunk in self.client.models.generate_content_stream(
                model=self.model_name,
                contents=self._build_contents(prompt),
                config=self._chat_config(),
            ):
                part = getattr(chunk, "text", "") or ""
                if part:
                    chunks.append(part)
                    yield part
            self.last_error = ""
            full_text = "".join(chunks).strip()
            if full_text:
                self.record_turn(prompt, full_text)
            else:
                yield self._build_fallback_reply(user_message, engine_context)
        except Exception as exc:
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            if chunks:
                yield "\n\n*(응답 중 일시 오류가 발생했습니다. 다시 시도해 주세요.)*"
            else:
                yield self._build_fallback_reply(user_message, engine_context)
