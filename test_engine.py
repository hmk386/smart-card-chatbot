"""engine.py 단위 테스트 (SSOT 정합성 · 합성 픽스처 계산 · 페르소나 A 동적 검증)."""

from __future__ import annotations

import io
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import chatbot
import engine


class TestCatalogAndPersonaIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cards, cls.benefits_map = engine.load_catalog()

    def test_knime_ssot_loaded_cleanly(self) -> None:
        self.assertEqual(len(self.cards), 100)
        for cid, card in self.cards.items():
            self.assertNotIn("&#40;", card["name"])
            self.assertTrue(card["source_url"].startswith("https://"))
            for b in self.benefits_map[cid]:
                self.assertNotRegex(b["title"], r"유의사항|안내|제외")
                self.assertLess(b["min_transaction_krw"], 100_000)

    def test_domestic_fee_and_invalid_csv_guard(self) -> None:
        # "국내 15,000원" 표기 파싱 회귀 검증
        self.assertEqual(self.cards["woori-102864"]["annual_fee_domestic"], 15_000)
        # 필수 컬럼 누락 CSV 업로드 시 ValueError 검증
        with self.assertRaises(ValueError):
            engine.load_catalog(io.StringIO("a,b\n1,2\n"), io.StringIO("x,y\n3,4\n"))
        with self.assertRaises(ValueError):
            engine.transactions_from_csv("foo,bar\n1,2\n")

    def test_persona_raw_schema_and_csv_roundtrip(self) -> None:
        p = engine.load_persona("A")
        all_cards, _ = engine.with_persona_cards(self.cards, self.benefits_map, p)
        self.assertEqual(len(p["owned_card_ids"]), 2)
        for cid in p["owned_card_ids"]:
            self.assertIn(cid, all_cards)
            self.assertIsInstance(all_cards[cid]["caveats"], list)
        csv_str = engine.transactions_to_csv(p["transactions"])
        restored = engine.transactions_from_csv(csv_str)
        self.assertEqual(len(restored), len(p["transactions"]))
        self.assertEqual(restored[0]["amount_krw"], p["transactions"][0]["amount_krw"])


