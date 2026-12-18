"""一次性运行（非永久轮询）。"""
from .models import Project


def run_once(projects, run_fn, **kwargs):
    """逐个运行；单项目失败不中断其他项目。"""
    results = {}
    for p in projects:
        try:
            results[p.project_id] = run_fn(p, **kwargs)
        except Exception as e:
            results[p.project_id] = f"失败：{e}"
    return results
