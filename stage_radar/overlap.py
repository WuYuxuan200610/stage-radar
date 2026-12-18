"""无重合核查（SKILL.md：选题中→定题设计实验 的强制关卡）。

只做关键词级初筛；完整覆盖需结合已发表 + 预印本 + 推进中课题组，
不能把关键词不重合当作无撞车证明。
"""
import re


def _keywords(text):
    return {w.lower() for w in re.findall(r"[a-zA-Z\u4e00-\u9fff]{2,}", text or "")}


def has_overlap(candidate, existing):
    """判断两个文本是否有关键词重合。"""
    return bool(_keywords(candidate) & _keywords(existing))


def check_portfolio_overlap(candidate, portfolio_texts):
    """判断候选方向是否与组合内任一已有文本重合。"""
    return any(has_overlap(candidate, t) for t in portfolio_texts if t)