class TestSyntheticEngineFormulas(unittest.TestCase):
    def setUp(self) -> None:
        self.trap_card = {
            "card_id": "syn-trap",
            "issuer": "테스트카드",
            "name": "함정 테스트 신용카드",
            "type": "credit",
            "image_url": "",
            "source_url": "https://example.com/trap",
            "annual_fee_domestic": 12_000,
            "annual_fee_overseas": 12_000,
            "performance_min_krw": 300_000,
            "performance_tiers": [],
            "performance_excluded": ["국세/지방세/공과금", "상품권 구매", "혜택받은 거래"],
            "excludes_benefited_tx": True,
            "monthly_cap_krw": 15_000,
            "monthly_cap_notes": "",
            "reward_schedule_method": "청구할인",
            "summary": "",
            "caveats": ["혜택받은 거래 실적 제외"],
            "extracted_at": "2026-11-29",
            "extraction_confidence": 1.0,
        }
        self.trap_benefits = [
            {
                "benefit_id": "syn-b1",
                "card_id": "syn-trap",
                "title": "카페 10% 할인",
                "category": "카페",
                "merchants": ["스타벅스"],
                "reward_type": "cashback_percent",
                "reward_value": 10.0,
                "min_transaction_krw": 5_000,
                "max_count_per_month": 2,
                "monthly_cap_krw": 5_000,
                "required_performance_min_krw": 300_000,
                "notes": "",
            },
            {
                "benefit_id": "syn-b2",
                "card_id": "syn-trap",
                "title": "주유 리터당 60원 할인",
                "category": "주유",
                "merchants": [],
                "reward_type": "discount_fixed_per_liter",
                "reward_value": 60.0,
                "min_transaction_krw": 0,
                "max_count_per_month": 0,
                "monthly_cap_krw": 10_000,
                "required_performance_min_krw": 300_000,
                "notes": "",
            },
        ]

    def test_rule_exclusion_and_benefited_tx_trap(self) -> None:
        txs = [
            {"tx_id": "1", "card_id": "syn-trap", "approved_date": "2026-10-05", "merchant_name": "서울도시가스 공과금", "channel": "online", "category": "공과금", "amount_krw": 50_000},
            {"tx_id": "2", "card_id": "syn-trap", "approved_date": "2026-10-06", "merchant_name": "컬쳐랜드 문화상품권", "channel": "online", "category": "기타", "amount_krw": 50_000},
            {"tx_id": "3", "card_id": "syn-trap", "approved_date": "2026-10-10", "merchant_name": "스타벅스 강남점", "channel": "offline", "category": "카페", "amount_krw": 100_000},
            {"tx_id": "4", "card_id": "syn-trap", "approved_date": "2026-10-15", "merchant_name": "일반 식당", "channel": "offline", "category": "외식", "amount_krw": 250_000},
        ]
        perf = engine.calculate_card_performance(self.trap_card, self.trap_benefits, txs, "2026-10")
        self.assertEqual(perf["total_spend_krw"], 450_000)
        self.assertEqual(perf["rule_excluded_krw"], 100_000)
        self.assertEqual(perf["benefited_tx_excluded_krw"], 100_000)
        self.assertEqual(perf["recognized_perf_krw"], 250_000)
        self.assertFalse(perf["is_min_met"])

    def test_caps_count_min_tx_and_fuel_liter_formula(self) -> None:
        txs = [
            # 건당 최소액 5천원 미달 -> 0원
            {"tx_id": "1", "card_id": "syn-trap", "approved_date": "2026-11-01", "merchant_name": "스타벅스", "channel": "offline", "category": "카페", "amount_krw": 4_000},
            # 1회차: 3,000원
            {"tx_id": "2", "card_id": "syn-trap", "approved_date": "2026-11-02", "merchant_name": "스타벅스", "channel": "offline", "category": "카페", "amount_krw": 30_000},
            # 2회차: 개별 한도 5,000원 잔여 2,000원만 적용
            {"tx_id": "3", "card_id": "syn-trap", "approved_date": "2026-11-03", "merchant_name": "스타벅스", "channel": "offline", "category": "카페", "amount_krw": 30_000},
            # 3회차: 월 2회 제한 초과 -> 0원
            {"tx_id": "4", "card_id": "syn-trap", "approved_date": "2026-11-04", "merchant_name": "스타벅스", "channel": "offline", "category": "카페", "amount_krw": 10_000},
            # 주유 82,500원 / 1,650원 = 50L * 60원 = 3,000원
            {"tx_id": "5", "card_id": "syn-trap", "approved_date": "2026-11-05", "merchant_name": "SK에너지", "channel": "offline", "category": "주유", "amount_krw": 82_500},
        ]
        # 실적 미충족(200,000) -> 혜택 0원
        sim_unmet = engine.simulate_month_benefits(self.trap_card, self.trap_benefits, txs, prev_recognized_perf_krw=200_000)
        self.assertEqual(sim_unmet["total_benefit_krw"], 0)

        # 실적 충족(350,000) -> 카페 5,000 + 주유 3,000 = 8,000원
        sim_met = engine.simulate_month_benefits(self.trap_card, self.trap_benefits, txs, prev_recognized_perf_krw=350_000)
        self.assertEqual(sim_met["total_benefit_krw"], 8_000)
        self.assertEqual(sim_met["remaining_total_cap_krw"], 7_000)

    def test_per_day_limit_word_boundary_and_excluded_benefit_allowed(self) -> None:
        # 1) 일 1회(per_day=1) 제한 검증: 같은 날 2번 결제하면 1회만 할인
        b_day = {**self.trap_benefits[0], "max_count_per_day": 1, "max_count_per_month": 5, "monthly_cap_krw": 10_000}
        same_day_txs = [
            {"tx_id": "d1", "card_id": "syn-trap", "approved_date": "2026-11-05", "merchant_name": "스타벅스", "channel": "offline", "category": "카페", "amount_krw": 10_000},
            {"tx_id": "d2", "card_id": "syn-trap", "approved_date": "2026-11-05", "merchant_name": "스타벅스", "channel": "offline", "category": "카페", "amount_krw": 10_000},
        ]
        sim_day = engine.simulate_month_benefits(self.trap_card, [b_day], same_day_txs, prev_recognized_perf_krw=350_000)
        self.assertEqual(sim_day["total_benefit_krw"], 1_000)

        # 2) 영문 짧은 토큰 단어 경계 검증: 'SKT'가 'KT' 전용 혜택에 오매칭되면 안 됨
        kt_benefit = {**self.trap_benefits[0], "category": "통신", "merchants": ["KT"]}
        skt_tx = {"tx_id": "s1", "card_id": "syn-trap", "approved_date": "2026-11-05", "merchant_name": "SKT 이동통신요금", "channel": "online", "category": "통신", "amount_krw": 50_000}
        kt_tx = {**skt_tx, "merchant_name": "KT 이동통신요금"}
        self.assertFalse(engine.matches_benefit(skt_tx, kt_benefit))
        self.assertTrue(engine.matches_benefit(kt_tx, kt_benefit))

        # 3) 실적 제외 항목(공과금)이라도 카드 자체 공과금 할인 혜택은 정상 적용
        util_benefit = {**self.trap_benefits[0], "category": "공과금", "merchants": [], "reward_value": 10.0, "max_count_per_month": 0}
        util_tx = {"tx_id": "u1", "card_id": "syn-trap", "approved_date": "2026-11-05", "merchant_name": "서울도시가스 공과금", "channel": "online", "category": "공과금", "amount_krw": 40_000}
        sim_util = engine.simulate_month_benefits(self.trap_card, [util_benefit], [util_tx], prev_recognized_perf_krw=350_000)
        self.assertEqual(sim_util["total_benefit_krw"], 4_000)


class TestPersonaEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog_cards, cls.catalog_benefits = engine.load_catalog()
        cls.pa = engine.load_persona("A")
        cls.cards, cls.benefits_map = engine.with_persona_cards(cls.catalog_cards, cls.catalog_benefits, cls.pa)

    def test_persona_a_cap_fill_80_and_20_percent(self) -> None:
        # 전가맹점 2% 카드(신한카드 Hi-Point Plan+): 2026-11 누적 20,000 / 25,000원 (80% 사용, 잔여 5,000원)
        all_card = self.cards["shinhan-POLE1N"]
        st_all = engine.calculate_remaining_caps(all_card, self.benefits_map["shinhan-POLE1N"], self.pa["transactions"], "2026-10", "2026-11")
        self.assertEqual(st_all["prev_perf"]["rule_excluded_krw"], 50_000)
        self.assertEqual(st_all["used_capped_krw"], 20_000)
        self.assertEqual(st_all["total_cap_krw"], 25_000)
        self.assertEqual(st_all["remaining_total_cap_krw"], 5_000)

        # 네이버페이 5% 카드(네이버 현대카드 Edition3): 2026-10 공과금 제외 후 42만 충족, 2026-11 누적 4,000 / 20,000원 (20% 사용, 잔여 16,000원)
        np_card = self.cards["hyundai-NVE3"]
        st_np = engine.calculate_remaining_caps(np_card, self.benefits_map["hyundai-NVE3"], self.pa["transactions"], "2026-10", "2026-11")
        self.assertEqual(st_np["prev_perf"]["rule_excluded_krw"], 30_000)
        self.assertEqual(st_np["prev_perf"]["recognized_perf_krw"], 420_000)
        self.assertTrue(st_np["prev_perf"]["is_min_met"])
        self.assertEqual(st_np["used_capped_krw"], 4_000)
        self.assertEqual(st_np["total_cap_krw"], 20_000)
        self.assertEqual(st_np["remaining_total_cap_krw"], 16_000)

    def test_payment_comparison_owned_only(self) -> None:
        # 1) 일반 가맹점 -> 전가맹점 2% 카드 추천
        res_cafe = engine.recommend_owned_cards_for_payment(
            self.pa["owned_card_ids"], self.cards, self.benefits_map, self.pa["transactions"],
            merchant_name="스타벅스 강원대점", category="카페", channel="offline", amount_krw=10_000,
        )
        self.assertEqual(len(res_cafe["comparisons"]), 2)
        self.assertEqual(res_cafe["best_discount_card"]["card_id"], "shinhan-POLE1N")
        self.assertEqual(res_cafe["best_discount_card"]["expected_discount_krw"], 200)
        self.assertEqual(res_cafe["best_discount_card"]["remaining_benefit_cap_krw"], 4_800)

        # 2) 일반 가맹점 고액 결제 -> 80% 소진 후 잔여 5,000원 한도 적용
        res_big = engine.recommend_owned_cards_for_payment(
            self.pa["owned_card_ids"], self.cards, self.benefits_map, self.pa["transactions"],
            merchant_name="신세계백화점", category="백화점", channel="offline", amount_krw=300_000,
        )
        self.assertEqual(res_big["best_discount_card"]["expected_discount_krw"], 5_000)
        self.assertEqual(res_big["best_discount_card"]["remaining_benefit_cap_krw"], 0)

        # 3) 네이버페이 결제 -> 네이버 현대카드 Edition3 (5%) 추천
        res_np = engine.recommend_owned_cards_for_payment(
            self.pa["owned_card_ids"], self.cards, self.benefits_map, self.pa["transactions"],
            merchant_name="네이버페이 스마트스토어", category="간편결제", channel="online", amount_krw=50_000,
        )
        self.assertEqual(res_np["best_discount_card"]["card_id"], "hyundai-NVE3")
        self.assertEqual(res_np["best_discount_card"]["expected_discount_krw"], 2_500)
        self.assertEqual(res_np["best_discount_card"]["remaining_benefit_cap_krw"], 13_500)

    def test_single_top10_and_two_card_synergy(self) -> None:
        top10 = engine.evaluate_single_cards(self.catalog_cards, self.catalog_benefits, self.pa["transactions"], top_n=10)
        self.assertEqual(len(top10), 10)
        nets = [r["annual_net_benefit_krw"] for r in top10]
        self.assertEqual(nets, sorted(nets, reverse=True))
        self.assertLess(top10[0]["annual_net_benefit_krw"], 700_000)

        synergy = engine.evaluate_two_card_synergy(self.pa["owned_card_ids"], self.cards, self.benefits_map, self.pa["transactions"], top_n=5)
        self.assertEqual(len(synergy), 5)
        self.assertTrue(all(s["new_card_id"] not in set(self.pa["owned_card_ids"]) for s in synergy))


