"""engine.py 단위 테스트 (SSOT 정합성 · 합성 픽스처 계산 · 페르소나 A/B 동적 검증)."""

from __future__ import annotations

import io
import unittest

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
        for key in ("A", "B"):
            p = engine.load_persona(key)
            self.assertEqual(len(p["owned_card_ids"]), 2)
            for cid in p["owned_card_ids"]:
                self.assertIn(cid, self.cards)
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
        cls.cards, cls.benefits_map = engine.load_catalog()
        cls.pa = engine.load_persona("A")
        cls.pb = engine.load_persona("B")

    def test_persona_a_boundary_exclusion(self) -> None:
        kb = self.cards["kb-01664"]
        perf = engine.calculate_card_performance(kb, self.benefits_map["kb-01664"], self.pa["transactions"], "2026-10")
        self.assertEqual(perf["total_spend_krw"], 325_000)
        self.assertEqual(perf["rule_excluded_krw"], 50_000)
        self.assertEqual(perf["recognized_perf_krw"], 275_000)
        self.assertTrue(perf["is_min_met"])  # 20만 충족
        self.assertEqual(perf["next_tier_goal_krw"], 300_000)  # 30만 구간 경계 미달

    def test_persona_b_benefited_tx_trap_triggered(self) -> None:
        bc = self.cards["bc-103112-050"]
        perf = engine.calculate_card_performance(bc, self.benefits_map["bc-103112-050"], self.pb["transactions"], "2026-10")
        self.assertEqual(perf["total_spend_krw"], 455_000)
        self.assertGreater(perf["benefited_tx_excluded_krw"], 150_000)
        self.assertLess(perf["recognized_perf_krw"], 300_000)
        self.assertFalse(perf["is_min_met"])  # 총결제 > 30만이나 함정 제외로 미충족!

    def test_payment_comparison_owned_only(self) -> None:
        res = engine.recommend_owned_cards_for_payment(
            self.pa["owned_card_ids"], self.cards, self.benefits_map, self.pa["transactions"],
            merchant_name="스타벅스 강원대점", category="카페", channel="offline", amount_krw=10_000,
        )
        self.assertEqual(len(res["comparisons"]), 2)
        self.assertEqual({r["card_id"] for r in res["comparisons"]}, set(self.pa["owned_card_ids"]))
        self.assertEqual(res["best_discount_card"]["card_id"], "kb-01664")
        # 2026-11 누적 할인 9,475원 사용 -> 통합 한도 10,000원 중 잔여 525원만 정밀 적용됨
        self.assertEqual(res["best_discount_card"]["expected_discount_krw"], 525)
        self.assertEqual(res["best_discount_card"]["remaining_benefit_cap_krw"], 0)

    def test_single_top10_and_two_card_synergy(self) -> None:
        for p in (self.pa, self.pb):
            top10 = engine.evaluate_single_cards(self.cards, self.benefits_map, p["transactions"], top_n=10)
            self.assertEqual(len(top10), 10)
            nets = [r["annual_net_benefit_krw"] for r in top10]
            self.assertEqual(nets, sorted(nets, reverse=True))
            # 보수 한도 가드로 비현실적 과장(예: 연 100만원 초과) 방지 검증
            self.assertLess(top10[0]["annual_net_benefit_krw"], 700_000)

            synergy = engine.evaluate_two_card_synergy(p["owned_card_ids"], self.cards, self.benefits_map, p["transactions"], top_n=5)
            self.assertEqual(len(synergy), 5)
            self.assertTrue(all(s["new_card_id"] not in set(p["owned_card_ids"]) for s in synergy))


if __name__ == "__main__":
    unittest.main()
