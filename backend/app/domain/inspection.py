from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Literal

TaskStatus = Literal["queued", "running", "succeeded", "failed"]
RevenueDriver = Literal["orders", "average_order_value", "both", "insufficient_orders"]
DatasetFormat = Literal["daily_summary", "amazon_sales_traffic"]
SalesDriver = Literal["count", "average", "both", "insufficient_count"]


@dataclass(frozen=True)
class DailyPerformance:
    date: str
    revenue_cents: int
    orders: int | None
    refund_cents: int | None
    order_items: int | None = None


@dataclass(frozen=True)
class Dataset:
    id: str
    name: str
    source: Literal["sample", "csv"]
    days: tuple[DailyPerformance, ...]
    format: DatasetFormat = "daily_summary"


@dataclass(frozen=True)
class DatasetSummary:
    id: str
    name: str
    source: Literal["sample", "csv"]
    date_from: str
    date_to: str
    day_count: int
    format: DatasetFormat = "daily_summary"


@dataclass(frozen=True)
class Metrics:
    revenue_cents: int
    orders: int | None
    refund_cents: int | None
    refund_rate_bps: int | None
    order_items: int | None = None


@dataclass(frozen=True)
class RevenueDiagnosis:
    baseline_orders: int
    orders: int
    baseline_average_order_cents: int | None
    average_order_cents: int | None
    order_count_effect_cents: int | None
    average_order_value_effect_cents: int | None
    driver: RevenueDriver


@dataclass(frozen=True)
class SalesBreakdown:
    baseline_count: int
    count: int
    baseline_average_cents: int | None
    average_cents: int | None
    count_effect_cents: int | None
    average_effect_cents: int | None
    driver: SalesDriver


@dataclass(frozen=True)
class Finding:
    date: str
    baseline_date: str
    revenue_cents: int
    baseline_cents: int
    diagnosis: RevenueDiagnosis | None = None
    order_item_diagnosis: SalesBreakdown | None = None


@dataclass(frozen=True)
class Report:
    dataset: DatasetSummary
    metrics: Metrics
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Task:
    id: str
    dataset_id: str
    dataset_name: str
    status: TaskStatus
    completed_steps: int
    created_at: str
    updated_at: str
    error: str | None


def describe(dataset: Dataset) -> DatasetSummary:
    return DatasetSummary(
        dataset.id,
        dataset.name,
        dataset.source,
        dataset.days[0].date,
        dataset.days[-1].date,
        len(dataset.days),
        dataset.format,
    )


def sum_observed(values: Iterable[int | None]) -> int | None:
    result = 0
    for value in values:
        if value is None:
            return None
        result += value
    return result


def total(days: tuple[DailyPerformance, ...]) -> Metrics:
    revenue = sum(day.revenue_cents for day in days)
    refunds = sum_observed(day.refund_cents for day in days)
    rate = (
        (refunds * 20_000 + revenue) // (2 * revenue) if revenue and refunds is not None else None
    )
    return Metrics(
        revenue,
        sum_observed(day.orders for day in days),
        refunds,
        rate,
        sum_observed(day.order_items for day in days),
    )


def sales_breakdown(
    previous_sales: int, sales: int, previous_count: int, count: int
) -> SalesBreakdown:
    before = Fraction(previous_sales, previous_count) if previous_count else None
    after = Fraction(sales, count) if count else None
    if before is None or after is None:
        return SalesBreakdown(
            previous_count,
            count,
            round(before) if before is not None else None,
            round(after) if after is not None else None,
            None,
            None,
            "insufficient_count",
        )

    count_delta = count - previous_count
    revenue_delta = sales - previous_sales
    # Split the interaction evenly so the path between the two dates does not affect attribution.
    count_effect = round(count_delta * (before + after) / 2)
    driver: SalesDriver = "average"
    if count_delta < 0:
        driver = "both" if after < before else "count"
    return SalesBreakdown(
        previous_count,
        count,
        round(before),
        round(after),
        count_effect,
        revenue_delta - count_effect,
        driver,
    )


ORDER_DRIVERS: dict[SalesDriver, RevenueDriver] = {
    "count": "orders",
    "average": "average_order_value",
    "both": "both",
    "insufficient_count": "insufficient_orders",
}


def diagnose_revenue_drop(baseline: DailyPerformance, day: DailyPerformance) -> RevenueDiagnosis:
    if baseline.orders is None or day.orders is None:
        raise ValueError("Order totals are required for an order-based diagnosis")
    evidence = sales_breakdown(
        baseline.revenue_cents, day.revenue_cents, baseline.orders, day.orders
    )
    return RevenueDiagnosis(
        evidence.baseline_count,
        evidence.count,
        evidence.baseline_average_cents,
        evidence.average_cents,
        evidence.count_effect_cents,
        evidence.average_effect_cents,
        ORDER_DRIVERS[evidence.driver],
    )


def revenue_finding(previous: DailyPerformance, day: DailyPerformance) -> Finding:
    if previous.order_items is not None and day.order_items is not None:
        return Finding(
            day.date,
            previous.date,
            day.revenue_cents,
            previous.revenue_cents,
            order_item_diagnosis=sales_breakdown(
                previous.revenue_cents, day.revenue_cents, previous.order_items, day.order_items
            ),
        )
    return Finding(
        day.date,
        previous.date,
        day.revenue_cents,
        previous.revenue_cents,
        diagnosis=diagnose_revenue_drop(previous, day),
    )


def revenue_drops(days: tuple[DailyPerformance, ...]) -> tuple[Finding, ...]:
    return tuple(
        revenue_finding(previous, day)
        for previous, day in zip(days, days[1:], strict=False)
        if (date.fromisoformat(day.date) - date.fromisoformat(previous.date)).days == 1
        and previous.revenue_cents > 0
        and day.revenue_cents * 5 <= previous.revenue_cents * 4
    )
