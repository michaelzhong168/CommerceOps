from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Literal

TaskStatus = Literal["queued", "running", "succeeded", "failed"]
RevenueDriver = Literal["orders", "average_order_value", "both", "insufficient_orders"]


@dataclass(frozen=True)
class DailyPerformance:
    date: str
    revenue_cents: int
    orders: int
    refund_cents: int


@dataclass(frozen=True)
class Dataset:
    id: str
    name: str
    source: Literal["sample", "csv"]
    days: tuple[DailyPerformance, ...]


@dataclass(frozen=True)
class DatasetSummary:
    id: str
    name: str
    source: Literal["sample", "csv"]
    date_from: str
    date_to: str
    day_count: int


@dataclass(frozen=True)
class Metrics:
    revenue_cents: int
    orders: int
    refund_cents: int
    refund_rate_bps: int | None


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
class Finding:
    date: str
    baseline_date: str
    revenue_cents: int
    baseline_cents: int
    diagnosis: RevenueDiagnosis | None = None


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
    )


def total(days: tuple[DailyPerformance, ...]) -> Metrics:
    revenue = sum(day.revenue_cents for day in days)
    refunds = sum(day.refund_cents for day in days)
    rate = (refunds * 20_000 + revenue) // (2 * revenue) if revenue else None
    return Metrics(revenue, sum(day.orders for day in days), refunds, rate)


def diagnose_revenue_drop(baseline: DailyPerformance, day: DailyPerformance) -> RevenueDiagnosis:
    before = Fraction(baseline.revenue_cents, baseline.orders) if baseline.orders else None
    after = Fraction(day.revenue_cents, day.orders) if day.orders else None
    if before is None or after is None:
        return RevenueDiagnosis(
            baseline.orders,
            day.orders,
            round(before) if before is not None else None,
            round(after) if after is not None else None,
            None,
            None,
            "insufficient_orders",
        )

    orders_delta = day.orders - baseline.orders
    revenue_delta = day.revenue_cents - baseline.revenue_cents
    # Split the interaction evenly so the path between the two dates does not affect attribution.
    order_effect = round(orders_delta * (before + after) / 2)
    driver: RevenueDriver = "average_order_value"
    if orders_delta < 0:
        driver = "both" if after < before else "orders"
    return RevenueDiagnosis(
        baseline.orders,
        day.orders,
        round(before),
        round(after),
        order_effect,
        revenue_delta - order_effect,
        driver,
    )


def revenue_drops(days: tuple[DailyPerformance, ...]) -> tuple[Finding, ...]:
    return tuple(
        Finding(
            day.date,
            previous.date,
            day.revenue_cents,
            previous.revenue_cents,
            diagnose_revenue_drop(previous, day),
        )
        for previous, day in zip(days, days[1:], strict=False)
        if (date.fromisoformat(day.date) - date.fromisoformat(previous.date)).days == 1
        and previous.revenue_cents > 0
        and day.revenue_cents * 5 <= previous.revenue_cents * 4
    )
