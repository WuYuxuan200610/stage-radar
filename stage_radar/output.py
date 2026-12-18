"""文本输出渲染：编号列表 + 打分动作提示（SKILL.md §10）。"""


def render_numbering_and_scoring(items, title=""):
    """把候选列表渲染成带编号和打分提示的文本。"""
    lines = []
    if title:
        lines.append(title)
    for i, item in enumerate(items, 1):
        lines.append(f"#{i} {item}")
    lines.append("")
    lines.append("打分：#1 符合｜#2 加大类似｜#3 不符合")
    return "\n".join(lines)
