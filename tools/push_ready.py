# -*- coding: utf-8 -*-
"""准点投递：把 outbox 里所有 status="ready" 的批次立刻发出去。

**这个脚本存在的唯一理由**：T 时刻不允许"现场拼装投递逻辑"。
2026-11-28 实测：任务 09:00 触发，因为当场读 API、写脚本、修 ImportError，
真正发出是 09:10 —— 晚了 10 分钟。投递必须是一条**事先跑通过的短命令**。

用法：
    python tools/push_ready.py            # 投所有 ready 批次
    python tools/push_ready.py --only capping-ivt

退出码：0 = 全部已结算；1 = 有批次没结算成功。
"""
import argparse
import io
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stage_radar import cli, review_gate  # noqa: E402

DEFAULT_REG = Path.home() / ".dsh" / "storages" / "stage-radar" / "project-registry.json"


def main() -> int:
    ap = argparse.ArgumentParser(description="投递所有已审核（ready）的批次")
    ap.add_argument("-c", "--config", default=None, help="课题主档路径")
    ap.add_argument("--only", action="append", default=[], help="只投指定 project_id")
    args = ap.parse_args()

    reg = Path(args.config) if args.config else DEFAULT_REG
    data = reg.parent / "data"
    projects = {p.project_id: p for p in cli.load_projects(str(reg))}

    now = datetime.now().astimezone().isoformat()
    print("=== 准点投递 %s ===" % now)
    print("主档：%s" % reg)

    outbox = data / "outbox"
    if not outbox.exists():
        print("没有 outbox，无需投递")
        return 0

    bad = 0
    found = 0
    for pid_dir in sorted(outbox.iterdir()):
        if not pid_dir.is_dir():
            continue
        pid = pid_dir.name
        if args.only and pid not in args.only:
            continue
        latest = pid_dir / "latest.json"
        if not latest.exists():
            continue
        packet = json.load(io.open(latest, encoding="utf-8"))
        status = packet.get("status")
        if status != "ready":
            print("  %-20s 跳过（status=%s）" % (pid, status))
            continue
        # **status=ready 但 reviewed≠true 是不一致状态**：投递层会拒绝，
        # 这里先拦下并说明，避免把它算成"投递失败"而让人去查网络。
        if packet.get("reviewed") is not True:
            print("  %-20s 跳过（status=ready 但未审核，需先完成中文审核）" % pid)
            continue
        found += 1
        p = projects.get(pid)
        if p is None:
            print("  %-20s !! 主档里没有这个课题，跳过" % pid)
            bad += 1
            continue
        try:
            r = review_gate.deliver_reviewed(p, data / ("%s.state.json" % pid), packet)
        except Exception as e:                       # 单课题失败不影响其余
            print("  %-20s !! %s: %s" % (pid, type(e).__name__, str(e)[:120]))
            bad += 1
            continue
        ok = bool(r.get("delivered"))
        ch = r.get("channels") or {}
        print("  %-20s %s  cards=%d dropped=%d  通道=%s"
              % (pid, "已结算" if ok else "未结算",
                 len(packet.get("cards") or []), len(packet.get("dropped") or []),
                 ",".join(sorted(ch.keys()))))
        if not ok:
            print("       error = %s" % r.get("error"))
            bad += 1

    if found == 0:
        print("没有 ready 批次（第一段可能没跑成或已投递过）")
        return 0
    print("=== 结束：%d 个批次待投，%d 个未结算 ===" % (found, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
