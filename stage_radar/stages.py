"""四阶段目标函数（SKILL.md §2）。目标随阶段切换，用户显式选。"""
from .models import Stage

STAGE_GOAL = {
    Stage.IDEATION: "可迁移的新角度（跨域思路）",
    Stage.TOPIC_SELECTION: "大范围铺开，找能发文章的缺口",
    Stage.DESIGN: "前人工作 / 类似思路 / 方法可复用",
    Stage.ACTIVE: "防抢发：全源最新 + 竞争解释 + 威胁档位",
}


def is_scoop_stage(stage: Stage) -> bool:
    """只有「已开题未结题」阶段启用防抢发（撞题画像 + 三圈判定）。"""
    return stage == Stage.ACTIVE
