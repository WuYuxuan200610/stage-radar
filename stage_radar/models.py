"""数据模型：课题档案、撞题画像、推送配置（对应 SKILL.md §3）。"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Stage(str, Enum):
    """四阶段（铁律 1：阶段显式，绝不后台推断）。"""
    IDEATION = "ideation"                 # 启发思路
    TOPIC_SELECTION = "topic_selection"   # 选题中
    DESIGN = "design"                     # 定题设计实验
    ACTIVE = "active"                     # 已开题未结题（防抢发）


class HitCircle(str, Enum):
    """撞题三圈（SKILL.md §6）。"""
    FATAL = "致命圈"       # 卖点子 + 卖实现都被做
    DEGRADE = "降档圈"     # 只做了一半
    IGNORE = "无关圈"      # 只命中课题外形


@dataclass
class ScoopProfile:
    """撞题画像：一个课题的价值 = 新颖性点（卖点子）+ 技术工程化点（卖实现）。"""
    novelty_points: list[str] = field(default_factory=list)     # 卖点子
    engineering_points: list[str] = field(default_factory=list)  # 卖实现
    ignore_terms: list[str] = field(default_factory=list)        # 无关圈关键词（课题外形）


@dataclass
class PushConfig:
    """投递通道（SKILL.md §13）。飞书 webhook 单向；邮件 SMTP。"""
    feishu_webhook: Optional[str] = None
    email_smtp_host: Optional[str] = None
    email_smtp_port: int = 587
    email_user: Optional[str] = None
    email_auth: Optional[str] = None      # SMTP 授权码，非登录密码
    email_to: Optional[str] = None
    # **本地通道**（SKILL §13.1 规则 2：通道只有 feishu / email / local 三种）。
    # 它把成品写到本机文件、**不外发任何东西**——这是"具体课题绝对不外传"的落地方式。
    # 原实现只有飞书与邮件两种，与规格不符：不想外发的用户根本没有可用选项。
    local: bool = False


@dataclass
class Project:
    """课题档案（SKILL.md §3）。"""
    project_id: str
    name: str
    stage: Stage = Stage.IDEATION
    inputs: list[str] = field(default_factory=list)   # 种子：DOI / 题目 / 关键词
    sources: list[str] = field(default_factory=lambda: ["europepmc", "pubmed"])
    scoop: ScoopProfile = field(default_factory=ScoopProfile)
    push: PushConfig = field(default_factory=PushConfig)
    watchlist: dict = field(default_factory=lambda: {"labs": [], "similar_tech": [], "similar_ideas": []})
    schedule: str = "09:00"                            # 北京时间
    pushed: list[str] = field(default_factory=list)    # 已推文章 id
    feedback: list = field(default_factory=list)       # [{paper_id, action, ts}]
    tracking_enabled: bool = False                     # 只有明确启动的课题才进入每日推送
