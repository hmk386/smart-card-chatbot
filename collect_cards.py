"""korean-card-catalog/references/issuers.md 그대로 실행하는 카드 크롤러.

issuers.md에서 통합 1차 소스(여신금융협회)와 카드사별 공식 카탈로그 URL,
fetch 실패 시 모바일/UTF-8 우회 URL을 직접 읽어 순회하고
data/cards/cards_raw.csv, data/cards/benefits_raw.csv를 생성합니다.
"""

from __future__ import annotations

import csv
import re
import sys
import time
from datetime import date
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data" / "cards"
ISSUERS_MD = BASE_DIR.parent / "opensource_project" / "korean-card-catalog" / "references" / "issuers.md"
TODAY = date.today().isoformat()
MAX_PER_ISSUER = 15

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
    )
}

CATEGORIES = [
    ("주유", ["주유", "GS칼텍스", "SK에너지", "S-OIL", "현대오일뱅크", "충전", "리터당"]),
    ("교통", ["교통", "버스", "지하철", "철도", "택시", "KTX", "SRT"]),
    ("통신", ["통신", "SKT", "KT", "LGU+", "LG U+", "알뜰폰"]),
    ("카페", ["카페", "커피", "스타벅스", "커피빈", "투썸", "이디야", "메가커피", "빽다방"]),
    ("편의점", ["편의점", "GS25", "CU", "세븐일레븐", "이마트24"]),
    ("배달", ["배달", "배달의민족", "요기요", "쿠팡이츠"]),
    ("간편결제", ["간편결제", "KB Pay", "카카오페이", "네이버페이", "토스페이", "삼성페이"]),
    ("대형마트", ["대형마트", "할인마트", "이마트", "홈플러스", "롯데마트", "코스트코", "장보기"]),
    ("백화점", ["백화점", "신세계", "롯데백화점", "현대백화점", "갤러리아"]),
    ("온라인쇼핑", ["온라인", "쇼핑", "쿠팡", "11번가", "G마켓", "무신사", "앱스토어", "구글플레이"]),
    ("OTT/구독", ["OTT", "구독", "스트리밍", "넷플릭스", "디즈니", "티빙", "유튜브"]),
    ("외식", ["외식", "음식점", "레스토랑", "패스트푸드", "식당", "베이커리"]),
    ("여가/문화", ["영화", "CGV", "메가박스", "롯데시네마", "놀이공원", "에버랜드", "롯데월드", "인터파크", "문화"]),
    ("여행", ["여행", "항공", "호텔", "면세점", "라운지"]),
    ("해외이용", ["해외", "외화", "직구"]),
    ("학원/교육", ["학원", "교육", "서점", "학습지"]),
    ("공과금", ["공과금", "도시가스", "전기요금", "아파트관리비", "생활요금", "4대보험"]),
    ("전체", ["전 가맹점", "모든 가맹점", "국내 가맹점", "국내외 가맹점", "기본 적립", "기본 할인"]),
]

EXCLUDED = [
    ("국세/지방세/공과금", ["국세", "지방세", "공과금", "4대보험", "상하수도"]),
    ("아파트관리비", ["아파트관리비", "아파트 관리비"]),
    ("대학등록금", ["대학등록금", "대학(대학원)", "등록금"]),
    ("상품권 구매", ["상품권", "기프트카드"]),
    ("선불카드 충전", ["선불카드", "선불전자지급", "포인트리 충전"]),
    ("해외이용금액", ["해외이용금액", "해외가맹점"]),
    ("무승인거래", ["무승인", "후불교통"]),
    ("취소금액", ["취소금액", "취소전표"]),
    ("정부지원금", ["정부지원금", "바우처", "보육료"]),
]


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_krw(text: str) -> int:
    m = re.search(r"(\d+)\s*만\s*(\d+)\s*천\s*원?", text)
    if m:
        return int(m.group(1)) * 10_000 + int(m.group(2)) * 1_000
    m = re.search(r"([0-9,]+(?:\.\d+)?)\s*(만\s*원|천\s*원|원)", text)
    if not m:
        return 0
    val = float(m.group(1).replace(",", ""))
    if "만" in m.group(2):
        return int(round(val * 10_000))
    if "천" in m.group(2):
        return int(round(val * 1_000))
    return int(round(val))


