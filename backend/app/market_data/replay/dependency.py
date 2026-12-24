"""Dependency-aware downstream stage resolution reusing M2.4.1 pipeline DAG."""

from collections import deque

from app.market_data.orchestration.dependency_resolver import resolve_execution_order
from app.market_data.orchestration.enums import PipelineStageName
from app.market_data.orchestration.pipeline_definition import build_default_pipeline_definition
from app.market_data.orchestration.schemas import PipelineDefinition


def compute_affected_downstream_stages(
    *,
    trigger_stage: PipelineStageName,
    definition: PipelineDefinition | None = None,
) -> list[PipelineStageName]:
    """Return trigger_stage and all transitive downstream dependent stages in topological order."""
    defn = definition or build_default_pipeline_definition()
    ordered = resolve_execution_order(defn)

    dependents: dict[PipelineStageName, list[PipelineStageName]] = {
        st.stage_name: [] for st in ordered
    }
    for st in ordered:
        for dep in st.depends_on:
            dependents[dep].append(st.stage_name)

    affected: set[PipelineStageName] = {trigger_stage}
    queue: deque[PipelineStageName] = deque([trigger_stage])
    while queue:
        curr = queue.popleft()
        for nxt in dependents.get(curr, []):
            if nxt not in affected:
                affected.add(nxt)
                queue.append(nxt)

    return [st.stage_name for st in ordered if st.stage_name in affected]
