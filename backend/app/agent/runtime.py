from collections.abc import Iterator
from typing import NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph

from app.domain.inspection import (
    Dataset,
    Finding,
    Metrics,
    Report,
    describe,
    revenue_drops,
    total,
)


class InspectionState(TypedDict):
    dataset: Dataset
    metrics: NotRequired[Metrics]
    findings: NotRequired[tuple[Finding, ...]]
    report: NotRequired[Report]


def validate(state: InspectionState) -> dict:
    days = state["dataset"].days
    if not days or any(a.date >= b.date for a, b in zip(days, days[1:], strict=False)):
        raise ValueError("Inspection requires sorted, unique business dates")
    return {}


def analyze(state: InspectionState) -> dict:
    days = state["dataset"].days
    return {"metrics": total(days), "findings": revenue_drops(days)}


def generate_report(state: InspectionState) -> dict:
    return {"report": Report(describe(state["dataset"]), state["metrics"], state["findings"])}


class LangGraphInspection:
    def __init__(self) -> None:
        graph = StateGraph(InspectionState)
        graph.add_node("validate", validate)
        graph.add_node("analyze", analyze)
        graph.add_node("report", generate_report)
        graph.add_edge(START, "validate")
        graph.add_edge("validate", "analyze")
        graph.add_edge("analyze", "report")
        graph.add_edge("report", END)
        self.graph = graph.compile()

    def run(self, dataset: Dataset) -> Iterator[int | Report]:
        for update in self.graph.stream({"dataset": dataset}, stream_mode="updates"):
            if "validate" in update:
                yield 1
            elif "analyze" in update:
                yield 2
            elif "report" in update:
                yield update["report"]["report"]
