"""Smart Card Advisor 순수 계산 엔진 (네트워크·UI 의존성 0%).

KNIME 정제 CSV 2종(data/cards/cards_cleaned.csv, data/cards/benefits_cleaned.csv)만을
단일 진실 원천(SSOT)으로 읽어 아래 5가지를 런타임에 동적 계산합니다:
1. 카탈로그 로드 및 파싱 노이즈 방어
2. 원시 마이데이터 로드 및 CSV 입출력
3. 약관 대조 동적 실적·'혜택받은 거래' 함정·당월 잔여 한도 계산
4. 결제 전 보유 카드 할인 비교표 및 실적 방어 조언
5. 전체 카탈로그 원카드 TOP 10 & 투카드(기존 유지 + 신규 1장) 시너지 분석
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CARDS_DIR = DATA_DIR / "cards"
MYDATA_DIR = DATA_DIR / "mydata"

FUEL_PRICE_PER_LITER = 1650
PERF_DEFENSE_THRESHOLD_KRW = 100_000
DEFAULT_BENEFIT_CAP_CHECK = 5_000
DEFAULT_BENEFIT_CAP_CREDIT = 10_000

VALID_CATEGORIES = (
    "주유", "교통", "통신", "카페", "편의점", "배달", "간편결제",
    "대형마트", "백화점", "온라인쇼핑", "OTT/구독", "외식", "여가/문화",
    "여행", "해외이용", "학원/교육", "공과금", "전체", "기타",
)
RAW_TX_KEYS = ("tx_id", "card_id", "approved_date", "merchant_name", "channel", "category", "amount_krw")

EXCLUSION_RULES: dict[str, tuple[set[str], tuple[str, ...]]] = {
    "국세/지방세/공과금": ({"공과금"}, ("공과금", "도시가스", "전기요금", "상하수도", "국세", "지방세", "4대보험")),
    "아파트관리비": (set(), ("아파트관리비", "관리비")),
    "대학등록금": (set(), ("대학등록금", "등록금")),
    "상품권 구매": (set(), ("상품권", "기프트카드", "컬쳐랜드", "해피머니")),
    "선불카드 충전": (set(), ("선불카드", "선불충전", "선불전자지급", "티머니 선불", "충전")),
    "해외이용금액": ({"해외이용"}, ("해외",)),
    "무승인거래": (set(), ("무승인",)),
    "취소금액": (set(), ("취소",)),
    "정부지원금": (set(), ("정부지원금", "바우처")),
}


def _clean_str(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    return html.unescape(str(val)).strip()


def _to_int(val: Any, default: int = 0) -> int:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return default


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _parse_json_field(val: Any, fallback: Any) -> Any:
    raw = _clean_str(val)
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return fallback


def _resolve_domestic_fee(row: dict[str, Any], card_type: str) -> int:
    if card_type == "check":
        return 0
    if "annual_fee_domestic" in row and not pd.isna(row.get("annual_fee_domestic")):
        return max(0, _to_int(row["annual_fee_domestic"]))
    raw_fee = _clean_str(row.get("annual_fee_raw"))
    m = re.search(r"국내(?:전용)?[^0-9]{0,15}([0-9,]+)\s*원", raw_fee)
    if m:
        return int(m.group(1).replace(",", ""))
    return max(0, _to_int(row.get("annual_fee_overseas")))


def prev_month_of(ym: str) -> str:
    year, month = map(int, ym.split("-"))
    return f"{year - 1}-12" if month == 1 else f"{year:04d}-{month - 1:02d}"


def _seek_zero(source: Any) -> Any:
    if hasattr(source, "seek"):
        source.seek(0)
    return source


def load_catalog(
    cards_source: Any = None,
    benefits_source: Any = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """KNIME 정제 CSV 2종(기본 경로 또는 업로드 파일)을 로드·정규화합니다."""
    c_src = _seek_zero(cards_source) if cards_source is not None else CARDS_DIR / "cards_cleaned.csv"
    b_src = _seek_zero(benefits_source) if benefits_source is not None else CARDS_DIR / "benefits_cleaned.csv"

    cards_df = pd.read_csv(c_src)
    benefits_df = pd.read_csv(b_src)

    missing_c = {"card_id", "name", "issuer"} - set(cards_df.columns)
    if missing_c:
        raise ValueError(f"카드 CSV 필수 컬럼 누락: {sorted(missing_c)}")
    missing_b = {"benefit_id", "card_id", "reward_type", "reward_value"} - set(benefits_df.columns)
    if missing_b:
        raise ValueError(f"혜택 CSV 필수 컬럼 누락: {sorted(missing_b)}")

    cards: dict[str, dict[str, Any]] = {}
    for row in cards_df.to_dict(orient="records"):
        cid = _clean_str(row.get("card_id"))
        if not cid:
            continue
        ctype = _clean_str(row.get("type") or row.get("card_type") or "credit").lower()
        excluded_raw = _clean_str(row.get("performance_excluded") or row.get("excluded_items"))
        excluded = [x.strip() for x in excluded_raw.split("|") if x.strip()]
        tiers = _parse_json_field(row.get("performance_tiers"), [])
        if not isinstance(tiers, list):
            tiers = []
        caveats_raw = _clean_str(row.get("caveats"))
        caveats = [x.strip() for x in caveats_raw.split("|") if x.strip()]

        cards[cid] = {
            "card_id": cid,
            "issuer": _clean_str(row.get("issuer")),
            "name": _clean_str(row.get("name")),
            "type": ctype,
            "image_url": _clean_str(row.get("image_url")),
            "source_url": _clean_str(row.get("source_url")),
            "annual_fee_domestic": _resolve_domestic_fee(row, ctype),
            "annual_fee_overseas": max(0, _to_int(row.get("annual_fee_overseas"))),
            "performance_min_krw": max(0, _to_int(row.get("performance_min_krw"))),
            "performance_tiers": tiers,
            "performance_excluded": excluded,
            "excludes_benefited_tx": "혜택받은 거래" in excluded or str(row.get("excludes_benefited_tx") or "").strip().lower() == "true",
            "monthly_cap_krw": max(0, _to_int(row.get("monthly_cap_krw"))),
            "monthly_cap_notes": _clean_str(row.get("monthly_cap_notes")),
            "reward_schedule_method": _clean_str(row.get("reward_schedule_method")) or "청구할인",
            "summary": _clean_str(row.get("summary")),
            "caveats": caveats,
            "extracted_at": _clean_str(row.get("extracted_at")),
            "extraction_confidence": _to_float(row.get("extraction_confidence"), 0.8),
        }

    benefits_map: dict[str, list[dict[str, Any]]] = {cid: [] for cid in cards}
    for row in benefits_df.to_dict(orient="records"):
        cid = _clean_str(row.get("card_id"))
        if cid not in cards:
            continue
        title = _clean_str(row.get("title"))
        # 크롤링 노이즈 방어: 유의사항/안내/제외 문단 행 제거
        if re.search(r"유의사항|안내|제외", title):
            continue

        rtype = _clean_str(row.get("reward_type"))
        rval = _to_float(row.get("reward_value"), 0.0)
        if not rtype or rval <= 0:
            continue
        # 연간 바우처/이벤트 오파싱 방어 (월 정액 2만원 초과 제외, 비율 50% 상한)
        if rtype in {"cashback_fixed", "discount_fixed"} and rval > 20_000:
            continue
        if rtype in {"cashback_percent", "discount_percent", "points_percent"} and rval > 50.0:
            rval = 50.0

        min_tx = max(0, _to_int(row.get("min_transaction_krw") or row.get("min_tx_krw")))
        # 전월실적(>=10만원)이 건당 최소 결제액으로 오파싱된 행 보정
        if min_tx >= 100_000:
            min_tx = 0

        merch_raw = _clean_str(row.get("merchants"))
        merchants = [] if merch_raw.upper() in {"", "ALL"} else [m.strip() for m in merch_raw.split("|") if m.strip()]
        freq = _parse_json_field(row.get("frequency"), {})
        if not isinstance(freq, dict):
            freq = {}

        benefits_map[cid].append({
            "benefit_id": _clean_str(row.get("benefit_id")),
            "card_id": cid,
            "title": title,
            "category": _clean_str(row.get("category")) or "기타",
            "merchants": merchants,
            "reward_type": rtype,
            "reward_value": rval,
            "min_transaction_krw": min_tx,
            "max_count_per_day": max(0, _to_int(freq.get("per_day") or row.get("max_count_per_day"))),
            "max_count_per_month": max(0, _to_int(freq.get("per_month") or row.get("max_count_per_month"))),
            "monthly_cap_krw": max(0, _to_int(row.get("monthly_cap_krw"))),
            "required_performance_min_krw": max(0, _to_int(row.get("required_performance_min_krw") or row.get("required_perf_min_krw"))),
            "notes": _clean_str(row.get("notes")),
        })

    return cards, benefits_map


def load_persona(path_or_key: str | Path = "A") -> dict[str, Any]:
    """원시 마이데이터 페르소나 JSON 로드 (사전 계산 정답 필드 금지 검증 포함)."""
    key_map = {
        "A": MYDATA_DIR / "persona_a_student.json",
        "persona_a_student": MYDATA_DIR / "persona_a_student.json",
    }
    path = key_map.get(str(path_or_key), Path(path_or_key))
    data = json.loads(path.read_text(encoding="utf-8"))
    allowed = set(RAW_TX_KEYS)
    for tx in data.get("transactions", []):
        extra = set(tx.keys()) - allowed
        if extra:
            raise ValueError(f"원시 마이데이터에 금지된 사전 계산 필드가 포함됨: {extra}")
    return data


def with_persona_cards(
    cards: dict[str, dict[str, Any]],
    benefits_map: dict[str, list[dict[str, Any]]],
    persona: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """KNIME SSOT CSV를 수정하지 않고 페르소나의 보유 카드 스펙(owned_card_specs)을 카탈로그에 병합합니다."""
    specs = persona.get("owned_card_specs") or []
    if not specs:
        return cards, benefits_map
    merged_cards = dict(cards)
    merged_benefits = {k: list(v) for k, v in benefits_map.items()}
    for spec in specs:
        cid = spec["card_id"]
        raw_caveats = spec.get("caveats")
        caveats = (
            [str(x).strip() for x in raw_caveats if str(x).strip()]
            if isinstance(raw_caveats, list)
            else [x.strip() for x in _clean_str(raw_caveats).split("|") if x.strip()]
        )
        merged_cards[cid] = {
            "card_id": cid,
            "issuer": spec.get("issuer", ""),
            "name": spec.get("name", cid),
            "type": spec.get("type", "credit"),
            "image_url": spec.get("image_url", ""),
            "source_url": spec.get("source_url", ""),
            "annual_fee_domestic": int(spec.get("annual_fee_domestic", 0)),
            "annual_fee_overseas": int(spec.get("annual_fee_overseas", spec.get("annual_fee_domestic", 0))),
            "performance_min_krw": int(spec.get("performance_min_krw", 0)),
            "performance_tiers": list(spec.get("performance_tiers", [])),
            "performance_excluded": list(spec.get("performance_excluded", [])),
            "excludes_benefited_tx": bool(spec.get("excludes_benefited_tx", False)),
            "monthly_cap_krw": int(spec.get("monthly_cap_krw", 0)),
            "monthly_cap_notes": spec.get("monthly_cap_notes", ""),
            "reward_schedule_method": spec.get("reward_schedule_method", ""),
            "summary": spec.get("summary", ""),
            "caveats": caveats,
            "extracted_at": "",
            "extraction_confidence": 1.0,
        }
        merged_benefits[cid] = [
            {
                "benefit_id": b.get("benefit_id", f"{cid}-b{i}"),
                "card_id": cid,
                "title": b.get("title", ""),
                "category": b.get("category", "기타"),
                "merchants": list(b.get("merchants", [])),
                "reward_type": b.get("reward_type", "cashback_percent"),
                "reward_value": float(b.get("reward_value", 0)),
                "min_transaction_krw": int(b.get("min_transaction_krw", 0)),
                "max_count_per_day": int(b.get("max_count_per_day", 0)),
                "max_count_per_month": int(b.get("max_count_per_month", 0)),
                "monthly_cap_krw": int(b.get("monthly_cap_krw", 0)),
                "required_performance_min_krw": int(b.get("required_performance_min_krw", 0)),
                "notes": b.get("notes", ""),
            }
            for i, b in enumerate(spec.get("benefits", []), 1)
        ]
    return merged_cards, merged_benefits


def transactions_to_csv(transactions: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(RAW_TX_KEYS))
    writer.writeheader()
    for tx in transactions:
        writer.writerow({k: tx.get(k, "") for k in RAW_TX_KEYS})
    return buf.getvalue()


def transactions_from_csv(file_or_str: Any) -> list[dict[str, Any]]:
    src = io.StringIO(file_or_str) if isinstance(file_or_str, str) else _seek_zero(file_or_str)
    df = pd.read_csv(src)
    missing = {"approved_date", "amount_krw"} - set(df.columns)
    if missing:
        raise ValueError(f"거래 내역 CSV 필수 컬럼 누락: {sorted(missing)}")
    txs: list[dict[str, Any]] = []
    for idx, row in enumerate(df.to_dict(orient="records"), start=1):
        amt = _to_int(row.get("amount_krw"))
        if amt <= 0:
            continue
        txs.append({
            "tx_id": _clean_str(row.get("tx_id")) or f"CSV-{idx:04d}",
            "card_id": _clean_str(row.get("card_id")),
            "approved_date": _clean_str(row.get("approved_date")),
            "merchant_name": _clean_str(row.get("merchant_name")),
            "channel": _clean_str(row.get("channel")) or "offline",
            "category": _clean_str(row.get("category")) or "기타",
            "amount_krw": amt,
        })
    return txs


def is_unlimited_base_benefit(benefit: dict[str, Any]) -> bool:
    return (
        benefit["category"] == "전체"
        and benefit["reward_type"] in {"cashback_percent", "discount_percent", "points_percent"}
        and benefit["reward_value"] <= 2.5
        and benefit["monthly_cap_krw"] == 0
    )


def estimate_total_cap(card: dict[str, Any], recognized_perf_krw: int) -> tuple[int, bool]:
    """카드 월 통합 할인한도를 반환합니다. (한도 원화, 보수 추정치 여부)."""
    if card["monthly_cap_krw"] > 0:
        return card["monthly_cap_krw"], False
    # shortcut: CSV에 월 통합한도가 미파싱(0)인 카드는 검색 통계 기반 전월실적 구간 평균값으로 보수 추정
    if card["type"] == "check":
        if recognized_perf_krw >= 500_000:
            return 30_000, True
        if recognized_perf_krw >= 300_000:
            return 20_000, True
        return 10_000, True
    if recognized_perf_krw >= 1_000_000:
        return 40_000, True
    if recognized_perf_krw >= 500_000:
        return 25_000, True
    return 10_000, True


def effective_benefit_cap(benefit: dict[str, Any], card_type: str) -> int:
    if is_unlimited_base_benefit(benefit):
        return 10**9
    if benefit["monthly_cap_krw"] > 0:
        return benefit["monthly_cap_krw"]
    return DEFAULT_BENEFIT_CAP_CHECK if card_type == "check" else DEFAULT_BENEFIT_CAP_CREDIT


def _merchant_token_matches(token: str, tx_merch: str) -> bool:
    t = token.lower()
    if t.isascii():
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", tx_merch))
    return t in tx_merch


def matches_benefit(tx: dict[str, Any], benefit: dict[str, Any]) -> bool:
    tx_cat = tx.get("category", "")
    tx_merch = (tx.get("merchant_name") or "").strip().lower()
    b_cat = benefit["category"]
    merchants = benefit["merchants"]

    if b_cat == "전체":
        return True
    if not merchants:
        return b_cat == tx_cat
    # 오프라인 업종만 직접 선택(상호명 미입력)한 경우 카테고리 대표 혜택 매칭 허용
    if not tx_merch:
        return b_cat == tx_cat
    return any(_merchant_token_matches(m, tx_merch) for m in merchants)


def raw_tx_discount(tx: dict[str, Any], benefit: dict[str, Any]) -> int:
    amt = int(tx["amount_krw"])
    if amt < benefit["min_transaction_krw"]:
        return 0
    rtype = benefit["reward_type"]
    rval = benefit["reward_value"]
    if rtype in {"cashback_percent", "discount_percent", "points_percent"}:
        return int(round(amt * (rval / 100.0)))
    if rtype in {"cashback_fixed", "discount_fixed"}:
        return min(int(round(rval)), amt)
    if rtype == "discount_fixed_per_liter":
        return min(int(round((amt / FUEL_PRICE_PER_LITER) * rval)), amt)
    return 0


def benefit_perf_required(card: dict[str, Any], benefit: dict[str, Any]) -> int:
    if benefit["required_performance_min_krw"] > 0:
        return benefit["required_performance_min_krw"]
    # 무실적 키워드가 명시된 혜택은 0원 허용, 그 외는 카드 기본 최소 실적 적용
    if "무관" in benefit["title"] or "무실적" in benefit["title"] or "무관" in benefit["notes"]:
        return 0
    return card["performance_min_krw"]


def find_best_matching_benefit(
    tx: dict[str, Any],
    card: dict[str, Any],
    benefits: list[dict[str, Any]],
    recognized_perf_krw: int | None = None,
) -> tuple[dict[str, Any] | None, int]:
    best_b: dict[str, Any] | None = None
    best_amt = 0
    for b in benefits:
        if recognized_perf_krw is not None and recognized_perf_krw < benefit_perf_required(card, b):
            continue
        if not matches_benefit(tx, b):
            continue
        disc = raw_tx_discount(tx, b)
        if disc > best_amt:
            best_amt = disc
            best_b = b
    return best_b, best_amt


def get_tx_exclusion_reason(tx: dict[str, Any], card: dict[str, Any]) -> str | None:
    tx_cat = tx.get("category", "")
    tx_merch = tx.get("merchant_name", "")
    if int(tx.get("amount_krw", 0)) < 0:
        return "취소금액"
    for item in card["performance_excluded"]:
        if item == "혜택받은 거래":
            continue
        rule = EXCLUSION_RULES.get(item)
        if not rule:
            continue
        cats, keywords = rule
        if tx_cat in cats or any(k in tx_merch for k in keywords):
            return item
    return None


def calculate_card_performance(
    card: dict[str, Any],
    benefits: list[dict[str, Any]],
    transactions: list[dict[str, Any]],
    target_month: str,
    filter_by_card_id: bool = True,
) -> dict[str, Any]:
    """특정 월의 카드 실적을 약관 제외·'혜택받은 거래' 함정까지 동적으로 계산합니다."""
    month_txs = [
        tx for tx in transactions
        if tx.get("approved_date", "").startswith(target_month)
        and (not filter_by_card_id or tx.get("card_id") == card["card_id"])
    ]

    total_spend = 0
    rule_excluded = 0
    benefited_excluded = 0
    excluded_breakdown: dict[str, int] = {}

    for tx in month_txs:
        amt = int(tx["amount_krw"])
        total_spend += amt
        reason = get_tx_exclusion_reason(tx, card)
        if reason:
            rule_excluded += amt
            excluded_breakdown[reason] = excluded_breakdown.get(reason, 0) + amt
            continue
        if card["excludes_benefited_tx"]:
            matched_b, disc = find_best_matching_benefit(tx, card, benefits, recognized_perf_krw=None)
            if matched_b is not None and disc > 0:
                benefited_excluded += amt
                excluded_breakdown["혜택받은 거래(함정)"] = excluded_breakdown.get("혜택받은 거래(함정)", 0) + amt

    recognized = max(0, total_spend - rule_excluded - benefited_excluded)
    min_perf = card["performance_min_krw"]
    remaining_to_min = max(0, min_perf - recognized)

    # 다음 구간(예: 20만 충족 후 30만 구간) 안내 계산
    tier_mins = sorted({min_perf} | {b["required_performance_min_krw"] for b in benefits if b["required_performance_min_krw"] > 0} | {
        _to_int(t.get("min_krw")) for t in card["performance_tiers"] if isinstance(t, dict) and _to_int(t.get("min_krw")) > 0
    })
    next_goal = next((m for m in tier_mins if m > recognized), 0)

    return {
        "card_id": card["card_id"],
        "target_month": target_month,
        "tx_count": len(month_txs),
        "total_spend_krw": total_spend,
        "rule_excluded_krw": rule_excluded,
        "benefited_tx_excluded_krw": benefited_excluded,
        "total_excluded_krw": rule_excluded + benefited_excluded,
        "excluded_breakdown": excluded_breakdown,
        "recognized_perf_krw": recognized,
        "required_min_krw": min_perf,
        "is_min_met": recognized >= min_perf,
        "remaining_to_min_krw": remaining_to_min,
        "next_tier_goal_krw": next_goal,
        "remaining_to_next_goal_krw": max(0, next_goal - recognized) if next_goal else 0,
    }


def simulate_month_benefits(
    card: dict[str, Any],
    benefits: list[dict[str, Any]],
    month_txs: list[dict[str, Any]],
    prev_recognized_perf_krw: int,
) -> dict[str, Any]:
    """전월 인정 실적을 바탕으로 한 달 거래를 시간순 시뮬레이션해 실효 혜택과 잔여 한도를 계산합니다."""
    total_cap, cap_estimated = estimate_total_cap(card, prev_recognized_perf_krw)
    used_total_capped = 0
    total_benefit = 0
    used_by_benefit: dict[str, int] = {}
    count_by_benefit: dict[str, int] = {}
    daily_count_by_benefit: dict[tuple[str, str], int] = {}

    for tx in sorted(month_txs, key=lambda x: (x.get("approved_date", ""), x.get("tx_id", ""))):
        if int(tx.get("amount_krw", 0)) <= 0:
            continue
        tx_date = tx.get("approved_date", "")[:10]
        best_b, best_disc = None, 0
        for b in benefits:
            if prev_recognized_perf_krw < benefit_perf_required(card, b):
                continue
            if not matches_benefit(tx, b):
                continue
            raw_d = raw_tx_discount(tx, b)
            if raw_d <= 0:
                continue
            bid = b["benefit_id"]
            if b["max_count_per_month"] > 0 and count_by_benefit.get(bid, 0) >= b["max_count_per_month"]:
                continue
            max_day = b.get("max_count_per_day", 0)
            if max_day > 0 and daily_count_by_benefit.get((bid, tx_date), 0) >= max_day:
                continue
            b_cap = effective_benefit_cap(b, card["type"])
            rem_b = max(0, b_cap - used_by_benefit.get(bid, 0))
            if is_unlimited_base_benefit(b):
                actual = min(raw_d, rem_b)
            else:
                rem_total = max(0, total_cap - used_total_capped)
                actual = min(raw_d, rem_b, rem_total)
            if actual > best_disc:
                best_disc = actual
                best_b = b

        if best_b is not None and best_disc > 0:
            bid = best_b["benefit_id"]
            used_by_benefit[bid] = used_by_benefit.get(bid, 0) + best_disc
            count_by_benefit[bid] = count_by_benefit.get(bid, 0) + 1
            daily_count_by_benefit[(bid, tx_date)] = daily_count_by_benefit.get((bid, tx_date), 0) + 1
            if not is_unlimited_base_benefit(best_b):
                used_total_capped += best_disc
            total_benefit += best_disc

    return {
        "total_benefit_krw": total_benefit,
        "used_capped_krw": used_total_capped,
        "total_cap_krw": total_cap,
        "remaining_total_cap_krw": max(0, total_cap - used_total_capped),
        "cap_is_estimated": cap_estimated,
        "used_by_benefit": used_by_benefit,
        "count_by_benefit": count_by_benefit,
        "daily_count_by_benefit": daily_count_by_benefit,
    }


def calculate_remaining_caps(
    card: dict[str, Any],
    benefits: list[dict[str, Any]],
    transactions: list[dict[str, Any]],
    prev_month: str,
    curr_month: str,
) -> dict[str, Any]:
    prev_perf = calculate_card_performance(card, benefits, transactions, prev_month)
    curr_perf = calculate_card_performance(card, benefits, transactions, curr_month)
    curr_txs = [
        tx for tx in transactions
        if tx.get("card_id") == card["card_id"] and tx.get("approved_date", "").startswith(curr_month)
    ]
    sim = simulate_month_benefits(card, benefits, curr_txs, prev_perf["recognized_perf_krw"])
    return {
        "prev_perf": prev_perf,
        "curr_perf": curr_perf,
        **sim,
    }


def recommend_owned_cards_for_payment(
    owned_card_ids: list[str],
    cards: dict[str, dict[str, Any]],
    benefits_map: dict[str, list[dict[str, Any]]],
    transactions: list[dict[str, Any]],
    merchant_name: str,
    category: str,
    channel: str,
    amount_krw: int,
    reference_month: str = "2026-11",
) -> dict[str, Any]:
    """결제 직전 보유 카드만 대상으로 예상 할인액·실효율·실적 방어 전략을 비교합니다."""
    prev_month = prev_month_of(reference_month)
    probe_tx = {
        "tx_id": "PROBE",
        "approved_date": f"{reference_month}-28",
        "merchant_name": merchant_name,
        "channel": channel,
        "category": category,
        "amount_krw": int(amount_krw),
    }

    rows: list[dict[str, Any]] = []
    for cid in owned_card_ids:
        card = cards.get(cid)
        if not card:
            continue
        benefits = benefits_map.get(cid, [])
        state = calculate_remaining_caps(card, benefits, transactions, prev_month, reference_month)
        prev_perf = state["prev_perf"]
        curr_perf = state["curr_perf"]
        prev_rec = prev_perf["recognized_perf_krw"]

        # 이번 1건 결제 시 적용 가능한 최고 혜택 탐색 (실적 제외 항목이라도 혜택 자체는 정상 평가)
        best_b, best_disc = None, 0
        reason = "혜택 미적용 (일반 결제)"
        excl_reason = get_tx_exclusion_reason(probe_tx, card)
        probe_date = probe_tx["approved_date"][:10]
        if amount_krw > 0:
            for b in benefits:
                if not matches_benefit(probe_tx, b):
                    continue
                req_p = benefit_perf_required(card, b)
                if prev_rec < req_p:
                    reason = f"전월실적 미충족 ({prev_rec:,}원 / 필요 {req_p:,}원)"
                    continue
                raw_d = raw_tx_discount(probe_tx, b)
                if raw_d <= 0:
                    reason = f"건당 최소금액 미달 (필요 {b['min_transaction_krw']:,}원)"
                    continue
                bid = b["benefit_id"]
                if b["max_count_per_month"] > 0 and state["count_by_benefit"].get(bid, 0) >= b["max_count_per_month"]:
                    reason = "월 적용 횟수 소진"
                    continue
                max_day = b.get("max_count_per_day", 0)
                if max_day > 0 and state["daily_count_by_benefit"].get((bid, probe_date), 0) >= max_day:
                    reason = "일 적용 횟수 소진"
                    continue
                b_cap = effective_benefit_cap(b, card["type"])
                rem_b = max(0, b_cap - state["used_by_benefit"].get(bid, 0))
                actual = min(raw_d, rem_b) if is_unlimited_base_benefit(b) else min(raw_d, rem_b, state["remaining_total_cap_krw"])
                if actual == 0:
                    reason = "당월 할인 한도 소진"
                    continue
                if actual > best_disc:
                    best_disc = actual
                    best_b = b

        eff_rate = round((best_disc / amount_krw) * 100, 2) if amount_krw > 0 else 0.0
        rem_cap_after = state["remaining_total_cap_krw"] if (best_b and is_unlimited_base_benefit(best_b)) else max(0, state["remaining_total_cap_krw"] - best_disc)
        goal_rem = curr_perf["remaining_to_min_krw"] or curr_perf["remaining_to_next_goal_krw"]

        # 실적 방어 조언 생성
        if excl_reason:
            advice = f"'{excl_reason}' 항목이라 당월 실적 미인정"
        elif card["excludes_benefited_tx"] and best_disc > 0:
            advice = "할인 적용 시 '혜택받은 거래' 함정으로 당월 실적 미인정 주의"
        elif 0 < goal_rem <= PERF_DEFENSE_THRESHOLD_KRW:
            advice = f"당월 실적 목표까지 {goal_rem:,}원 남음 — 실적 방어 추천"
        elif goal_rem == 0:
            advice = "당월 목표 실적 달성 완료"
        else:
            advice = f"당월 실적 목표까지 {goal_rem:,}원 남음"

        prev_status = (
            f"충족 ({prev_rec:,}원)"
            if prev_perf["is_min_met"]
            else f"미충족 ({prev_rec:,}원 / {prev_perf['required_min_krw']:,}원)"
        )
        if prev_perf["benefited_tx_excluded_krw"] > 0:
            prev_status += f" [함정 제외 {prev_perf['benefited_tx_excluded_krw']:,}원]"

        rows.append({
            "card_id": cid,
            "card_name": card["name"],
            "issuer": card["issuer"],
            "card_type": card["type"],
            "image_url": card["image_url"],
            "expected_discount_krw": best_disc,
            "effective_rate_pct": eff_rate,
            "matched_benefit_title": best_b["title"] if best_b else reason,
            "reward_method": card["reward_schedule_method"],
            "prev_perf_status": prev_status,
            "remaining_benefit_cap_krw": rem_cap_after,
            "cap_is_estimated": state["cap_is_estimated"],
            "curr_month_remaining_to_goal_krw": goal_rem,
            "perf_fill_advice": advice,
        })

    rows.sort(key=lambda r: (r["expected_discount_krw"], r["effective_rate_pct"], -r["curr_month_remaining_to_goal_krw"]), reverse=True)
    defense_candidates = [
        r for r in rows
        if 0 < r["curr_month_remaining_to_goal_krw"] <= PERF_DEFENSE_THRESHOLD_KRW and "미인정" not in r["perf_fill_advice"]
    ]
    return {
        "payment": {"merchant_name": merchant_name, "category": category, "channel": channel, "amount_krw": amount_krw},
        "comparisons": rows,
        "best_discount_card": rows[0] if rows else None,
        "perf_defense_card": defense_candidates[0] if defense_candidates else None,
    }


def _group_txs_by_month(transactions: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    by_month: dict[str, list[dict[str, Any]]] = {}
    for tx in transactions:
        ym = tx.get("approved_date", "")[:7]
        if len(ym) == 7:
            by_month.setdefault(ym, []).append(tx)
    return dict(sorted(by_month.items()))


def _simulate_card_over_history(
    card: dict[str, Any],
    benefits: list[dict[str, Any]],
    by_month: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """전체 원시 거래 내역을 특정 카드 1장에 집중 사용했을 때의 월 평균 실효 혜택을 계산합니다."""
    months = list(by_month.keys())
    if not months:
        return {"monthly_spend_krw": 0, "monthly_benefit_krw": 0, "annual_net_benefit_krw": -card["annual_fee_domestic"], "picking_rate_pct": 0.0, "recognized_monthly_perf_krw": 0, "cap_is_estimated": True}

    monthly_benefits: list[int] = []
    monthly_perfs: list[int] = []
    monthly_spends: list[int] = []
    cap_estimated = False

    for ym in months:
        txs = by_month[ym]
        perf = calculate_card_performance(card, benefits, txs, ym, filter_by_card_id=False)
        sim = simulate_month_benefits(card, benefits, txs, perf["recognized_perf_krw"])
        monthly_benefits.append(sim["total_benefit_krw"])
        monthly_perfs.append(perf["recognized_perf_krw"])
        monthly_spends.append(perf["total_spend_krw"])
        cap_estimated = cap_estimated or sim["cap_is_estimated"]

    avg_spend = sum(monthly_spends) / len(months)
    avg_benefit = sum(monthly_benefits) / len(months)
    avg_perf = sum(monthly_perfs) / len(months)
    fee = card["annual_fee_domestic"]
    annual_net = int(round(avg_benefit * 12 - fee))
    picking_rate = round(((avg_benefit - fee / 12.0) / avg_spend) * 100.0, 2) if avg_spend > 0 else 0.0

    return {
        "monthly_spend_krw": int(round(avg_spend)),
        "monthly_benefit_krw": int(round(avg_benefit)),
        "annual_net_benefit_krw": annual_net,
        "picking_rate_pct": picking_rate,
        "recognized_monthly_perf_krw": int(round(avg_perf)),
        "cap_is_estimated": cap_estimated,
    }


def evaluate_current_portfolio(
    owned_card_ids: list[str],
    cards: dict[str, dict[str, Any]],
    benefits_map: dict[str, list[dict[str, Any]]],
    transactions: list[dict[str, Any]],
) -> dict[str, Any]:
    """현재 보유 카드 그대로 사용했을 때의 연간 순혜택(비교 기준선)을 계산합니다."""
    by_month = _group_txs_by_month(transactions)
    months = list(by_month.keys())
    if not months:
        return {"monthly_benefit_krw": 0, "annual_fee_total_krw": 0, "annual_net_benefit_krw": 0}

    total_fee = sum(cards[cid]["annual_fee_domestic"] for cid in owned_card_ids if cid in cards)
    monthly_totals: list[int] = []
    for idx, ym in enumerate(months):
        prev_ym = months[idx - 1] if idx > 0 else ym
        m_sum = 0
        for cid in owned_card_ids:
            card = cards.get(cid)
            if not card:
                continue
            benefits = benefits_map.get(cid, [])
            prev_perf = calculate_card_performance(card, benefits, transactions, prev_ym)
            curr_txs = [tx for tx in by_month[ym] if tx.get("card_id") == cid]
            sim = simulate_month_benefits(card, benefits, curr_txs, prev_perf["recognized_perf_krw"])
            m_sum += sim["total_benefit_krw"]
        monthly_totals.append(m_sum)

    avg_b = sum(monthly_totals) / len(months)
    return {
        "monthly_benefit_krw": int(round(avg_b)),
        "annual_fee_total_krw": total_fee,
        "annual_net_benefit_krw": int(round(avg_b * 12 - total_fee)),
    }


def evaluate_single_cards(
    cards: dict[str, dict[str, Any]],
    benefits_map: dict[str, list[dict[str, Any]]],
    transactions: list[dict[str, Any]],
    top_n: int = 10,
    card_type_filter: str | None = None,
) -> list[dict[str, Any]]:
    """전체 카탈로그를 대상으로 연회비 차감 연간 순혜택 원카드 TOP N을 산출합니다."""
    by_month = _group_txs_by_month(transactions)
    results: list[dict[str, Any]] = []
    for cid, card in cards.items():
        if card_type_filter and card["type"] != card_type_filter:
            continue
        metrics = _simulate_card_over_history(card, benefits_map.get(cid, []), by_month)
        results.append({
            "card_id": cid,
            "issuer": card["issuer"],
            "name": card["name"],
            "type": card["type"],
            "image_url": card["image_url"],
            "source_url": card["source_url"],
            "annual_fee_domestic": card["annual_fee_domestic"],
            "performance_min_krw": card["performance_min_krw"],
            "excludes_benefited_tx": card["excludes_benefited_tx"],
            "caveats": card["caveats"],
            **metrics,
        })

    results.sort(key=lambda r: (r["annual_net_benefit_krw"], r["picking_rate_pct"]), reverse=True)
    return results[:top_n]


def _allocate_month_two_cards(
    month_txs: list[dict[str, Any]],
    card_a: dict[str, Any],
    benefits_a: list[dict[str, Any]],
    card_b: dict[str, Any],
    benefits_b: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """거래를 혜택률이 높은 카드에 우선 배정하고 최소 전월실적 미충족 시 일반 거래부터 보정 배분합니다."""
    txs_a: list[dict[str, Any]] = []
    txs_b: list[dict[str, Any]] = []

    def score(tx: dict[str, Any], card: dict[str, Any], benefits: list[dict[str, Any]]) -> int:
        if int(tx.get("amount_krw", 0)) <= 0:
            return 0
        _, d = find_best_matching_benefit(tx, card, benefits, recognized_perf_krw=None)
        return d

    for tx in month_txs:
        da = score(tx, card_a, benefits_a)
        db = score(tx, card_b, benefits_b)
        if da > db:
            txs_a.append(tx)
        elif db > da:
            txs_b.append(tx)
        else:
            if sum(t["amount_krw"] for t in txs_a) < card_a["performance_min_krw"]:
                txs_a.append(tx)
            else:
                txs_b.append(tx)

    # 최소 실적 미충족 보정 (src_perf 1회 계산 후 증분 차감으로 반복 재계산 제거)
    ym = month_txs[0]["approved_date"][:7] if month_txs else "2026-11"
    for src_list, dst_list, src_c, src_b, dst_c, dst_b in [
        (txs_b, txs_a, card_b, benefits_b, card_a, benefits_a),
        (txs_a, txs_b, card_a, benefits_a, card_b, benefits_b),
    ]:
        dst_perf = calculate_card_performance(dst_c, dst_b, dst_list, ym, filter_by_card_id=False)["recognized_perf_krw"]
        if dst_perf >= dst_c["performance_min_krw"]:
            continue
        src_perf = calculate_card_performance(src_c, src_b, src_list, ym, filter_by_card_id=False)["recognized_perf_krw"]
        movable = []
        for tx in list(src_list):
            if get_tx_exclusion_reason(tx, dst_c):
                continue
            if dst_c["excludes_benefited_tx"] and score(tx, dst_c, dst_b) > 0:
                continue
            s_disc = score(tx, src_c, src_b)
            loss = s_disc - score(tx, dst_c, dst_b)
            counts_in_src = not get_tx_exclusion_reason(tx, src_c) and not (src_c["excludes_benefited_tx"] and s_disc > 0)
            movable.append((loss, counts_in_src, tx))
        movable.sort(key=lambda item: item[0])
        for _, counts_in_src, tx in movable:
            amt = int(tx["amount_krw"])
            if counts_in_src and (src_perf - amt) < src_c["performance_min_krw"]:
                continue
            src_list.remove(tx)
            dst_list.append(tx)
            if counts_in_src:
                src_perf -= amt
            dst_perf += amt
            if dst_perf >= dst_c["performance_min_krw"]:
                break

    return txs_a, txs_b


def evaluate_two_card_synergy(
    owned_card_ids: list[str],
    cards: dict[str, dict[str, Any]],
    benefits_map: dict[str, list[dict[str, Any]]],
    transactions: list[dict[str, Any]],
    top_n: int = 5,
    best_single_net: int | None = None,
) -> list[dict[str, Any]]:
    """기존 보유 카드 1장 유지 + 신규 1장 추가 투카드 시너지 TOP N을 분석합니다."""
    by_month = _group_txs_by_month(transactions)
    months = list(by_month.keys())
    if not months:
        return []

    owned_set = set(owned_card_ids)
    baseline = evaluate_current_portfolio(owned_card_ids, cards, benefits_map, transactions)
    if best_single_net is None:
        single_top = evaluate_single_cards(cards, benefits_map, transactions, top_n=1)
        best_single_net = single_top[0]["annual_net_benefit_krw"] if single_top else 0

    results: list[dict[str, Any]] = []
    for keep_id in owned_card_ids:
        keep_card = cards.get(keep_id)
        if not keep_card:
            continue
        keep_b = benefits_map.get(keep_id, [])

        for new_id, new_card in cards.items():
            if new_id in owned_set:
                continue
            new_b = benefits_map.get(new_id, [])

            m_benefits: list[int] = []
            keep_spends: list[int] = []
            new_spends: list[int] = []
            keep_cats: dict[str, int] = {}
            new_cats: dict[str, int] = {}

            for ym in months:
                txs_k, txs_n = _allocate_month_two_cards(by_month[ym], keep_card, keep_b, new_card, new_b)
                pk = calculate_card_performance(keep_card, keep_b, txs_k, ym, filter_by_card_id=False)
                pn = calculate_card_performance(new_card, new_b, txs_n, ym, filter_by_card_id=False)
                sk = simulate_month_benefits(keep_card, keep_b, txs_k, pk["recognized_perf_krw"])
                sn = simulate_month_benefits(new_card, new_b, txs_n, pn["recognized_perf_krw"])

                m_benefits.append(sk["total_benefit_krw"] + sn["total_benefit_krw"])
                keep_spends.append(pk["total_spend_krw"])
                new_spends.append(pn["total_spend_krw"])
                for tx in txs_k:
                    keep_cats[tx["category"]] = keep_cats.get(tx["category"], 0) + int(tx["amount_krw"])
                for tx in txs_n:
                    new_cats[tx["category"]] = new_cats.get(tx["category"], 0) + int(tx["amount_krw"])

            avg_b = sum(m_benefits) / len(months)
            total_fee = keep_card["annual_fee_domestic"] + new_card["annual_fee_domestic"]
            annual_net = int(round(avg_b * 12 - total_fee))
            top_keep_cats = [k for k, _ in sorted(keep_cats.items(), key=lambda x: x[1], reverse=True)[:3]]
            top_new_cats = [k for k, _ in sorted(new_cats.items(), key=lambda x: x[1], reverse=True)[:3]]

            results.append({
                "keep_card_id": keep_id,
                "keep_card_name": keep_card["name"],
                "new_card_id": new_id,
                "new_card_name": new_card["name"],
                "new_card_issuer": new_card["issuer"],
                "new_card_image_url": new_card["image_url"],
                "new_card_source_url": new_card["source_url"],
                "combined_monthly_benefit_krw": int(round(avg_b)),
                "combined_annual_fee_krw": total_fee,
                "annual_net_benefit_krw": annual_net,
                "gain_vs_current_krw": annual_net - baseline["annual_net_benefit_krw"],
                "gain_vs_best_single_krw": annual_net - best_single_net,
                "keep_monthly_spend_krw": int(round(sum(keep_spends) / len(months))),
                "new_monthly_spend_krw": int(round(sum(new_spends) / len(months))),
                "keep_focus_categories": top_keep_cats,
                "new_focus_categories": top_new_cats,
            })

    results.sort(key=lambda r: r["annual_net_benefit_krw"], reverse=True)
    return results[:top_n]
