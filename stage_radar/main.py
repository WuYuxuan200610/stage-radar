"""批量运行多课题（每个课题独立建档、独立去重与打分历史）。"""
from pathlib import Path


def run_portfolio(projects, dry_run=True, llm_client=None):
    from . import incremental
    results = {}
    for p in projects:
        state = Path("data") / f"{p.project_id}.state.json"
        results[p.project_id] = incremental.run(p, state, dry_run=dry_run, llm_client=llm_client)
    return results
