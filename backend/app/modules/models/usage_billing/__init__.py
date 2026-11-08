"""Pure DeepSeek usage normalization and pricing; no I/O or third-party dependencies."""
from dataclasses import dataclass
from decimal import Decimal, Context, ROUND_HALF_EVEN, localcontext
from fractions import Fraction
from collections.abc import Mapping, Iterable

# Explicit supported currency codes; update deliberately when the product supports new codes.
CURRENCIES = frozenset("""AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD
BIF BMD BND BOB BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP
COU CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD
GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF
KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU
MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR
PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN
SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW
UZS VED VES VND VUV WST XAF XCD XCG XOF XPF YER ZAR ZMW ZWG""".split())


@dataclass(frozen=True)
class Usage:
    protocol: str
    final_reported: bool
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    cache_hit_tokens: int | None
    cache_miss_tokens: int | None
    reasoning_tokens: int | None
    complete: bool
    issues: tuple[str, ...]
    sources: tuple[tuple[str, str], ...]


def normalize_usage(raw: Mapping | None, *, protocol: str, final: bool) -> Usage:
    if protocol != "deepseek_chat":
        raise ValueError("unsupported protocol")
    if type(final) is not bool:
        raise ValueError("final must be bool")
    if raw is not None and not isinstance(raw, Mapping):
        raise ValueError("usage must be a mapping or None")
    data = {} if raw is None else raw
    issues = []
    sources = []
    if raw is None:
        issues.append("usage_missing")
    if not final:
        issues.append("usage_not_final")

    def token(obj, key, path):
        value = obj.get(key)
        if value is None:
            return None
        if type(value) is not int or value < 0:
            raise ValueError(f"invalid token count: {path}")
        return value

    def details(key):
        value = data.get(key)
        if value is None:
            return {}
        if not isinstance(value, Mapping):
            raise ValueError(f"invalid details: {key}")
        return value

    inp = token(data, "prompt_tokens", "prompt_tokens")
    out = token(data, "completion_tokens", "completion_tokens")
    total = token(data, "total_tokens", "total_tokens")
    hit = token(data, "prompt_cache_hit_tokens", "prompt_cache_hit_tokens")
    miss = token(data, "prompt_cache_miss_tokens", "prompt_cache_miss_tokens")
    alias = token(details("prompt_tokens_details"), "cached_tokens", "prompt_tokens_details.cached_tokens")
    reasoning = token(details("completion_tokens_details"), "reasoning_tokens", "completion_tokens_details.reasoning_tokens")
    for name, value, source in (("input", inp, "prompt_tokens"), ("output", out, "completion_tokens"), ("total", total, "total_tokens"), ("cache_miss", miss, "prompt_cache_miss_tokens"), ("reasoning", reasoning, "completion_tokens_details.reasoning_tokens")):
        if value is not None:
            sources.append((name, source))
    if hit is not None and alias is not None and hit != alias:
        issues.append("cache_alias_conflict")
        hit = None
    elif hit is not None:
        sources.append(("cache_hit", "prompt_cache_hit_tokens" + ("+prompt_tokens_details.cached_tokens" if alias is not None else "")))
    elif alias is not None:
        hit = alias
        sources.append(("cache_hit", "prompt_tokens_details.cached_tokens"))
    if inp is None:
        issues.append("input_missing")
    if out is None:
        issues.append("output_missing")
    if total is None and inp is not None and out is not None:
        total = inp + out
        sources.append(("total", "derived:prompt_tokens+completion_tokens"))
    elif total is None:
        issues.append("total_missing")
    elif inp is not None and out is not None and total != inp + out:
        issues.append("total_mismatch")
    # 输入与输出都已知时，total=inp+out 已由上式检查，reasoning 属于输出明细，
    # 不能再叠加一次。输入缺失时，out+reasoning 才提供独立的组合下界；输出缺失
    # 而输入已知时则检查 inp+reasoning。缓存分类同属输入，输入缺失时也构成下界。
    if total is not None and "total_mismatch" not in issues:
        component_lower_bound = 0
        if inp is None:
            component_lower_bound = sum(v for v in (out, reasoning) if v is not None)
        elif out is None:
            component_lower_bound = sum(v for v in (inp, reasoning) if v is not None)
        cache_lower_bound = hit + miss if inp is None and hit is not None and miss is not None else 0
        if total < max(component_lower_bound, cache_lower_bound):
            issues.append("total_mismatch")
    if inp is not None and ((hit is not None and hit > inp) or (miss is not None and miss > inp) or (hit is not None and miss is not None and hit + miss != inp)):
        issues.append("cache_mismatch")
    if reasoning is not None and out is not None and reasoning > out:
        issues.append("reasoning_mismatch")
    return Usage(protocol, final, inp, out, total, hit, miss, reasoning, not issues, tuple(issues), tuple(sources))


