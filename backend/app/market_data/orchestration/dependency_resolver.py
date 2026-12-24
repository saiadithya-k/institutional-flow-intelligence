"""Topological dependency resolver with cycle and missing-dependency detection."""

from collections import deque

from app.market_data.orchestration.enums import PipelineStageName
from app.market_data.orchestration.schemas import PipelineDefinition, StageDefinition


def resolve_execution_order(definition: PipelineDefinition) -> list[StageDefinition]:
    """Return stages in topological order; raise ValueError on cycles or missing deps."""
    by_name: dict[PipelineStageName, StageDefinition] = {}
    for st in definition.stages:
        if st.stage_name in by_name:
            raise ValueError(f"Duplicate stage definition: {st.stage_name.value}")
        by_name[st.stage_name] = st

    in_degree: dict[PipelineStageName, int] = {name: 0 for name in by_name}
    dependents: dict[PipelineStageName, list[PipelineStageName]] = {name: [] for name in by_name}

    for st in definition.stages:
        for dep in st.depends_on:
            if dep not in by_name:
                raise ValueError(
                    f"Stage '{st.stage_name.value}' depends on unknown stage '{dep.value}'."
                )
            in_degree[st.stage_name] += 1
            dependents[dep].append(st.stage_name)

    queue: deque[PipelineStageName] = deque(
        [name for name, deg in in_degree.items() if deg == 0]
    )
    ordered: list[StageDefinition] = []

    while queue:
        curr = queue.popleft()
        ordered.append(by_name[curr])
        for nxt in dependents[curr]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    if len(ordered) != len(by_name):
        raise ValueError("Circular dependency detected in pipeline definition.")

    return ordered