def parse_issuers_md(path: Path = ISSUERS_MD) -> tuple[list[dict], dict[str, str]]:
    """issuers.md에서 카드사별 카탈로그 URL 목록과 우회 URL 템플릿을 직접 파싱합니다."""
    text = path.read_text(encoding="utf-8")
    sources: list[dict] = []

    # 1) 통합 1차 소스 — 여신금융협회 공시
    m_crefia = re.search(r"https://gongsi\.crefia\.or\.kr/[^\s)]+", text)
    if m_crefia:
        sources.append({"issuer": "여신금융협회", "urls": [m_crefia.group(0)]})

    # 2) ### 카드사별 카탈로그 섹션 순회 (모바일 URL이 있으면 우선 배치)
    for sec in re.split(r"(?m)^###\s+", text)[1:]:
        lines = sec.splitlines()
        issuer = lines[0].split("(")[0].strip()
        if issuer == "일반 우회 절차":
            continue
        urls = [u.rstrip(").,") for u in re.findall(r"https?://[^\s)`'\"]+", "\n".join(lines))]
        urls = [u for u in dict.fromkeys(urls) if "{" not in u]
        if not urls:
            continue
        # issuers.md 원칙: 모바일 URL(m., smart.)이 있으면 정적 HTML 확률이 높아 우선 시도
        urls.sort(key=lambda u: 0 if ("//m." in u or "//smart." in u) else 1)
        sources.append({"issuer": issuer, "urls": urls})

    # 3) fetch 실패 시 우회 절차 표에서 템플릿 파싱
    bypass: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^\|\s*([^|]+?)\s*\|[^|]+\|\s*`?(https?://[^|`\s]+)`?", line.strip())
        if m and m.group(1) != "카드사":
            bypass[m.group(1).strip()] = m.group(2).strip()
    return sources, bypass


def fetch_html(url: str, timeout: int = 8) -> tuple[int, str, str]:
    resp = requests.get(url, headers=HEADERS, timeout=timeout)
    ctype = resp.headers.get("Content-Type", "").lower()
    if "euc-kr" in ctype or "cp949" in ctype:
        resp.encoding = "euc-kr"
    elif not resp.encoding or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = "utf-8"
    return resp.status_code, resp.encoding, resp.text


def discover_detail_targets(issuer: str, html: str, bypass: dict[str, str]) -> list[dict]:
    """카탈로그 HTML에서 개별 카드 상세 URL과 이름/유형을 추출합니다."""
    targets: list[dict] = []
    seen: set[str] = set()
    soup = BeautifulSoup(html, "html.parser")

    # KB국민카드 모바일 카탈로그 (fnVwCardDetail('<code'>) -> issuers.md 우회 URL 적용)
    if "KB국민" in issuer:
        kb_tpl = bypass.get("KB국민카드", "https://m.kbcard.com/c/{cooperationcode}")
        for el in soup.find_all(attrs={"onclick": re.compile(r"fnVwCardDetail\('\d+'\)")}):
            m_code = re.search(r"fnVwCardDetail\('(\d+)'\)", el.get("onclick", ""))
            if not m_code:
                continue
            code = m_code.group(1)
            if code in seen:
                continue
            seen.add(code)
            raw = clean(el.get_text(" "))
            m_name = re.match(r"^(.+?(?:체크카드(?:\([^)]+\))?|카드(?:\([^)]+\))?))", raw)
            targets.append({
                "card_id": f"kb-{code}",
                "issuer": "KB국민",
                "hint_name": clean(m_name.group(1)) if m_name else raw[:35],
                "hint_type": "check" if "체크" in raw else "credit",
                "url": kb_tpl.replace("{cooperationcode}", code),
                "fallback_url": f"https://m.kbcard.com/CRD/DVIEW/MCAMCXHIACRC0002?mainCC=a&cooperationcode={code}",
            })

    # 하나카드 (CD_PD_SEQ -> issuers.md 우회 URL: smart.hanacard.co.kr UTF-8)
    elif "하나" in issuer:
        hana_tpl = bypass.get("하나카드", "https://smart.hanacard.co.kr/MPACMM100M.web?CD_PD_SEQ={id}")
        for seq in dict.fromkeys(re.findall(r"CD_PD_SEQ=(\d+)", html)):
            targets.append({
                "card_id": f"hana-{seq}",
                "issuer": "하나",
                "hint_name": f"하나카드 #{seq}",
                "hint_type": "credit",
                "url": hana_tpl.replace("{id}", seq),
            })

    # 롯데카드 (LPCDADB_V100.lc?vtCdKndC=...)
    elif "롯데" in issuer:
        for code in dict.fromkeys(re.findall(r"vtCdKndC=([A-Z0-9-]+)", html)):
            targets.append({
                "card_id": f"lotte-{code.lower()}",
                "issuer": "롯데",
                "hint_name": f"롯데카드 {code}",
                "hint_type": "credit",
                "url": f"https://www.lottecard.co.kr/app/LPCDADB_V100.lc?vtCdKndC={code}",
            })

    # shortcut: JS-rendered issuers (Shinhan/Samsung/Hyundai/Woori/NH/BC/CREFIA AJAX) return no static card links with requests; upgrade to Playwright/PDF if needed
    return targets[:MAX_PER_ISSUER]


def classify_cat(text: str) -> str:
    low = text.lower()
    for cat, kws in CATEGORIES:
        if any(k.lower() in low for k in kws):
            return cat
    return "기타"


def parse_reward(text: str) -> tuple[str, float]:
    m = re.search(r"(?:리터|L)당\s*([0-9,]+)\s*원", text, re.I)
    if m:
        return "discount_fixed_per_liter", float(m.group(1).replace(",", ""))
    m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:까지\s*)?(청구\s*할인|환급\s*할인|즉시\s*할인|할인|캐시백|적립)", text)
    if m and 0.1 <= float(m.group(1)) <= 50.0:
        kind = m.group(2)
        rtype = "points_percent" if "적립" in kind else ("discount_percent" if "즉시" in kind else "cashback_percent")
        return rtype, float(m.group(1))
    m = re.search(r"(?:건당\s*)?([0-9,]+(?:\.\d+)?)\s*(만\s*원|천\s*원|원)\s*(청구\s*할인|환급\s*할인|즉시\s*할인|할인|캐시백)", text)
    if m:
        val = parse_krw(m.group(1) + m.group(2))
        if 100 <= val <= 50_000:
            return ("discount_fixed" if "즉시" in m.group(3) else "cashback_fixed"), float(val)
    return "", 0.0


def parse_card_detail(target: dict, status: int, enc: str, html: str) -> tuple[dict | None, list[dict]]:
    soup = BeautifulSoup(html, "html.parser")
    raw_title = clean(soup.title.text if soup.title else "")

    if raw_title.startswith("[") and "]" in raw_title:
        name = clean(raw_title[1:raw_title.index("]")])
    elif "|" in raw_title:
        name = clean(raw_title.split("|")[0])
    else:
        name = raw_title or target["hint_name"]

    # 사이트 메인 껍데기만 반환된 경우(동적 렌더링/잘못된 ID) 제외
    if not name or name in {"HANACARD (하나카드)", "하나카드", "롯데카드", "KB 국민카드", "페이지를 찾을 수 없습니다."}:
        return None, []

    card_type = "check" if ("체크" in name or "체크" in raw_title or target["hint_type"] == "check") else "credit"

    for noise in soup(["script", "style", "noscript", "header", "nav", "footer"]):
        noise.decompose()
    for h in soup.find_all(["h2", "h3"]):
        if any(k in clean(h.get_text(" ")) for k in ("추천카드", "카드 디자인", "친구들에게 공유")):
            for sib in list(h.find_next_siblings()):
                sib.decompose()
            if h.parent and h.parent.name in ("section", "div"):
                for sib in list(h.parent.find_next_siblings()):
                    sib.decompose()
            h.decompose()
            break

    body = clean(soup.get_text(" "))
    is_active = not bool(re.search(r"(신규\s*발급.{0,15}중단|발급이\s*중단|단종된\s*상품)", body))

    # 연회비: 체크는 0, 신용은 연회비 테이블 우선 탐색 (이벤트 '연회비 캐시백/면제' 오탐 방지)
    fee_dom, fee_ovs = 0, 0
    if card_type == "credit":
        fee_src = " ".join(clean(t.get_text(" ")) for t in soup.find_all("table") if "연회비" in t.get_text())
        if not fee_src:
            fee_src = body
        m_gen = re.search(r"일반카드[^0-9]{0,20}([0-9,]+)\s*원", fee_src)
        m_dom = re.search(r"국내전용[^0-9]{0,25}([0-9,]+)\s*원", fee_src)
        m_ovs = re.search(r"(?:국내외겸용|해외겸용|VISA|Master)[^0-9]{0,25}([0-9,]+)\s*원", fee_src, re.I)
        if m_gen:
            fee_dom = fee_ovs = int(m_gen.group(1).replace(",", ""))
        else:
            fee_dom = int(m_dom.group(1).replace(",", "")) if m_dom else 0
            fee_ovs = int(m_ovs.group(1).replace(",", "")) if m_ovs else fee_dom

    # 전월실적 구간 & 월 통합한도 테이블 파싱
    tier_map: dict[int, int] = {}
    for tbl in soup.find_all("table"):
        t_txt = clean(tbl.get_text(" "))
        if "연회비" in t_txt or not any(k in t_txt for k in ("전월 이용실적", "전월 이용금액", "할인한도")):
            continue
        for tr in tbl.find_all("tr"):
            r_txt = clean(tr.get_text(" "))
            m_p = re.search(r"(\d{1,3})\s*만\s*원\s*이상", r_txt)
            if not m_p:
                continue
            perf = int(m_p.group(1)) * 10_000
            after = re.sub(r"^\s*\d{1,3}\s*만\s*원\s*미만", "", r_txt[m_p.end():])
            cap = parse_krw(after)
            if 100_000 <= perf <= 3_000_000 and 1_000 <= cap <= 200_000:
                tier_map[perf] = max(tier_map.get(perf, 0), cap)

    pairs = sorted(tier_map.items())[:3]
    if not pairs:
        perfs = sorted({int(x) * 10_000 for x in re.findall(r"전월\s*이용실적\s*(\d{1,3})\s*만\s*원\s*이상", body) if 10 <= int(x) <= 200})[:3]
        pairs = [(p, 0) for p in perfs]
    t_min = [p for p, _ in pairs] + [0, 0, 0]
    t_cap = [c for _, c in pairs] + [0, 0, 0]

    # 실적 제외 항목 + '혜택받은 거래' 함정 탐지
    excl_src = " ".join(clean(h.parent.get_text(" ")) for h in soup.find_all(["h3", "h4"]) if h.parent and "실적 제외" in h.get_text()) or body
    excl = [lbl for lbl, kws in EXCLUDED if any(k in excl_src for k in kws)]
    trap = bool(re.search(r"(할인\s*받은\s*(?:이용건|거래|매출)|혜택\s*(?:받은|적용)\s*(?:거래|매출|이용건))", excl_src))
    if trap:
        excl.append("혜택받은 거래")

    method = next((m for m in ("환급할인", "청구할인", "결제계좌 입금", "포인트 적립", "즉시할인") if m in body), "청구할인")

    # 혜택 추출: 1) KB 신형 컨테이너(.card-benefit__container) 2) 타이틀 요약([카드명] 혜택...) 폴백
    benefits: list[dict] = []
    seen_b: set[str] = set()
    for box in soup.select("div.card-benefit__container"):
        t_el = box.select_one(".card-benefit__title")
        if not t_el:
            continue
        b_title = clean(t_el.get_text(" "))
        b_txt = clean(box.get_text(" "))
        r_type, r_val = parse_reward(b_title)
        if not r_type:
            r_type, r_val = parse_reward(b_txt)
        if not r_type or b_title in seen_b:
            continue
        seen_b.add(b_title)
        cap_m = re.search(r"월\s*(?:통합\s*)?(?:할인|적립)?\s*한도\s*[:：]?\s*([0-9,]+\s*(?:만\s*원|천\s*원|원))", b_txt)
        min_m = re.search(r"건당\s*([0-9,]+\s*(?:만\s*원|천\s*원|원))\s*이상", b_txt)
        cnt_m = re.search(r"월\s*(\d+)\s*회", b_txt)
        req_m = re.search(r"전월\s*이용실적\s*(\d{1,3})\s*만\s*원\s*이상", b_txt)
        req_perf = 0 if "전월 이용실적 조건 없" in b_txt else (int(req_m.group(1)) * 10_000 if req_m else t_min[0])
        benefits.append({
            "benefit_id": f"{target['card_id']}-b{len(benefits) + 1:02d}",
            "card_id": target["card_id"],
            "title": b_title[:80],
            "category": classify_cat(f"{b_title} {b_txt[:100]}"),
            "merchants": "ALL",
            "reward_type": r_type,
            "reward_value": r_val,
            "min_tx_krw": parse_krw(min_m.group(1)) if min_m else 0,
            "monthly_cap_krw": parse_krw(cap_m.group(1)) if cap_m else 0,
            "max_count_per_month": int(cnt_m.group(1)) if cnt_m else 0,
            "required_perf_min_krw": req_perf,
            "channel_scope": "online" if "온라인" in b_title else ("offline" if "오프라인" in b_title else "all"),
            "notes": b_txt[:140],
            "is_active": is_active,
            "raw_note": "benefit-container",
        })

    if not benefits and "[" in raw_title and "]" in raw_title:
        summary = clean(raw_title.split("]", 1)[1].split("- KB")[0])
        r_type, r_val = parse_reward(summary)
        if r_type:
            benefits.append({
                "benefit_id": f"{target['card_id']}-b01",
                "card_id": target["card_id"],
                "title": summary[:80],
                "category": classify_cat(summary),
                "merchants": "ALL",
                "reward_type": r_type,
                "reward_value": r_val,
                "min_tx_krw": 0,
                "monthly_cap_krw": t_cap[0],
                "max_count_per_month": 0,
                "required_perf_min_krw": t_min[0],
                "channel_scope": "all",
                "notes": summary[:140],
                "is_active": is_active,
                "raw_note": "title-summary",
            })

    caveats = []
    if not is_active:
        caveats.append("신규발급 중단(단종) 감지")
    if trap:
        caveats.append("할인/혜택 적용 거래 전월실적 제외 함정 주의")
    if not caveats:
        caveats.append("상세 조건은 카드사 공식 약관 원문 확인 필요")

    card_row = {
        "card_id": target["card_id"],
        "issuer": target["issuer"],
        "name": name,
        "card_type": card_type,
        "annual_fee_domestic": fee_dom,
        "annual_fee_overseas": fee_ovs,
        "tier1_min_krw": t_min[0],
        "tier1_cap_krw": t_cap[0],
        "tier2_min_krw": t_min[1],
        "tier2_cap_krw": t_cap[1],
        "tier3_min_krw": t_min[2],
        "tier3_cap_krw": t_cap[2],
        "excluded_items": "|".join(excl),
        "excludes_benefited_tx": trap,
        "reward_method": method,
        "caveats": "|".join(caveats),
        "source_url": target["url"],
        "extracted_at": TODAY,
        "is_active": is_active,
        "raw_note": f"parsed ({len(benefits)} benefits)",
        "crawl_status": f"HTTP {status} ({enc}, len={len(html)})",
    }
    return card_row, benefits


def self_check() -> None:
    """오프라인 자가 검증: issuers.md 파싱 및 금액/혜택 정규식 확인."""
    sources, bypass = parse_issuers_md()
    assert len(sources) >= 10, f"Expected >=10 issuers from issuers.md, got {len(sources)}"
    assert any("KB국민" in s["issuer"] and "m.kbcard.com" in s["urls"][0] for s in sources)
    assert "KB국민카드" in bypass and "하나카드" in bypass
    assert parse_krw("1만 5천원") == 15_000 and parse_krw("30만원") == 300_000
    assert parse_reward("스타벅스 10% 환급할인") == ("cashback_percent", 10.0)
    assert parse_reward("주유 리터당 60원 할인") == ("discount_fixed_per_liter", 60.0)
    print(f"SELF-CHECK OK: issuers={len(sources)}, bypass_rules={len(bypass)}")


def main() -> None:
    if "--check" in sys.argv:
        self_check()
        return

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    sources, bypass = parse_issuers_md()
    print(f"[issuers.md 로드] 소스 {len(sources)}개, 우회 규칙 {len(bypass)}개\n")

    all_targets: list[dict] = []
    for src in sources:
        issuer = src["issuer"]
        found_for_issuer: list[dict] = []
        for url in src["urls"]:
            try:
                status, enc, html = fetch_html(url)
                if status != 200:
                    print(f"[카탈로그] {issuer:8s} | HTTP {status} -> {url}")
                    continue
                found = discover_detail_targets(issuer, html, bypass)
                print(f"[카탈로그] {issuer:8s} | HTTP {status} ({enc}) | 발견 {len(found):2d}건 | {url}")
                if found:
                    found_for_issuer = found
                    break
            except Exception as exc:
                print(f"[카탈로그] {issuer:8s} | FAIL ({exc.__class__.__name__}) | {url}")
        all_targets.extend(found_for_issuer)

    cards: list[dict] = []
    benefits: list[dict] = []
    print(f"\n[상세 수집 시작] 총 {len(all_targets)}건")
    for idx, tgt in enumerate(all_targets, start=1):
        urls = [tgt["url"]] + ([tgt["fallback_url"]] if tgt.get("fallback_url") else [])
        card_row, b_rows = None, []
        for u in urls:
            try:
                status, enc, html = fetch_html(u)
                if status == 200:
                    tgt["url"] = u
                    card_row, b_rows = parse_card_detail(tgt, status, enc, html)
                    if card_row:
                        break
            except Exception:
                continue
        if card_row:
            cards.append(card_row)
            benefits.extend(b_rows)
            print(
                f"[{idx:02d}/{len(all_targets)}] {card_row['issuer']} | {card_row['card_type']:6s} | "
                f"{card_row['name']:26s} | 연회비={card_row['annual_fee_domestic']:>6,}원 | "
                f"실적={card_row['tier1_min_krw']:>7,}원 | 혜택={len(b_rows):2d}건 | 함정={card_row['excludes_benefited_tx']}"
            )
        else:
            print(f"[{idx:02d}/{len(all_targets)}] SKIP {tgt['card_id']} (정적 HTML 본문 없음/동적 렌더링)")
        time.sleep(0.3)

    card_fields = [
        "card_id", "issuer", "name", "card_type", "annual_fee_domestic", "annual_fee_overseas",
        "tier1_min_krw", "tier1_cap_krw", "tier2_min_krw", "tier2_cap_krw", "tier3_min_krw", "tier3_cap_krw",
        "excluded_items", "excludes_benefited_tx", "reward_method", "caveats",
        "source_url", "extracted_at", "is_active", "raw_note", "crawl_status",
    ]
    benefit_fields = [
        "benefit_id", "card_id", "title", "category", "merchants", "reward_type", "reward_value",
        "min_tx_krw", "monthly_cap_krw", "max_count_per_month", "required_perf_min_krw",
        "channel_scope", "notes", "is_active", "raw_note",
    ]

    with (DATA_DIR / "cards_raw.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=card_fields)
        w.writeheader()
        w.writerows(cards)

    with (DATA_DIR / "benefits_raw.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=benefit_fields)
        w.writeheader()
        w.writerows(benefits)

    print(f"\n저장 완료: data/cards/cards_raw.csv ({len(cards)}종), data/cards/benefits_raw.csv ({len(benefits)}건)")


if __name__ == "__main__":
    main()