@dataclass(frozen=True)
class PriceSnapshot:
    snapshot_id: str
    currency: str
    unit_tokens: int
    input_mode: str  # uniform or cache_split
    input_price: Decimal | None
    output_price: Decimal | None
    cache_hit_price: Decimal | None = None
    cache_miss_price: Decimal | None = None

    def __post_init__(self):
        if not isinstance(self.snapshot_id, str) or not self.snapshot_id.strip():
            raise ValueError("snapshot_id must be nonempty")
        if not isinstance(self.currency, str) or self.currency not in CURRENCIES:
            raise ValueError("unsupported currency code")
        if type(self.unit_tokens) is not int or self.unit_tokens <= 0:
            raise ValueError("unit_tokens must be a positive integer")
        if self.input_mode not in ("uniform", "cache_split"):
            raise ValueError("invalid input_mode")
        for price in (self.input_price, self.output_price, self.cache_hit_price, self.cache_miss_price):
            if price is not None and (not isinstance(price, Decimal) or not price.is_finite() or price < 0):
                raise ValueError("prices must be finite nonnegative Decimal values or None")


@dataclass(frozen=True)
class Amount:
    """Exact rational amount; decimal() is a rounded presentation, not persistence."""
    numerator: int
    denominator: int

    @classmethod
    def from_fraction(cls, value: Fraction):
        return cls(value.numerator, value.denominator)

    def decimal(self) -> str:
        with localcontext(Context(prec=50, rounding=ROUND_HALF_EVEN, Emin=-999999999, Emax=999999999)):
            return str(Decimal(self.numerator) / Decimal(self.denominator))


@dataclass(frozen=True)
class Cost:
    snapshot: PriceSnapshot
    final_amount: Amount | None
    known_amount: Amount | None
    issues: tuple[str, ...]


def calculate_cost(usage: Usage, snapshot: PriceSnapshot) -> Cost:
    issues = list(usage.issues)
    known = Fraction(0)
    components = 0
    # Inconsistent counts invalidate the usage as a whole, including apparent partial amounts.
    if any(i in issues for i in ("total_mismatch", "cache_mismatch", "cache_alias_conflict", "reasoning_mismatch")):
        return Cost(snapshot, None, None, tuple(issues))

    def add(count, price, missing_count, missing_price):
        nonlocal known, components
        if count is None:
            issues.append(missing_count)
        elif price is None:
            issues.append(missing_price)
        else:
            known += count * Fraction(price) / snapshot.unit_tokens
            components += 1

    if snapshot.input_mode == "uniform":
        add(usage.input_tokens, snapshot.input_price, "input_for_pricing_missing", "input_price_missing")
    else:
        # A complete classification is mandatory; never infer one category from the total.
        if usage.input_tokens is None or usage.cache_hit_tokens is None or usage.cache_miss_tokens is None:
            issues.append("cache_classification_missing")
        else:
            add(usage.cache_hit_tokens, snapshot.cache_hit_price, "cache_hit_missing", "cache_hit_price_missing")
            add(usage.cache_miss_tokens, snapshot.cache_miss_price, "cache_miss_missing", "cache_miss_price_missing")
    add(usage.output_tokens, snapshot.output_price, "output_for_pricing_missing", "output_price_missing")
    amount = Amount.from_fraction(known) if components else None
    return Cost(snapshot, amount if not issues else None, amount, tuple(dict.fromkeys(issues)))


@dataclass(frozen=True)
class CurrencySummary:
    currency: str
    count: int
    incomplete_count: int
    final_total: Amount | None
    known_total: Amount | None
    entries: tuple[Cost, ...]


def summarize(costs: Iterable[Cost]) -> tuple[CurrencySummary, ...]:
    groups = {}
    for cost in costs:
        groups.setdefault(cost.snapshot.currency, []).append(cost)
    result = []
    for currency, entries in sorted(groups.items()):
        incomplete = sum(c.final_amount is None for c in entries)
        amounts = [c.known_amount for c in entries if c.known_amount is not None]
        known = Amount.from_fraction(sum((Fraction(a.numerator, a.denominator) for a in amounts), Fraction())) if amounts else None
        result.append(CurrencySummary(currency, len(entries), incomplete, known if not incomplete else None, known, tuple(entries)))
    return tuple(result)
