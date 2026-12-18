"""撞题三圈判定（SKILL.md §6）：纯关键词初筛，只做启发，不冒充最终竞争审查。"""
from .models import HitCircle, ScoopProfile


def classify(title: str, abstract: str, profile: ScoopProfile) -> HitCircle:
    """按卖点子（新颖性）+ 卖实现（工程化）命中情况分三圈。

    - 致命圈：卖点子 + 卖实现都被做（可能直接撞车）
    - 降档圈：只命中卖点子（新意被做了一半）
    - 无关圈：只命中课题外形 / 都没命中
    """
    text = f"{title} {abstract}".lower()
    novelty_hit = any(t.lower() in text for t in profile.novelty_points)
    engineering_hit = any(t.lower() in text for t in profile.engineering_points)
    if novelty_hit and engineering_hit:
        return HitCircle.FATAL
    if novelty_hit:
        return HitCircle.DEGRADE
    return HitCircle.IGNORE
