"""计费持久化行构造与汇总的离线回归（不连接数据库）。"""

from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction

from app.modules.models.call_log import build_call_row, row_final_amount, row_known_amount, summarize_amounts
from app.modules.models.model_entry import (
    STATUS_CANCELLED,
    STATUS_SUCCEEDED,
    AttemptRecord,
    CallContext,
    PinnedModelConfig,
)
from app.modules.models.usage_billing import PriceSnapshot


def _row(usage, *, status=STATUS_SUCCEEDED):
    attempt = AttemptRecord(
        call_id="offline-call", attempt_no=1, status=status, usage=usage,
        started_at=datetime(2026, 11, 8, tzinfo=timezone.utc),
    )
    return build_call_row(
        attempt,
        context=CallContext(purpose="chat", user_id="offline-user"),
        pinned=PinnedModelConfig(
            provider_id="provider", provider_name="synthetic", revision_id="revision",
            revision_no=1, base_url="https://model.invalid.example", model="synthetic",
            timeout_ms=1000, max_retries=0, price_revision_id="price",
        ),
        price_snapshot=PriceSnapshot(
            snapshot_id="offline-price", currency="USD", unit_tokens=1000,
            input_mode="uniform", input_price=Decimal("2"), output_price=Decimal("4"),
        ),
    )


def test_contradictory_known_counts_persist_both_amounts_as_unknown():
    row = _row({"completion_tokens": 100, "total_tokens": 150,
                "completion_tokens_details": {"reasoning_tokens": 60}})
    assert "input_missing" in row.usage_issues
    assert "total_mismatch" in row.usage_issues
    assert row.input_tokens is None and row.output_tokens == 100 and row.total_tokens == 150
    assert row_final_amount(row) is None
    assert row_known_amount(row) is None


def test_real_zero_all_unknown_and_partial_rows_summarize_without_fake_zero():
    zero = _row({"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})
    unknown = _row(None, status=STATUS_CANCELLED)
    partial = _row({"completion_tokens": 50}, status=STATUS_CANCELLED)
    assert row_final_amount(zero) == Fraction(0)
    assert row_known_amount(zero) == Fraction(0)
    assert row_known_amount(unknown) is None
    assert row_known_amount(partial) == Fraction("0.2")
    assert row_final_amount(partial) is None

    assert summarize_amounts([unknown])["USD"] == {
        "count": 1, "incomplete": 1, "final": None, "known": None,
    }
    mixed = summarize_amounts([zero, unknown, partial])["USD"]
    assert mixed == {
        "count": 3, "incomplete": 2, "final": None, "known": Fraction("0.2"),
    }
    complete = summarize_amounts([zero])["USD"]
    assert complete == {
        "count": 1, "incomplete": 0, "final": Fraction(0), "known": Fraction(0),
    }
