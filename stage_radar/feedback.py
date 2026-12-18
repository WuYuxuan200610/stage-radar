"""文献打分反馈（SKILL.md §10）：符合 / 不符合 / 加大类似，回流调整下一轮查询。"""
import re

VALID_ACTIONS = {"符合", "不符合", "加大类似", "撤销"}
BOOST = {"符合": 1, "加大类似": 1, "不符合": -1}


def parse_scoring_message(text):
    """从用户消息解析打分：`#1 符合` / `#3 不符合` / `#2 加大类似`。"""
    m = re.search(r"#(\d+)\s*(符合|不符合|加大类似)", text or "")
    if not m:
        return None
    return {"index": int(m.group(1)), "action": m.group(2)}


def record_feedback(feedback_list, paper_id, action):
    """把一次反馈写进列表（同篇去重）；撤销可撤回。"""
    if action not in VALID_ACTIONS:
        raise ValueError(f"未知反馈动作：{action}")
    out = [f for f in feedback_list if f.get("paper_id") != paper_id]
    if action != "撤销":
        out.append({"paper_id": paper_id, "action": action})
    return out


def boost_terms(feedback_list, base_terms):
    """符合/加大类似 的文献关键词加权，回流进下一轮查询。"""
    boosted = list(base_terms)
    for f in feedback_list:
        if f.get("action") in ("符合", "加大类似"):
            for kw in f.get("keywords", []):
                if kw not in boosted:
                    boosted.append(kw)
    return boosted
