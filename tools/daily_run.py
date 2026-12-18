"""每日推送的稳定运行入口（供定时任务调用）。

与 `python -m stage_radar.incremental` 的区别——**这是刻意的**：

  `incremental.main()` 会硬跳过 `tracking_enabled=false` 的课题，而 SKILL §2 要求
  「选题中」「定题设计实验」阶段也要按各自目标函数做相关性推荐。
  本入口按`--stage` 参数决定纳入哪些阶段，默认纳入全部课题，
  但**只对 tracking_enabled=true 的课题允许投递**（其余仅产出候选等待审核），
  以免未经用户明确启动就把推送发出去。

用法：
    python tools/daily_run.py                 # 跑全部课题（默认不投递，只产出候选）
    python tools/daily_run.py --deliver       # 允许投递（仅 tracking_enabled=true 的课题）
    python tools/daily_run.py --dry-run       # 不写状态、不投递，只预览
    python tools/daily_run.py --only capping-ivt
    python tools/daily_run.py --stages topic_selection   # 手动补跑某个会话阶段

**每日只推两档**：默认只跑 `ideation`（启发思路）与 `active`（防抢发）。
`topic_selection` / `design` 是**一次性会话**——聊完就停，不进每日循环；
要手动跑它们请显式传 `--stages`。

未完成会**就地补跑**：某一轮只要有来源没查全（超时/翻页未跑完）或投递未结算，
本入口不等第二天，而是退避等待后重跑**同一窗口**，直到完成或用尽重试预算。
这样一次网络抖动不会变成"用户晚一天拿到抢发信号"。

退出码：0 全部成功；1 有课题检索失败（便于定时任务据此报警）。
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from stage_radar import cli, incremental  # noqa: E402

def _default_registry() -> Path:
    """主档默认位置；**可用环境变量覆盖**（SKILL §3.2 承诺过，这里必须真的实现）。

    - `STAGE_RADAR_REGISTRY`：主档文件的完整路径（优先）
    - `STAGE_RADAR_HOME`：存放主档的目录（次之），主档名固定为 `project-registry.json`
    - 都没有时：`~/.dsh/storages/stage-radar/project-registry.json`（DSH 约定）
    """
    env_file = os.environ.get("STAGE_RADAR_REGISTRY")
    if env_file:
        return Path(env_file)
    env_home = os.environ.get("STAGE_RADAR_HOME")
    if env_home:
        return Path(env_home) / "project-registry.json"
    return Path.home() / ".dsh" / "storages" / "stage-radar" / "project-registry.json"


DEFAULT_REGISTRY = _default_registry()


def incomplete_reason(state_path, data, project_id, dry_run):
    """这轮为什么还没完成；None 表示已完成（可以不补跑）。

    判据只认"客观没做完"，不认文案：
      - 状态里还有 pending（有通道未结算）→ 没完成
      - 结果文件里任一来源 status != ok（超时/翻页未跑完）→ 没完成
      - 结果文件是 delivery_failed → 没完成
    """
    st = incremental.load_state(state_path)
    if st.get("pending"):
        return "有投递通道未结算"
    sub = "previews" if dry_run else "outbox"
    pkt_path = data / sub / project_id / "latest.json"
    if not pkt_path.exists():
        return "未产出结果文件"
    try:
        pkt = json.loads(pkt_path.read_text(encoding="utf-8"))
    except Exception as e:
        return "结果文件读不出：%s" % type(e).__name__
    if pkt.get("status") == "delivery_failed":
        return "投递失败"
    # **只把 error / partial 当"未完成"**（它们是 B 类失败与 A 类触顶，会阻塞或需要补扫）。
    # `unavailable`（如 OpenAlex 无 key、预算耗尽）**不阻塞游标**，不能算"未完成"——
    # 否则会出现"游标其实推进了、报告却说游标未推进"这种自相矛盾。
    # 它由 uncovered_note() 单独如实列出。
    bad = [c for c in (pkt.get("coverage") or [])
           if c.get("status") in ("error", "partial")]
    if bad:
        names = "、".join(sorted({str(c.get("source")) for c in bad}))
        return "有 %d 个来源未完成（%s）" % (len(bad), names)
    return None


def uncovered_note(state_path, data, project_id, dry_run) -> str:
    """本轮**已知不可用**的来源（不阻塞、但必须如实说出来）。"""
    try:
        sub = "previews" if dry_run else "outbox"
        pkt = json.loads((data / sub / project_id / "latest.json")
                         .read_text(encoding="utf-8"))
    except Exception:
        return ""
    un = [c for c in (pkt.get("coverage") or [])
          if c.get("status") == "unavailable"]
    if not un:
        return ""
    names = "、".join(sorted({str(c.get("source")) for c in un}))
    return "%s 本轮不可用（不计为失败，但其覆盖为空）" % names


def _audit_stuck_packets(now):
    """开跑前把「卡在待审核」的批次全部打出来。

    为什么放在最前面：拦截逻辑一旦生效，该课题就**不再检索、也不再推送**，
    而用户看到的是「没有新论文」。2026-11-23 的 raft-applications 就是这样静默卡死的，
    没有任何地方显示它出了事。把巡检放在每次运行的**开头**，就是为了让这种状态
    **每跑一次就露一次脸**——即使别处还有毛病，也不会再悄无声息。
    """
    import json
    from datetime import datetime
    outbox = Path(__file__).resolve().parent.parent / "data" / "outbox"
    if not outbox.exists():
        return
    stuck = []
    for f in sorted(outbox.glob("*/latest.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("status") != "awaiting_ai":
            continue
        raw = d.get("created_at")
        try:
            created = datetime.fromisoformat(str(raw))
            if created.tzinfo is None:
                created = created.replace(tzinfo=now.tzinfo)
            age = (now - created).total_seconds() / 3600.0
        except Exception:
            age = -1.0                      # 读不到时间就标成未知，不假装它很新
        stuck.append((f.parent.name, age, len(d.get("cards") or [])))
    if not stuck:
        return
    print("⚠️ 卡在「待审核」的批次（这些课题**当前不会检索、也不会推送**）：")
    for pid, age, n in stuck:
        when = "年龄未知" if age < 0 else "已卡 %.1f 小时" % age
        line = "   - %s：%d 条候选，%s" % (pid, n, when)
        if age >= 0 and age >= 48:
            line += "  ← 超过 48h，本轮将放弃旧批次并重新取数"
        elif age >= 0 and age >= 12:
            line += "  ← 超过 12h，将推送停滞告警"
        print(line)
    print("   处理办法：完成中文审核并投递，或等满 48h 自动重查。\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="stage-radar 每日推送")
    ap.add_argument("-c", "--config", default=str(DEFAULT_REGISTRY), help="课题主档路径")
    ap.add_argument("--data", default=None,
                    help="状态与 outbox 目录；默认跟随主档所在目录（SKILL §14.11C），"
                         "即 <主档目录>/data。显式传入则用传入值")
    ap.add_argument("--only", action="append", help="只跑指定 project_id（可重复）")
    ap.add_argument("--stages", default="",
                    help="只跑指定阶段，逗号分隔；默认空=不限（推不推由课题的 tracking_enabled 定）")
    ap.add_argument("--dry-run", action="store_true", help="不写状态、不投递")
    ap.add_argument("--deliver", action="store_true",
                    help="允许投递；仍只对 tracking_enabled=true 的课题生效")
    ap.add_argument("--max-rounds", type=int, default=1,
                    help="最多跑几轮（默认 1=跑一次就返回）。"
                         "**默认就不重试**：定时任务本就把 AI 唤醒了，由 AI 决定"
                         "「立刻再试」还是「先报部分结果、下次补」——不需要脚本在这里"
                         "睡几小时。实测（2026-11-23）长重试循环会把进程占住数小时，"
                         "把后面的审核步骤一直往后推，反而制造了故障。"
                         "**不建议设 0（不限）**：每 10 分钟重砸免费 API 会触发限流，"
                         "失败源反而越重试越多（第 1 轮 5 个 → 第 3 轮 14 个）。")
    ap.add_argument("--retry-wait", type=float, default=600.0,
                    help="首轮之后的等待秒数（默认 600=10 分钟）")
    ap.add_argument("--retry-wait-max", type=float, default=1800.0,
                    help="等待上限秒数（默认 1800=30 分钟）。间隔逐轮递增，"
                         "给被限流的源留出冷却时间。")
    args = ap.parse_args(argv)

    # `data/` 跟随**主档所在目录**（SKILL §14.11C）：状态要跟着 source of truth 走，
    # 换个实现、换个代码路径，状态不该跟着跑。显式 --data 时以传入值为准。
    data = Path(args.data) if args.data else Path(args.config).resolve().parent / "data"
    now = datetime.now(incremental.TIMEZONE)
    problems = []

    print("=== stage-radar 每日推送 %s ===" % now.isoformat())
    print("主档：%s" % args.config)
    print("投递：%s\n" % ("开启（仅已启动监测的课题）" if args.deliver and not args.dry_run
                          else "关闭（只产出候选，等待审核）"))
    _audit_stuck_packets(now)

    wanted = {x.strip() for x in (args.stages or "").split(",") if x.strip()}
    skipped = []
    for p in cli.load_projects(args.config):
        if args.only:
            if p.project_id not in args.only:
                continue
        elif not p.tracking_enabled:
            # 推不推由**用户对该课题的设置**决定，不由阶段决定（SKILL §5 总原则）。
            # 没开推送的课题不进每日循环；要单独跑它用 --only。
            skipped.append("%s(%s)" % (p.project_id, p.stage.value))
            continue
        if wanted and p.stage.value not in wanted:
            skipped.append("%s(%s)" % (p.project_id, p.stage.value))
            continue
        state_path = data / ("%s.state.json" % p.project_id)
        st = incremental.load_state(state_path)
        deliverable = args.deliver and p.tracking_enabled and not args.dry_run
        print("--- %s (stage=%s, tracking=%s, 投递=%s)"
              % (p.project_id, p.stage.value, p.tracking_enabled, "是" if deliverable else "否"))
        print("    T_prev(cursor_fetch) = %s"
              % (st.get("cursor_fetch") or st.get("cursor")
                 or "（无，回退 lookback_days=%s）" % st.get("lookback_days", 7)))
        # 循环：一轮没跑完就等 10 分钟再跑**同一窗口**，直到本轮完成为止（默认不限轮数）。
        # 为什么不像以前那样"补几轮就放弃"：抢发场景下"晚一天"是实质损失，
        # 而多数失败只是瞬时抖动，多等几轮基本都能过。
        attempt, reason = 0, None
        cursor_before = (st.get("cursor_fetch") or st.get("cursor"))
        while True:
            attempt += 1
            try:
                # 未获准投递的课题：跑检索并产出候选，但不写游标、不发送
                text = incremental.run(p, state_path, dry_run=not deliverable,
                                       now=now, llm_client=None)
                print("    " + text.replace("\n", " ")[:180])
            except Exception as e:                   # 单课题失败不影响其余课题
                print("    !! 失败：%s: %s" % (type(e).__name__, str(e)[:160]))
                reason = "检索异常"
            else:
                reason = incomplete_reason(state_path, data, p.project_id,
                                           dry_run=not deliverable)
            if reason is None:
                break
            if args.max_rounds and attempt >= args.max_rounds:
                break
            # 间隔逐轮递增（10 → 20 → 30 分钟封顶）：固定短间隔会把免费 API 砸出限流，
            # 越重试失败越多。递增能给被限的源留冷却时间，整体成功率反而更高。
            wait = min(args.retry_wait * attempt, args.retry_wait_max)
            print("    ↻ 第 %d 轮未完成（%s）；%.0f 分钟后再跑**同一窗口**"
                  % (attempt, reason, wait / 60.0))
            time.sleep(wait)
        if reason is not None:
            print("    ** 仍未完成（%s）" % reason)
            problems.append(p.project_id)
        # **游标到底动没动，按实际值说，不猜。**
        # 原文案是无条件写死的"，游标未推进"——在只有 unavailable 源的情况下
        # 游标其实会推进，那就成了假话（SKILL：混成一个数字就是在撒谎）。
        cursor_after = incremental.load_state(state_path).get("cursor_fetch")
        if not deliverable:
            print("    （预览模式：按设计不写游标）")
        elif cursor_after and cursor_after != cursor_before:
            print("    游标 cursor_fetch：%s → %s"
                  % (cursor_before or "（无）", cursor_after))
        else:
            print("    游标 cursor_fetch：未推进（仍为 %s）" % (cursor_before or "（无）"))
        note = uncovered_note(state_path, data, p.project_id, dry_run=not deliverable)
        if note:
            print("    本轮未覆盖：%s" % note)
        print()

    if skipped:
        print("（跳过 %d 个未开启推送的课题，不进每日推送：%s）"
              % (len(skipped), "、".join(skipped)))
    print("=== 结束：%d 个课题有问题 ===" % len(problems))
    if problems:
        print("受影响课题：%s" % "、".join(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
