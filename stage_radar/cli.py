"""CLI 入口。

用法：
  python -m stage_radar.cli -c portfolio.json --dry-run
  python -m stage_radar.cli -c portfolio.json --provider kimi   # 真推，需 .env 有 key
"""
import argparse
import json
import sys

# Windows 控制台默认 GBK，论文标题可能含 GBK 无法编码的字符，导致 print 崩溃
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from . import config, llm
from .main import run_portfolio
from .models import Project, Stage, ScoopProfile, PushConfig

DEFAULT_MODELS = {
    "kimi": "moonshot-v1-8k",
    "deepseek": "deepseek-chat",
    "boler": "",
}


def build_client(provider: str):
    """从 .env 构建 LLM 客户端（OpenAI 兼容）。"""
    key = config.get(f"{provider.upper()}_API_KEY")
    base = config.get(f"{provider.upper()}_BASE_URL") or llm.PRESETS.get(provider, "")
    model = config.get(f"{provider.upper()}_MODEL") or DEFAULT_MODELS.get(provider, "")
    if not (key and base and model):
        return None
    return llm.OpenAICompat(base, key, model)


def _env_first(config, *names, default=None):
    """按顺序取第一个非空的环境配置项。

    SKILL §13.1 规则 5 把凭据变量名定名为 `STAGE_RADAR_FEISHU_WEBHOOK` /
    `STAGE_RADAR_SMTP_*`；早期实现用的是 `FEISHU_WEBHOOK` / `EMAIL_*`。
    **两个名字都认**（新名优先），否则用户照着文档配的变量读不到，
    而老用户的 `.env` 又会突然失效。
    """
    for n in names:
        v = config.get(n)
        if v:
            return v
    return default


def load_projects(path: str) -> list[Project]:
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    data = raw["projects"] if isinstance(raw, dict) and "projects" in raw else raw
    projects = []
    for d in data:
        scoop_d = d.get("scoop") or d.get("previously_confirmed_profile") or {}
        channels = d.get("channels")
        push_d = d.get("push", {})
        p = Project(
            project_id=d["project_id"],
            name=d["name"],
            stage=Stage(d.get("stage", "ideation")),
            inputs=d.get("inputs", []),
            scoop=ScoopProfile(
                novelty_points=scoop_d.get("novelty_points", []),
                engineering_points=scoop_d.get("engineering_points", []),
                ignore_terms=scoop_d.get("ignore_terms", []),
            ),
            push=PushConfig(
                # **显式声明了 channels 时，不在其中的通道一律不得回填 .env 凭据。**
                # 原写法是 `push_d.get(..) or config.get(..)`，于是在主档里写
                # `feishu_webhook: null` 想表达"不要发飞书"时，它反而从 .env
                # 把真实 webhook 拿了回来——**用户以为关掉了，实际上还在发**。
                # 实测踩到：一次本该"只落本地文件"的演练，真的发出了飞书与邮件。
                # 因此：channels 是显式给出的白名单；不在白名单里的通道必须为 None。
                feishu_webhook=push_d.get("feishu_webhook")
                or (_env_first(config, "STAGE_RADAR_FEISHU_WEBHOOK", "FEISHU_WEBHOOK")
                    if channels is None or "feishu" in channels else None),
                email_smtp_host=(push_d.get("email_smtp_host")
                                 or _env_first(config, "STAGE_RADAR_SMTP_HOST",
                                               "EMAIL_SMTP_HOST")),
                email_smtp_port=int(push_d.get("email_smtp_port")
                                    or _env_first(config, "STAGE_RADAR_SMTP_PORT",
                                                  "EMAIL_SMTP_PORT", default=587)),
                email_user=push_d.get("email_user")
                or (_env_first(config, "STAGE_RADAR_SMTP_USER", "EMAIL_USER")
                    if channels is None or "email" in channels else None),
                email_auth=(push_d.get("email_auth")
                            or _env_first(config, "STAGE_RADAR_SMTP_PASS", "EMAIL_AUTH")),
                email_to=push_d.get("email_to") or config.get("EMAIL_TO"),
                # 本地通道：原实现**根本没读这个字段**，于是新加的 local 通道
                # 在主档里配了也不生效（演练里就是它导致没落本地文件）。
                local=bool(push_d.get("local") or (channels is not None and "local" in channels)),
            ),
            sources=d.get("sources") or ["europepmc", "pubmed"],
            schedule=(d.get("schedule") or {}).get("time", "09:00"),
            pushed=d.get("pushed", []),
            feedback=d.get("feedback", []),
            tracking_enabled=d.get("tracking_enabled", channels is not None),
        )
        projects.append(p)
    return projects


def main(argv=None):
    ap = argparse.ArgumentParser(description="stage-radar 阶段感知文献雷达")
    ap.add_argument("-c", "--config", required=True, help="portfolio JSON 路径")
    ap.add_argument("--provider", default="kimi", choices=["kimi", "deepseek", "boler", "dsh"])
    ap.add_argument("--dry-run", action="store_true", help="只打印不投递、不调 LLM")
    # **首次全历史标题初筛**（SKILL §5.4）。加这个开关，是因为
    # `screen_history()` 写好之后**只被定义、没有任何入口调用**——
    # 用户根本跑不到它，等于没实现。
    ap.add_argument("--screen-history", action="store_true",
                    help="首次全历史初筛（只看标题，约 2–5 分钟），并打印声明")
    args = ap.parse_args(argv)

    projects = load_projects(args.config)

    if args.screen_history:
        from .source_pipeline import screen_history, history_screen_notice
        for p in projects:
            print(history_screen_notice())
            print()
            r = screen_history(p)
            print("【%s】历史相关研究（只看标题）：共 %d 篇" % (p.name, r["count"]))
            for i, t in enumerate(r["titles"][:50], 1):
                print("  %2d. %s" % (i, t["title"][:90]))
            if r["count"] > 50:
                print("  …（共 %d 篇，只显示前 50）" % r["count"])
            failed = [c for c in r["coverage"] if c.get("status") not in
                      ("ok", "partial", "unavailable")]
            if failed:
                print("  注意：以下来源没查成，结果可能不全：%s"
                      % "、".join(str(c.get("source")) for c in failed))
            print()
        return

    client = None
    if not args.dry_run and args.provider != "dsh":
        client = build_client(args.provider)
        if client is None:
            print(f"[stage-radar] 未找到 {args.provider} 的 API key（.env），退回 dry-run。")
            args.dry_run = True

    projects = load_projects(args.config)
    for pid, text in run_portfolio(projects, dry_run=args.dry_run, llm_client=client).items():
        print(text)

if __name__ == "__main__":
    main()
