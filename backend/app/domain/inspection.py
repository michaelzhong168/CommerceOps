from dataclasses import dataclass
from datetime import date
from typing import Literal

TaskStatus = Literal["queued", "running", "succeeded", "failed"]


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
class Finding:
    date: str
    baseline_date: str
    revenue_cents: int
    baseline_cents: int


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


def revenue_drops(days: tuple[DailyPerformance, ...]) -> tuple[Finding, ...]:
    return tuple(
        Finding(day.date, previous.date, day.revenue_cents, previous.revenue_cents)
        for previous, day in zip(days, days[1:], strict=False)
        if (date.fromisoformat(day.date) - date.fromisoformat(previous.date)).days == 1
        and previous.revenue_cents > 0
        and day.revenue_cents * 5 <= previous.revenue_cents * 4
    )
