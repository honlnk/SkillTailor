import copy
import unittest
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal, localcontext

from app.modules.models.usage_billing import normalize_usage, PriceSnapshot, calculate_cost, summarize


def usage(raw, final=True):
    return normalize_usage(raw, protocol="deepseek_chat", final=final)


def price(**kwargs):
    values = dict(snapshot_id="synthetic-v1", currency="USD", unit_tokens=1000,
                  input_mode="uniform", input_price=Decimal("2"), output_price=Decimal("4"))
    values.update(kwargs)
    return PriceSnapshot(**values)


class UsageBillingTests(unittest.TestCase):
    def test_uniform_and_derived_total(self):
        raw = {"prompt_tokens": 1000, "completion_tokens": 500}
        original = copy.deepcopy(raw)
        u = usage(raw)
        c = calculate_cost(u, price())
        self.assertEqual(raw, original)
        self.assertTrue(u.complete)
        self.assertEqual(u.total_tokens, 1500)
        self.assertIn(("total", "derived:prompt_tokens+completion_tokens"), u.sources)
        self.assertEqual(c.final_amount.decimal(), "4")
        self.assertEqual(c, calculate_cost(usage(raw), price()))

    def test_cache_split_not_double_counted(self):
        raw = {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500,
               "prompt_cache_hit_tokens": 600, "prompt_cache_miss_tokens": 400,
               "prompt_tokens_details": {"cached_tokens": 600},
               "completion_tokens_details": {"reasoning_tokens": 200}}
        p = price(input_mode="cache_split", cache_hit_price=Decimal("1"), cache_miss_price=Decimal("3"))
        self.assertEqual(calculate_cost(usage(raw), p).final_amount.decimal(), "3.8")
        raw["prompt_cache_hit_tokens"] = 601
        c = calculate_cost(usage(raw), p)
        self.assertIn("cache_alias_conflict", c.issues)
        self.assertIsNone(c.known_amount)

    def test_cache_mismatch_and_detail_validation(self):
        for raw, issue in [({"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 5}, "total_mismatch"),
                           ({"prompt_tokens": 3, "completion_tokens": 1, "prompt_cache_hit_tokens": 2, "prompt_cache_miss_tokens": 2}, "cache_mismatch"),
                           ({"prompt_tokens": 3, "completion_tokens": 1, "completion_tokens_details": {"reasoning_tokens": 2}}, "reasoning_mismatch")]:
            c = calculate_cost(usage(raw), price())
            self.assertIn(issue, c.issues)
            self.assertIsNone(c.final_amount)
            self.assertIsNone(c.known_amount)

    def test_total_below_known_component_is_contradiction(self):
        """F5/问题 4：总数小于任一已知分项 = 字段足以推出的确定矛盾——
        整条用量的已知金额与最终金额都为未知，保留明确问题码。"""
        cases = [
            {"prompt_tokens": 200, "total_tokens": 50},           # total < 输入
            {"completion_tokens": 100, "total_tokens": 99},       # total < 输出
            {"prompt_tokens": 1000, "prompt_cache_hit_tokens": 600,
             "total_tokens": 500},                                # total < 缓存命中
            {"prompt_tokens": 1000, "prompt_cache_miss_tokens": 700,
             "total_tokens": 600},                                # total < 缓存未命中
        ]
        for raw in cases:
            with self.subTest(raw=raw):
                u = usage(raw)
                self.assertIn("total_mismatch", u.issues)
                self.assertFalse(u.complete)
                c = calculate_cost(u, price())
                self.assertIsNone(c.final_amount)
                self.assertIsNone(c.known_amount)

    def test_known_output_plus_reasoning_above_total_is_contradiction(self):
        u = usage({"completion_tokens": 100, "total_tokens": 150,
                   "completion_tokens_details": {"reasoning_tokens": 60}})
        self.assertIn("input_missing", u.issues)
        self.assertIn("total_mismatch", u.issues)
        c = calculate_cost(u, price())
        self.assertIsNone(c.final_amount)
        self.assertIsNone(c.known_amount)

    def test_other_determinate_known_combinations_above_total(self):
        cases = [
            {"prompt_tokens": 100, "total_tokens": 150,
             "completion_tokens_details": {"reasoning_tokens": 60}},
            {"prompt_tokens": 80, "completion_tokens": 60,
             "completion_tokens_details": {"reasoning_tokens": 20},
             "total_tokens": 150},
            {"prompt_cache_hit_tokens": 80, "prompt_cache_miss_tokens": 80,
             "total_tokens": 150},
        ]
        for raw in cases:
            with self.subTest(raw=raw):
                c = calculate_cost(usage(raw), price())
                self.assertIn("total_mismatch", c.issues)
                self.assertIsNone(c.final_amount)
                self.assertIsNone(c.known_amount)

    def test_missing_total_with_other_known_fields_keeps_partial_amount(self):
        c = calculate_cost(usage({"prompt_tokens": 100, "completion_tokens": 50}), price())
        self.assertEqual(c.final_amount.decimal(), "0.4")
        c = calculate_cost(usage({"completion_tokens": 50}), price())
        self.assertIsNone(c.final_amount)
        self.assertEqual(c.known_amount.decimal(), "0.2")

    def test_summary_partial_and_contradictory_amounts(self):
        partial = calculate_cost(usage({"prompt_tokens": 100, "completion_tokens": 50}), price())
        contradictory = calculate_cost(usage({
            "completion_tokens": 100, "total_tokens": 150,
            "completion_tokens_details": {"reasoning_tokens": 60},
        }), price())
        grouped = summarize([partial, contradictory])[0]
        self.assertEqual(grouped.known_total.decimal(), "0.4")
        self.assertIsNone(grouped.final_total)
        self.assertEqual(grouped.incomplete_count, 1)

    def test_total_below_reasoning_without_output_is_contradiction(self):
        # 输出缺失但 reasoning 已知：total < reasoning 同样是确定矛盾
        u = usage({"total_tokens": 50,
                   "completion_tokens_details": {"reasoning_tokens": 80}})
        self.assertIn("total_mismatch", u.issues)
        c = calculate_cost(u, price())
        self.assertIsNone(c.final_amount)
        self.assertIsNone(c.known_amount)

    def test_total_below_hit_plus_miss_without_input_is_contradiction(self):
        # 输入缺失但 hit+miss 已足以推出 input=hit+miss > total 的确定矛盾
        u = usage({"prompt_cache_hit_tokens": 600, "prompt_cache_miss_tokens": 500,
                   "total_tokens": 1000})
        self.assertIn("total_mismatch", u.issues)
        c = calculate_cost(u, price())
        self.assertIsNone(c.final_amount)
        self.assertIsNone(c.known_amount)

    def test_missing_fields_without_contradiction_keep_partial_known(self):
        """F5/问题 4 反向保护：仅缺字段但没有矛盾时仍允许已观测部分，不一概清零。"""
        c = calculate_cost(usage({"prompt_tokens": 200}, final=False), price())
        self.assertIsNone(c.final_amount)
        self.assertEqual(c.known_amount.decimal(), "0.4")
        self.assertNotIn("total_mismatch", c.issues)

    def test_summary_all_unknown_is_not_zero(self):
        """F5/问题 5（内核不变式）：全未知汇总的 known_total 是未知（None），不是确定的零。"""
        unknown = calculate_cost(usage(None), price())
        self.assertIsNone(unknown.known_amount)
        grouped = summarize([unknown, unknown])
        self.assertIsNone(grouped[0].known_total)
        self.assertIsNone(grouped[0].final_total)
        self.assertEqual(grouped[0].count, 2)
        self.assertEqual(grouped[0].incomplete_count, 2)

    def test_summary_mixed_real_zero_and_unknown_keeps_observed_zero(self):
        """F5/问题 5：真实观测零 + 未知混合——已观测可计部分是 0（保持零），最终金额待确定。"""
        zero = calculate_cost(usage({"prompt_tokens": 0, "completion_tokens": 0}), price())
        self.assertEqual(zero.final_amount.decimal(), "0")
        unknown = calculate_cost(usage(None), price())
        grouped = summarize([zero, unknown])
        self.assertEqual(grouped[0].known_total.decimal(), "0")
        self.assertIsNone(grouped[0].final_total)

    def test_missing_and_nonfinal_are_not_zero(self):
        self.assertIsNone(calculate_cost(usage(None), price()).known_amount)
        c = calculate_cost(usage({"prompt_tokens": 1000}, final=False), price())
        self.assertIsNone(c.final_amount)
        self.assertEqual(c.known_amount.decimal(), "2")
        self.assertIn("usage_not_final", c.issues)
        c = calculate_cost(usage({"prompt_tokens": 1000, "completion_tokens": 500}), price(input_mode="cache_split"))
        self.assertEqual(c.known_amount.decimal(), "2")
        self.assertIn("cache_classification_missing", c.issues)

    def test_zero_and_missing_prices(self):
        u = usage({"prompt_tokens": 0, "completion_tokens": 0})
        self.assertEqual(calculate_cost(u, price()).final_amount.decimal(), "0")
        u = usage({"prompt_tokens": 10, "completion_tokens": 7})
        self.assertEqual(calculate_cost(u, price(input_price=Decimal(0), output_price=Decimal(0))).final_amount.decimal(), "0")
        c = calculate_cost(u, price(input_price=None))
        self.assertIsNone(c.final_amount)
        self.assertEqual(c.known_amount.decimal(), "0.028")
        self.assertIn("input_price_missing", c.issues)

    def test_invalid_usage_values_and_structures(self):
        for invalid in [-1, True, "1", 1.0, float("nan"), float("inf"), Decimal("1"), [], {}]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                usage({"prompt_tokens": invalid})
        for invalid in [[], "bad", 2]:
            with self.assertRaises(ValueError):
                usage(invalid)
        with self.assertRaises(ValueError):
            usage({"prompt_tokens_details": []})
        with self.assertRaises(ValueError):
            normalize_usage({}, protocol="other", final=True)
        with self.assertRaises(ValueError):
            normalize_usage({}, protocol="deepseek_chat", final=1)

    def test_invalid_snapshots(self):
        for change in [dict(input_price=Decimal("-1")), dict(output_price=Decimal("NaN")),
                       dict(output_price=Decimal("Infinity")), dict(input_price=1.0), dict(input_price=True),
                       dict(unit_tokens=0), dict(unit_tokens=True), dict(unit_tokens=1.5),
                       dict(currency="usd"), dict(currency="US"), dict(currency="ZZZ"), dict(input_mode="auto"), dict(snapshot_id="")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                price(**change)

    def test_context_arbitrary_unit_and_tiny_amount(self):
        u = usage({"prompt_tokens": 1, "completion_tokens": 0})
        p = price(unit_tokens=3, input_price=Decimal("0.000000000000000000000000000001"))
        with localcontext() as ctx:
            ctx.prec = 2
            ctx.Emax = 9
            c = calculate_cost(u, p)
            rendered = c.final_amount.decimal()
        self.assertEqual((c.final_amount.numerator, c.final_amount.denominator), (1, 3 * 10**30))
        self.assertTrue(rendered.startswith("3.3333333333333333333333333333333333333333333333333E-31"))
        self.assertNotEqual(Decimal(rendered), 0)

    def test_snapshot_immutable_and_summary(self):
        p = price()
        u = usage({"prompt_tokens": 1000, "completion_tokens": 0})
        first = calculate_cost(u, p)
        with self.assertRaises(FrozenInstanceError):
            p.input_price = Decimal("9")
        later = calculate_cost(u, replace(p, snapshot_id="v2", input_price=Decimal("9")))
        pending = calculate_cost(usage({"prompt_tokens": 500}), p)
        eur = calculate_cost(u, price(currency="EUR"))
        grouped = summarize([first, later, pending, eur, first])
        self.assertEqual([g.currency for g in grouped], ["EUR", "USD"])
        self.assertEqual(grouped[0].final_total.decimal(), "2")
        self.assertEqual(grouped[1].known_total.decimal(), "14")
        self.assertIsNone(grouped[1].final_total)
        self.assertEqual((grouped[1].count, grouped[1].incomplete_count), (4, 1))
        self.assertEqual(first.final_amount.decimal(), "2")
        self.assertEqual(first.snapshot.snapshot_id, "synthetic-v1")

    def test_repeating_fraction_summary_without_early_rounding(self):
        u = usage({"prompt_tokens": 1, "completion_tokens": 0})
        c = calculate_cost(u, price(unit_tokens=3, input_price=Decimal("1")))
        self.assertEqual((c.final_amount.numerator, c.final_amount.denominator), (1, 3))
        total = summarize([c, c, c])[0].final_total
        self.assertEqual((total.numerator, total.denominator), (1, 1))
        self.assertEqual(total.decimal(), "1")

    def test_cache_alias_alone_and_nulls(self):
        u = usage({"prompt_tokens": 3, "completion_tokens": 2,
                   "prompt_tokens_details": {"cached_tokens": 1}, "prompt_cache_miss_tokens": 2,
                   "total_tokens": None})
        self.assertTrue(u.complete)
        self.assertEqual(u.cache_hit_tokens, 1)
        self.assertIn(("cache_hit", "prompt_tokens_details.cached_tokens"), u.sources)
        p = price(input_mode="cache_split", cache_hit_price=None, cache_miss_price=Decimal("3"))
        c = calculate_cost(u, p)
        self.assertIn("cache_hit_price_missing", c.issues)
        self.assertEqual(c.known_amount.decimal(), "0.014")


if __name__ == "__main__":
    unittest.main()
