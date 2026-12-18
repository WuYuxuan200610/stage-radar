"""课题总览：读主档 + 状态 + 落盘产出，输出一张表。

为什么需要它（SKILL §3.6）：skill 只有一个对话框，没有 App 那样的课题列表界面。
用户问一句"我的课题都怎么样了"，必须能一眼看到全部课题的状态——
否则会话式阶段（选题中 / 定题设计实验）搁置之后就等于丢了。

用法：
    python tools/overview.py
"""
import json
import os
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

def _default_registry() -> Path:
    env_file = os.environ.get("STAGE_RADAR_REGISTRY")
    if env_file:
        return Path(env_file)
    env_home = os.environ.get("STAGE_RADAR_HOME")
    if env_home:
        return Path(env_home) / "project-registry.json"
    return Path.home() / ".dsh" / "storages" / "stage-radar" / "project-registry.json"


DEFAULT_REGISTRY = _default_registry()

STAGE_ZH = {"ideation": "启发思路", "topic_selection": "选题中",
            "design": "定题设计实验", "active": "已开题未结题"}


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except Exception:
        return None


def summarize_output(pid, data):
    """上次产出：优先会话落盘，其次推送 outbox / previews。"""
    sess = _read(data / "sessions" / pid / "latest.json")
    if sess:
        return "会话（%s）：%s" % (STAGE_ZH.get(sess.get("stage"), sess.get("stage") or "?"),
                                 (sess.get("summary") or "")[:34])
    for sub, label in (("outbox", "推送"), ("previews", "预览")):
        d = _read(data / sub / pid / "latest.json")
        if d:
            return "%s：%s（%d 篇）" % (label, d.get("status"), len(d.get("cards") or []))
    return "—"


def todos(project, state):
    out = list(project.get("needs_dsh_review") or [])
    if state.get("pending"):
        out.append("有投递通道未结算")
    if state.get("last_fetch_error"):
        # 只看 last_fetch_error：失败计数可能残留（dry-run 的失败路径也会写状态），
        # 拿它单独判断会误报"连续失败"。
        out.append("上次检索失败：%s" % str(state["last_fetch_error"])[:40])
    if not project.get("tracking_enabled") and project.get("stage") in ("ideation", "active"):
        out.append("未开启每日推送")
    return "；".join(out) if out else "—"


def main(argv=None):
    registry = Path((argv or [None])[0] or DEFAULT_REGISTRY)
    reg = _read(registry)
    if not reg:
        print("读不到主档：%s" % registry)
        return 1
    data = registry.resolve().parent / "data"
    print("| 课题 | 阶段 | 每日推 | 上次可靠结算 | 上次产出 | 待办 |")
    print("|:---|:---|:---:|:---|:---|:---|")
    for p in reg.get("projects", []):
        pid = p.get("project_id", "")
        st = _read(data / ("%s.state.json" % pid)) or {}
        daily = "是" if (p.get("tracking_enabled")
                        and p.get("stage") in ("ideation", "active")) else "否"
        last = (st.get("last_success") or st.get("cursor") or "—")
        print("| %s | %s | %s | %s | %s | %s |"
              % (p.get("name") or pid, STAGE_ZH.get(p.get("stage"), p.get("stage") or "?"),
                 daily, last[:16], summarize_output(pid, data), todos(p, st)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
