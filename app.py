"""슬기로운 카드생활 (Smart Card Advisor) — 순수 챗봇 Streamlit 앱.

사이드바·탭 없이 오직 채팅 대화창과 입력창(이미지 첨부 포함)만으로 동작하며,
Gemini API 키는 프로젝트 루트의 .env(또는 환경변수)에서 자동 로드합니다.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import matplotlib
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st
from PIL import Image

import chatbot
import engine

matplotlib.use("Agg")
BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv() -> None:
    """추가 패키지 없이 .env 파일의 KEY=VALUE를 환경변수로 로드합니다."""
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def _configure_korean_font() -> None:
    preferred = ("NanumGothic", "Noto Sans CJK KR", "Malgun Gothic", "AppleGothic")
    available = {f.name for f in fm.fontManager.ttflist}
    for name in preferred:
        if name in available:
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False


@st.cache_data
def get_data() -> tuple[dict[str, Any], dict, dict, dict, dict]:
    catalog_cards, catalog_benefits = engine.load_catalog()
    persona = engine.load_persona("A")
    all_cards, all_benefits = engine.with_persona_cards(catalog_cards, catalog_benefits, persona)
    return persona, catalog_cards, catalog_benefits, all_cards, all_benefits


def _get_session_bot(api_key: str, model_name: str) -> chatbot.SmartCardChatbot:
    sig = (api_key, model_name)
    if st.session_state.get("_bot_sig") != sig or "_bot" not in st.session_state:
        st.session_state._bot = chatbot.SmartCardChatbot(api_key=api_key, model_name=model_name)
        st.session_state._bot_sig = sig
    return st.session_state._bot


def _show_card_image(url: str, caption: str = "", width: int = 130) -> None:
    if url and url.startswith("https://"):
        st.image(url, caption=caption, width=width)


def _render_payment_payload(payload: dict[str, Any]) -> None:
    best = payload.get("best_discount_card")
    if best:
        col1, col2 = st.columns([1, 3])
        with col1:
            _show_card_image(best.get("image_url", ""), best["card_name"])
        with col2:
            st.metric(
                label=f"추천 카드: {best['card_name']}",
                value=f"{best['expected_discount_krw']:,}원 할인",
                delta=f"실효 할인율 {best['effective_rate_pct']:.2f}%",
            )
    rows = payload.get("comparisons", [])
    if rows:
        df = pd.DataFrame([
            {
                "카드명": r["card_name"],
                "예상 할인(원)": r["expected_discount_krw"],
                "실효율(%)": r["effective_rate_pct"],
                "적용 혜택/사유": r["matched_benefit_title"],
                "전월실적": r["prev_perf_status"],
                "결제 후 잔여한도": f"{r['remaining_benefit_cap_krw']:,}원" + ("(추정)" if r["cap_is_estimated"] else ""),
                "실적 조언": r["perf_fill_advice"],
            }
            for r in rows
        ])
        st.dataframe(df, width="stretch", hide_index=True)


def _render_performance_payload(payload: dict[str, Any]) -> None:
    for item in payload["items"]:
        card = item["card"]
        prev_p = item["prev_perf"]
        curr_p = item["curr_perf"]
        col1, col2 = st.columns([1, 3])
        with col1:
            _show_card_image(card.get("image_url", ""), card["name"])
        with col2:
            st.markdown(f"**{card['issuer']} {card['name']}** (`{card['type']}`)")
            total_cap = max(item["total_cap_krw"], 1)
            used_cap = item["used_capped_krw"]
            cap_ratio = min(1.0, used_cap / total_cap)
            st.progress(cap_ratio, text=f"당월 할인한도 {used_cap:,} / {item['total_cap_krw']:,}원 ({cap_ratio * 100:.0f}% 사용 · 잔여 {item['remaining_total_cap_krw']:,}원)")
            st.caption(
                f"전월({prev_p['target_month']}) 총결제 {prev_p['total_spend_krw']:,}원 → "
                f"인정실적 **{prev_p['recognized_perf_krw']:,}원** / 필요 {prev_p['required_min_krw']:,}원 "
                f"(당월 인정 {curr_p['recognized_perf_krw']:,}원)"
            )
            if prev_p["benefited_tx_excluded_krw"] > 0:
                st.warning(
                    f"'혜택받은 거래' 실적 제외 함정 감지: {prev_p['benefited_tx_excluded_krw']:,}원 차감 "
                    f"(총 제외 {prev_p['total_excluded_krw']:,}원)"
                )
            elif prev_p["total_excluded_krw"] > 0:
                st.info(f"약관 실적 제외({', '.join(prev_p['excluded_breakdown'].keys())}): {prev_p['total_excluded_krw']:,}원")

    recent = payload.get("recent_transactions", [])
    if recent:
        with st.expander(f"최근 원시 결제 내역 보기 ({len(recent)}건)"):
            st.dataframe(pd.DataFrame(recent), width="stretch", hide_index=True)


def _render_history_payload(payload: dict[str, Any]) -> None:
    baseline = payload["baseline"]
    top10 = payload["single_top"]
    synergy = payload["two_top"]
    cat_spend = payload["category_monthly"]

    c1, c2, c3 = st.columns(3)
    c1.metric("현재 보유 연 순혜택", f"{baseline['annual_net_benefit_krw']:,}원")
    if top10:
        c2.metric("원카드 1위 연 순혜택", f"{top10[0]['annual_net_benefit_krw']:,}원", f"{top10[0]['picking_rate_pct']:.2f}%")
    if synergy:
        c3.metric("투카드 1위 연 순혜택", f"{synergy[0]['annual_net_benefit_krw']:,}원", f"원카드 대비 {synergy[0]['gain_vs_best_single_krw']:+,}원")

    if cat_spend:
        st.caption("카테고리별 월 평균 소비 (원)")
        st.bar_chart(pd.Series(cat_spend, name="월 평균 지출(원)"))

    if top10:
        st.markdown("#### 원카드 TOP 10 (연회비 차감 연간 순혜택)")
        cols = st.columns(min(3, len(top10)))
        for idx, card in enumerate(top10[:3]):
            with cols[idx]:
                _show_card_image(card.get("image_url", ""), f"{idx + 1}위 {card['name']}")
        df_top = pd.DataFrame([
            {
                "순위": i,
                "카드사": r["issuer"],
                "카드명": r["name"],
                "유형": r["type"],
                "월 혜택(원)": r["monthly_benefit_krw"],
                "연회비(원)": r["annual_fee_domestic"],
                "연간 순혜택(원)": r["annual_net_benefit_krw"],
                "피킹률(%)": r["picking_rate_pct"],
            }
            for i, r in enumerate(top10, 1)
        ])
        st.dataframe(df_top, width="stretch", hide_index=True)

        fig, ax = plt.subplots(figsize=(6.5, 3.2))
        labels = [f"{r['name'][:16]}" for r in reversed(top10[:5])]
        values = [r["annual_net_benefit_krw"] for r in reversed(top10[:5])]
        ax.barh(labels, values)
        ax.set_xlabel("연간 순혜택 (원)")
        ax.set_title("원카드 TOP 5 연간 순혜택 비교")
        fig.tight_layout()
        st.pyplot(fig)
        plt.close(fig)

    if synergy:
        st.markdown("#### 투카드 시너지 TOP 3 (기존 유지 + 신규 1장)")
        df_syn = pd.DataFrame([
            {
                "유지 카드": s["keep_card_name"],
                "신규 추천 카드": f"{s['new_card_issuer']} {s['new_card_name']}",
                "월 배분(유지/신규)": f"{s['keep_monthly_spend_krw']:,} / {s['new_monthly_spend_krw']:,}원",
                "합산 연 순혜택(원)": s["annual_net_benefit_krw"],
                "현재 대비(원)": f"{s['gain_vs_current_krw']:+,}",
                "원카드 대비(원)": f"{s['gain_vs_best_single_krw']:+,}",
            }
            for s in synergy[:3]
        ])
        st.dataframe(df_syn, width="stretch", hide_index=True)


def _render_payload(kind: str | None, payload: dict[str, Any] | None) -> None:
    if not kind or not payload:
        return
    if kind == "payment":
        _render_payment_payload(payload)
    elif kind == "performance":
        _render_performance_payload(payload)
    elif kind == "history":
        _render_history_payload(payload)


def _welcome_message(persona: dict[str, Any], cards: dict[str, dict[str, Any]]) -> dict[str, Any]:
    owned_names = [cards[cid]["name"] for cid in persona["owned_card_ids"] if cid in cards]
    owned_label = ", ".join(owned_names) if owned_names else ", ".join(persona["owned_card_ids"])
    return {
        "role": "assistant",
        "content": (
            f"안녕하세요! 현재 **{persona['name']}** 기준(보유 카드: `{owned_label}`)으로 연결되어 있습니다.\n"
            "- 결제 전 보유 카드 비교: `스타벅스 1만원`, `네이버페이 5만원`, `https://smartstore.naver.com 40000원`, `춘천 효자동 음식점 2만원` 또는 결제화면 캡처 첨부\n"
            "- 내 카드·실적·할인한도 조회: `내 실적 알려줘`, `마이데이터 보여줘`\n"
            "- 소비 내역 기반 카드 추천: `카드추천해줘`, `결제내역 분석해줘`"
        ),
        "kind": None,
        "payload": None,
    }


def _build_performance_bundle(persona: dict[str, Any], cards: dict, benefits_map: dict) -> tuple[str, dict[str, Any]]:
    ref_m = persona.get("reference_month", "2026-11")
    prev_m = engine.prev_month_of(ref_m)
    items = []
    for cid in persona["owned_card_ids"]:
        card = cards.get(cid)
        if not card:
            continue
        state = engine.calculate_remaining_caps(card, benefits_map.get(cid, []), persona["transactions"], prev_m, ref_m)
        items.append({"card": card, **state})
    ctx = chatbot.format_performance_context(persona["name"], items)
    recent = sorted(persona["transactions"], key=lambda x: x["approved_date"], reverse=True)[:15]
    return ctx, {"items": items, "recent_transactions": recent}


def _build_history_bundle(
    persona: dict[str, Any],
    catalog_cards: dict,
    catalog_benefits: dict,
    all_cards: dict,
    all_benefits: dict,
) -> tuple[str, dict[str, Any]]:
    txs = persona["transactions"]
    baseline = engine.evaluate_current_portfolio(persona["owned_card_ids"], all_cards, all_benefits, txs)
    top10 = engine.evaluate_single_cards(catalog_cards, catalog_benefits, txs, top_n=10)
    best_net = top10[0]["annual_net_benefit_krw"] if top10 else 0
    two_top = engine.evaluate_two_card_synergy(
        persona["owned_card_ids"], all_cards, all_benefits, txs, top_n=3, best_single_net=best_net
    )
    df = pd.DataFrame(txs)
    months = max(1, df["approved_date"].str.slice(0, 7).nunique()) if not df.empty else 1
    cat_monthly = (df.groupby("category")["amount_krw"].sum() / months).round().astype(int).sort_values(ascending=False).to_dict() if not df.empty else {}
    ctx = chatbot.format_history_context(persona["name"], baseline, top10, two_top)
    return ctx, {"baseline": baseline, "single_top": top10, "two_top": two_top, "category_monthly": cat_monthly}


def _handle_turn(
    user_text: str,
    uploaded_file: Any,
    bot: chatbot.SmartCardChatbot,
    persona: dict[str, Any],
    catalog_cards: dict,
    catalog_benefits: dict,
    all_cards: dict,
    all_benefits: dict,
) -> tuple[str, str | None, dict[str, Any] | None]:
    ref_m = persona.get("reference_month", "2026-11")

    # 1) 온라인 결제화면 캡처 이미지 첨부 처리
    if uploaded_file is not None:
        pil_img = Image.open(uploaded_file)
        parsed = chatbot.parse_online_checkout_image(
            pil_img,
            client=bot.client,
            model_name=bot.model_name,
            filename=getattr(uploaded_file, "name", ""),
        )
        amt = parsed["amount_krw"] or chatbot.extract_amount_krw(user_text) or 10_000
        res = engine.recommend_owned_cards_for_payment(
            persona["owned_card_ids"], all_cards, all_benefits, persona["transactions"],
            merchant_name=parsed["merchant_name"],
            category=parsed["category"],
            channel="online",
            amount_krw=amt,
            reference_month=ref_m,
        )
        ctx = f"({parsed['message']})\n\n" + chatbot.format_payment_context(res)
        return ctx, "payment", res

    # 2) 대화 초기화 명령
    if user_text.strip() in {"초기화", "대화 초기화", "리셋"}:
        bot.reset()
        st.session_state.messages = [_welcome_message(persona, all_cards)]
        st.rerun()

    intent = chatbot.parse_chat_intent(user_text)
    kind = intent["intent"]

    # 3) 결제 내역 분석 & 카드 추천 (기존 Tab 3 통합)
    if kind == "history_recommend":
        ctx, payload = _build_history_bundle(persona, catalog_cards, catalog_benefits, all_cards, all_benefits)
        return ctx, "history", payload

    # 4) 보유 카드 실적 · 할인한도 · 마이데이터 현황 (기존 Tab 2 통합)
    if kind == "performance_check":
        ctx, payload = _build_performance_bundle(persona, all_cards, all_benefits)
        return ctx, "performance", payload

    # 5) 온라인 URL 결제 전 보유 카드 추천
    if kind == "payment_url":
        try:
            parsed = chatbot.parse_online_url(intent["url"], client=bot.client, model_name=bot.model_name)
        except ValueError as exc:
            return str(exc), None, None
        amt = intent["amount_krw"] or 10_000
        amt_note = "" if intent["amount_krw"] else "\n*(금액이 없어 10,000원 기준으로 계산했습니다.)*"
        res = engine.recommend_owned_cards_for_payment(
            persona["owned_card_ids"], all_cards, all_benefits, persona["transactions"],
            merchant_name=parsed["merchant_name"],
            category=parsed["category"],
            channel="online",
            amount_krw=amt,
            reference_month=ref_m,
        )
        return chatbot.format_payment_context(res) + amt_note, "payment", res

    # 6) 오프라인 주소/상호/업종 결제 전 보유 카드 추천
    if kind == "payment_query":
        off = chatbot.parse_offline_input(category=intent["category"], merchant_name=intent["merchant_name"])
        if off["needs_clarification"]:
            return off["clarification_message"], None, None
        amt = intent["amount_krw"] or 10_000
        amt_note = "" if intent["amount_krw"] else "\n*(금액이 없어 10,000원 기준으로 계산했습니다.)*"
        res = engine.recommend_owned_cards_for_payment(
            persona["owned_card_ids"], all_cards, all_benefits, persona["transactions"],
            merchant_name=off["merchant_name"],
            category=off["category"],
            channel=intent["channel"],
            amount_krw=amt,
            reference_month=ref_m,
        )
        return chatbot.format_payment_context(res) + amt_note, "payment", res

    # 7) 일반 질문 (보유 카드 요약 컨텍스트 제공)
    ctx, _ = _build_performance_bundle(persona, all_cards, all_benefits)
    return ctx, None, None


def main() -> None:
    st.set_page_config(page_title="슬기로운 카드생활", page_icon="💳", layout="centered")
    _load_dotenv()
    _configure_korean_font()

    persona, catalog_cards, catalog_benefits, all_cards, all_benefits = get_data()
    api_key = chatbot._resolve_api_key()
    bot = _get_session_bot(api_key, chatbot.DEFAULT_MODEL)
    if "messages" not in st.session_state:
        st.session_state.messages = [_welcome_message(persona, all_cards)]

    mode_label = "데모 폴백 모드 (.env API 키 미설정)" if bot.is_demo_fallback else f"Gemini ({bot.model_name})"
    st.title("슬기로운 카드생활")
    st.caption(f"{persona['name']} · {mode_label}")

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            _render_payload(msg.get("kind"), msg.get("payload"))
            st.markdown(msg["content"])

    prompt = st.chat_input(
        "결제처(주소·상호·URL + 금액), '카드추천해줘', '내 실적 알려줘'를 입력하세요",
        accept_file=True,
        file_type=["png", "jpg", "jpeg", "webp"],
    )
    if not prompt:
        return

    user_text = (prompt.text or "").strip() if hasattr(prompt, "text") else str(prompt).strip()
    files = list(prompt.files) if hasattr(prompt, "files") and prompt.files else []
    uploaded = files[0] if files else None
    display_user = user_text or (f"[결제화면 캡처 첨부: {uploaded.name}]" if uploaded else "")

    st.session_state.messages.append({"role": "user", "content": display_user, "kind": None, "payload": None})
    with st.chat_message("user"):
        if uploaded is not None:
            st.image(uploaded, width=220)
        if user_text:
            st.markdown(user_text)

    ctx, kind, payload = _handle_turn(
        user_text, uploaded, bot, persona, catalog_cards, catalog_benefits, all_cards, all_benefits
    )
    direct_only = kind is None and ctx.startswith(("허용되지 않은", "오프라인 업종을"))

    with st.chat_message("assistant"):
        _render_payload(kind, payload)
        if direct_only:
            reply_text = ctx
            st.markdown(reply_text)
        else:
            reply_text = str(st.write_stream(bot.reply_stream(display_user, engine_context=ctx)) or "")

    st.session_state.messages.append(
        {"role": "assistant", "content": reply_text, "kind": kind, "payload": payload}
    )


if __name__ == "__main__":
    main()