class TestChatbotParsersAndFallback(unittest.TestCase):
    def test_online_url_domain_html_and_ssrf_guard(self) -> None:
        # 1) 주요 도메인 즉시 매핑 (차단 응답 시에도 도메인 분류 유지 + blocked 반환)
        blocked_resp = SimpleNamespace(status_code=403, headers={}, text="")
        with patch("chatbot.requests.get", return_value=blocked_resp):
            res_cp = chatbot.parse_online_url("https://www.coupang.com/vp/products/123")
        self.assertEqual(res_cp["merchant_name"], "쿠팡")
        self.assertEqual(res_cp["category"], "온라인쇼핑")
        self.assertEqual(res_cp["source"], "domain")
        self.assertEqual(res_cp["price_krw"], 0)
        self.assertEqual(res_cp["price_status"], "blocked")

        # 2) 미등록 도메인 HTML 크롤링 모킹
        mock_resp = SimpleNamespace(
            status_code=200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            encoding="utf-8",
            text="<html><head><title>강원 스페셜티 커피 로스터스</title></head><body><h1>원두 쇼핑</h1></body></html>",
        )
        with patch("chatbot.requests.get", return_value=mock_resp):
            res_html = chatbot.parse_online_url("https://kw-roasters.example.kr/item/1")
        self.assertEqual(res_html["category"], "카페")
        self.assertEqual(res_html["source"], "html")
        self.assertEqual(res_html["price_krw"], 0)
        self.assertEqual(res_html["price_status"], "not_found")

        # 3) 내부 IP / 비허용 스킴 SSRF 차단 + 302 내부 리다이렉트 차단 + 응답 close 보장
        for bad in ("http://127.0.0.1:8000/admin", "http://localhost/test", "http://0.0.0.0/admin", "file:///etc/passwd"):
            with self.assertRaises(ValueError):
                chatbot.parse_online_url(bad)
        redirect_resp = MagicMock(status_code=302, headers={"Location": "http://127.0.0.1:8501/secret"})
        with patch("chatbot.requests.get", return_value=redirect_resp):
            res_redir = chatbot.parse_online_url("https://redirect.example.kr/go")
        redirect_resp.close.assert_called_once()
        self.assertEqual(res_redir["source"], "fallback")
        self.assertEqual(res_redir["price_krw"], 0)
        self.assertEqual(res_redir["price_status"], "blocked")

    def test_parse_online_url_price_extraction_and_unavailable(self) -> None:
        # 1) DOMAIN_MAP 도메인에서도 meta product:price:amount 추출
        meta_html = (
            '<html><head><title>무선 이어폰 - 쿠팡</title>'
            '<meta property="product:price:amount" content="35,000.00"></head><body></body></html>'
        )
        meta_resp = SimpleNamespace(status_code=200, headers={"Content-Type": "text/html"}, encoding="utf-8", text=meta_html)
        with patch("chatbot.requests.get", return_value=meta_resp):
            res_meta = chatbot.parse_online_url("https://www.coupang.com/vp/products/100")
        self.assertEqual(res_meta["merchant_name"], "쿠팡")
        self.assertEqual(res_meta["source"], "domain")
        self.assertEqual(res_meta["price_krw"], 35_000)
        self.assertEqual(res_meta["price_status"], "html")

        # 2) DOMAIN_MAP 도메인에서 중첩 배열 JSON-LD offers.lowPrice 추출
        ld_html = (
            '<html><head><title>코튼 후드티 - 무신사</title>'
            '<script type="application/ld+json">'
            '[{"@type": "BreadcrumbList"}, {"@type": "Product", "offers": [{"@type": "AggregateOffer", "priceCurrency": "KRW", "lowPrice": "89000"}]}]'
            '</script></head><body></body></html>'
        )
        ld_resp = SimpleNamespace(status_code=200, headers={"Content-Type": "text/html"}, encoding="utf-8", text=ld_html)
        with patch("chatbot.requests.get", return_value=ld_resp):
            res_ld = chatbot.parse_online_url("https://www.musinsa.com/products/200")
        self.assertEqual(res_ld["merchant_name"], "무신사")
        self.assertEqual(res_ld["source"], "domain")
        self.assertEqual(res_ld["price_krw"], 89_000)
        self.assertEqual(res_ld["price_status"], "html")

        # 3) HTML 가격 미표기 시 Gemini JSON 추출 폴백(temperature=0.1) 및 비정상 범위 차단
        plain_html = "<html><head><title>특가 상품</title></head><body><p>오늘만 4만 2천원 특가</p></body></html>"
        plain_resp = SimpleNamespace(status_code=200, headers={"Content-Type": "text/html"}, encoding="utf-8", text=plain_html)
        fake_client = MagicMock()
        fake_client.models.generate_content.return_value = SimpleNamespace(text='{"price_krw": 42000}')
        with patch("chatbot.requests.get", return_value=plain_resp):
            res_gem = chatbot.parse_online_url("https://www.coupang.com/vp/products/300", client=fake_client)
        self.assertEqual(res_gem["price_krw"], 42_000)
        self.assertEqual(res_gem["price_status"], "gemini")
        self.assertEqual(fake_client.models.generate_content.call_args.kwargs["config"].temperature, 0.1)

        # 4) 비정상 가격(범위 밖) 및 빈/차단 응답 시 0원 + not_found/blocked
        bad_price_html = '<html><head><meta property="product:price:amount" content="50"></head><body></body></html>'
        bad_resp = SimpleNamespace(status_code=200, headers={"Content-Type": "text/html"}, encoding="utf-8", text=bad_price_html)
        with patch("chatbot.requests.get", return_value=bad_resp):
            res_nf = chatbot.parse_online_url("https://www.coupang.com/vp/products/400")
        self.assertEqual(res_nf["price_krw"], 0)
        self.assertEqual(res_nf["price_status"], "not_found")

        with patch("chatbot.requests.get", side_effect=RuntimeError("network blocked")):
            res_blk = chatbot.parse_online_url("https://www.coupang.com/vp/products/500")
        self.assertEqual(res_blk["price_krw"], 0)
        self.assertEqual(res_blk["price_status"], "blocked")

    def test_offline_input_and_clarification(self) -> None:
        # 업종 직접 선택
        r1 = chatbot.parse_offline_input(category="외식", merchant_name="효자동 돈까스")
        self.assertEqual(r1["category"], "외식")
        self.assertFalse(r1["needs_clarification"])

        # 업종 미선택 + 상호 키워드 자동 판별
        r2 = chatbot.parse_offline_input(category="", merchant_name="스타벅스 강원대점")
        self.assertEqual(r2["category"], "카페")
        self.assertFalse(r2["needs_clarification"])

        # 둘 다 모호하면 되묻기
        r3 = chatbot.parse_offline_input(category="", merchant_name="미확인상점")
        self.assertTrue(r3["needs_clarification"])

    def test_checkout_image_multimodal_mock_and_fallback(self) -> None:
        # Mock Gemini JSON 응답 (코드 펜스 + 쉼표 문자열 금액 포함)
        fake_client = MagicMock()
        fake_client.models.generate_content.return_value = SimpleNamespace(
            text='```json\n{"merchant_name": "무신사", "category": "온라인쇼핑", "amount_krw": "59,000원", "items_summary": "후드티 1건"}\n```'
        )
        res_ok = chatbot.parse_online_checkout_image(object(), client=fake_client, filename="pay.png")
        self.assertFalse(res_ok["fallback"])
        self.assertEqual(res_ok["merchant_name"], "무신사")
        self.assertEqual(res_ok["amount_krw"], 59_000)

        # 파일명 폴백: 금액 힌트는 읽되 날짜 스크린샷명은 0원으로 안전 처리
        res_fb = chatbot.parse_online_checkout_image(None, client=None, filename="coupang_42000.png")
        self.assertTrue(res_fb["fallback"])
        self.assertEqual(res_fb["category"], "온라인쇼핑")
        self.assertEqual(res_fb["amount_krw"], 42_000)

        res_date = chatbot.parse_online_checkout_image(None, client=None, filename="Screenshot_20261129_153022.png")
        self.assertEqual(res_date["amount_krw"], 0)

    def test_chat_intent_and_amount_parser(self) -> None:
        self.assertEqual(chatbot.extract_amount_krw("음식점 2만 5천원"), 25_000)
        self.assertEqual(chatbot.extract_amount_krw("배달 2만5000원"), 25_000)
        self.assertEqual(chatbot.extract_amount_krw("카페 1.5만원"), 15_000)
        self.assertEqual(
            chatbot.parse_online_url("https://smartstore.naver.com/shop/1", fetch_price=False)["merchant_name"],
            "네이버쇼핑(네이버페이)",
        )
        self.assertEqual(chatbot.parse_chat_intent("카드추천해줘")["intent"], "history_recommend")
        self.assertEqual(chatbot.parse_chat_intent("내 결제내역 분석해서 연회비 1만원 이하 카드 추천해줘")["intent"], "history_recommend")
        self.assertEqual(chatbot.parse_chat_intent("전월실적 30만원 채웠어?")["intent"], "performance_check")
        self.assertEqual(chatbot.parse_chat_intent("내 실적 알려줘")["intent"], "performance_check")
        self.assertEqual(chatbot.parse_chat_intent("마이데이터 보여줘")["intent"], "performance_check")
        self.assertEqual(chatbot.parse_chat_intent("www.coupang.com 3만원")["intent"], "payment_url")
        self.assertEqual(chatbot.parse_chat_intent("강원도 춘천시 효자동 123")["intent"], "payment_query")
        q = chatbot.parse_chat_intent("스타벅스 1만원 카드 추천")
        self.assertEqual(q["intent"], "payment_query")
        self.assertEqual(q["category"], "카페")
        self.assertEqual(q["amount_krw"], 10_000)

    def test_chatbot_demo_fallback_and_runtime_error_recovery(self) -> None:
        # 1) API 키 미입력 -> 데모 폴백 모드
        with patch.dict("os.environ", {"GOOGLE_API_KEY": "", "GEMINI_API_KEY": ""}, clear=False):
            bot = chatbot.SmartCardChatbot(api_key="")
        self.assertTrue(bot.is_demo_fallback)
        ans = bot.reply("스타벅스 1만원", engine_context="### 결제 전 비교\n노리 체크카드 525원")
        self.assertIn("데모 폴백 모드", ans)
        self.assertIn("노리 체크카드", ans)

        # 2) 일시적 예외(429) 시 해당 턴만 폴백하고 다음 정상 턴에서 자동 복구
        bot.is_demo_fallback = False
        bot.client = MagicMock()
        bot.client.models.generate_content.side_effect = [
            RuntimeError("429 RESOURCE_EXHAUSTED"),
            SimpleNamespace(text="정상 복구 응답"),
        ]
        recovered = bot.reply("추천해줘", engine_context="원카드 1위: 첵첵 체크카드")
        self.assertFalse(bot.is_demo_fallback)
        self.assertIn("첵첵 체크카드", recovered)
        self.assertEqual(bot.reply("다시 질문"), "정상 복구 응답")

        # 3) 스트리밍 중도 끊김 안내 검증
        def broken_stream(*_args, **_kwargs):
            yield SimpleNamespace(text="첫 문장")
            raise RuntimeError("stream interrupted")

        bot.client.models.generate_content_stream.side_effect = broken_stream
        streamed = "".join(bot.reply_stream("질문"))
        self.assertIn("첫 문장", streamed)
        self.assertIn("일시 오류", streamed)

    def test_chatbot_temperature_and_multiturn_history(self) -> None:
        fake_client = MagicMock()
        fake_client.models.generate_content.return_value = SimpleNamespace(text="원카드 1위는 테스트카드이며 연회비는 1만원입니다.")
        fake_client.models.generate_content_stream.return_value = iter([
            SimpleNamespace(text="방금 말씀드린 테스트카드의 "),
            SimpleNamespace(text="연회비는 1만원입니다."),
        ])

        with patch("chatbot._create_client", return_value=fake_client):
            bot = chatbot.SmartCardChatbot(api_key="fake-key")

        self.assertFalse(bot.is_demo_fallback)
        self.assertEqual(bot.temperature, 0.4)

        # 1) reply() -> temperature=0.4 및 히스토리 누적
        r1 = bot.reply("카드추천해줘", engine_context="원카드 1위: 테스트카드 (연회비 10,000원)")
        self.assertIn("테스트카드", r1)
        gen_kwargs = fake_client.models.generate_content.call_args.kwargs
        self.assertEqual(gen_kwargs["config"].temperature, 0.4)
        self.assertIn("smart-card-advisor", gen_kwargs["config"].system_instruction)
        self.assertEqual(len(bot.history), 2)
        self.assertIn("원카드 1위: 테스트카드", bot.history[0]["text"])

        # 2) record_turn()으로 직접 되묻기 턴 기록
        bot.record_turn("https://www.coupang.com/vp/products/999", "가격을 자동으로 가져오지 못했습니다. 금액을 입력해 주세요.")
        self.assertEqual(len(bot.history), 4)

        # 3) reply_stream() 후속 턴에 이전 4개 메시지 + 현재 턴이 모두 전달됨
        r3 = "".join(bot.reply_stream("방금 1위 카드 연회비 다시 말해줘"))
        self.assertEqual(r3, "방금 말씀드린 테스트카드의 연회비는 1만원입니다.")
        stream_kwargs = fake_client.models.generate_content_stream.call_args.kwargs
        self.assertEqual(stream_kwargs["config"].temperature, 0.4)
        sent_contents = stream_kwargs["contents"]
        self.assertEqual(len(sent_contents), 5)
        self.assertEqual([c.role for c in sent_contents], ["user", "model", "user", "model", "user"])
        self.assertIn("테스트카드", sent_contents[0].parts[0].text)
        self.assertIn("금액을 입력해 주세요", sent_contents[3].parts[0].text)
        self.assertEqual(sent_contents[4].parts[0].text, "방금 1위 카드 연회비 다시 말해줘")
        self.assertEqual(len(bot.history), 6)

        # 4) reset() 시 이력 초기화
        bot.reset()
        self.assertEqual(bot.history, [])

    def test_fallback_reply_has_no_example_prompts(self) -> None:
        self.assertIn("smart-card-advisor", chatbot.SYSTEM_INSTRUCTION)
        self.assertNotIn("슬기로운 카드생활", chatbot.SYSTEM_INSTRUCTION)
        with patch.dict("os.environ", {"GOOGLE_API_KEY": "", "GEMINI_API_KEY": ""}, clear=False):
            bot = chatbot.SmartCardChatbot(api_key="")
        fb_empty = bot._build_fallback_reply("안녕", "")
        fb_ctx = bot._build_fallback_reply("카드 추천", "### 엔진 계산 결과")
        for forbidden in ("스타벅스 1만원", "coupang.com", "내 실적 알려줘", "카드추천해줘", "마이데이터 보여줘", "- 결제 전 비교"):
            self.assertNotIn(forbidden, fb_empty)
            self.assertNotIn(forbidden, fb_ctx)


if __name__ == "__main__":
    unittest.main()
