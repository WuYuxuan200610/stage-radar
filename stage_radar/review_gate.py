"""投递并结算一轮「已审核」的候选。

这是原先缺失的那一半：`publish_outbox.publish()` 只把状态改成 published，
**既不投递、也不推进游标**——于是游标永远停在原地，每轮重复抓同一批候选。
本模块把「审核通过 → 逐通道投递 → 全部结算 → 才推进游标与 seen」接起来。

结算规则（SKILL §13）：
  - 按**目标通道**分别去重与结算；飞书成功不等于邮件成功；
  - 有任一通道失败：保留 pending 供下次只重试失败通道，**不推进游标、不记 seen**；
  - 全部通道成功：写入 published、推进游标、把本轮 paper_id 与别名并入 seen。
"""
import hashlib
import json
from pathlib import Path

from . import delivery
from . import incremental as _inc
from .models import Project
from .packet import render_packet, write_outbox
from datetime import datetime


def _token(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _card_ids(packet: dict) -> list:
    """本轮要记入 seen 的全部 ID 与别名——别名也要记，否则换个源又来一遍。

    **被丢弃的条目也要记**（SKILL §13.4「丢弃必须出队」第 4 条）：
    回填批次与已扫窗口天然重叠，丢弃项若不进 seen，
    同一批噪音会在重叠窗口里被**反复捞回来、反复评估、反复打扰审核方**。
    实测：batchA 丢弃过的两条，在与之重叠的 batchC 里又出现了一次。
    进 seen 只是"别再自动捞回来"；它仍留在 `dropped_history` 里可查、可撤销。
    """
    ids = []
    for group in (packet.get("cards") or [], packet.get("dropped") or []):
        for c in group:
            ids.append(str(c.get("paper_id") or ""))
            ids.extend(str(a) for a in (c.get("aliases") or []))
    return [i for i in dict.fromkeys(ids) if i]


def deliver_reviewed(project: Project, state_path: Path, packet: dict,
                     advance_cursor: str | None = None) -> dict:
    """投递一份已审核的 packet，并按其结算结果决定是否推进游标。

    返回 {"delivered": bool, "channels": {...}, "error": str|None}
    """
    if packet.get("reviewed") is not True:
        raise RuntimeError("packet 未经审核（reviewed != true），拒绝投递。")

    state = _inc.load_state(state_path)
    text = render_packet(packet, greeting=_inc.EMPTY_MESSAGE)
    # **格式校验**（2026-11-24 用户要求）：只有 `reviewed=true` 是不够的——
    # 那是调用方"自称已审"。发出去的文字必须**结构完整**才允许发送：
    # TL;DR / 为什么推你 / 三栏日期 / 候选圈或威胁档，缺一项就拒绝发送。
    # 这不是判断内容好坏（那是中文审核的事），而是防止"没写成成品也发出去"。
    #
    # 例外：**系统通知**（空窗口「今日暂未发现」、候选全被拦下的「已全部拦截」）
    # 不含卡片，本来就不该套卡片结构——它们本身是合法的成品。
    _is_notice = ("今日暂未发现" in text) or ("已全部拦截" in text)
    if packet.get("cards") and not _is_notice:
        from .packet import validate_deliverable
        validate_deliverable(text)
    token = _token(text)

    # ── 丢弃必须另存（SKILL §13.4「丢弃 = 出队 + 另存」）──
    # 审核时被丢弃的候选已从 cards 里移除，因此**必须**由调用方放进 packet["dropped"]
    # 才会留痕；否则用户永远不知道"查到了但被判定无关、原因是什么"。
    # 这里只负责持久化与记账，不参与"清单是否结清"的判定——被丢弃的条目已出队。
    dropped = packet.get("dropped") or []
    if not dropped:
        # **兜底推断**：不指望调用方一定填了 dropped。
        # 审核前的 outbox 里是**全量**候选；投递时一比对 paper_id，就知道哪些被丢掉了。
        # 这样"只删不记"也不会让记录消失（第三轮独立复测实测：只删不记 → 无从得知）。
        try:
            # **基准必须是"审核前另存的那一份"**（`baseline.json`），不是 `latest.json`。
            # §13.1.1 要求审核产物写回同一份 `latest.json`；若这里也读它，
            # 基准早被覆盖了，比对永远是空集——兜底形同虚设（第五轮复测点名）。
            _dir = state_path.parent / "outbox" / project.project_id
            _base = _dir / "baseline.json"
            if not _base.exists():
                _base = _dir / "latest.json"      # 兼容旧数据：没有基准时才退回
            prev = json.loads(_base.read_text(encoding="utf-8"))
            prev_ids = {c.get("paper_id"): c for c in (prev.get("cards") or [])}
            kept_ids = {c.get("paper_id") for c in (packet.get("cards") or [])}
            for pid, c in prev_ids.items():
                if pid and pid not in kept_ids:
                    dropped.append({
                        "paper_id": pid,
                        "title": (c.get("title") or "")[:200],
                        # 别名必须一起带上：seen 按别名匹配，只记 paper_id 会漏掉
                        # 换成另一来源时的那份标识符（§14.11B）。
                        "aliases": list(c.get("aliases") or []),
                        "why": "审核后未保留（调用方未填写 dropped，由前后比对推断）",
                    })
        except Exception:
            pass
    if dropped:
        hist = state.get("dropped_history") or []
        for d in dropped:
            if isinstance(d, dict):
                hist.append({"at": packet.get("created_at") or "",
                             "paper_id": d.get("paper_id") or "",
                             "title": (d.get("title") or "")[:200],
                             "why": (d.get("why") or "")[:300]})
        state["dropped_history"] = hist[-500:]      # 只留最近 500 条，避免状态文件无限膨胀
        state["dropped_total"] = int(state.get("dropped_total", 0)) + len(dropped)
        _inc.save_state(state_path, state)

    pending = {
        "text": text,
        "token": token,
        "cursor": advance_cursor or packet.get("cursor") or state.get("cursor") or "",
        "ids": _card_ids(packet),
    }
    state["pending"] = pending
    _inc.save_state(state_path, state)

    # 逐通道投递；只重试未结算的通道
    ok = _inc.pending_delivery(project, state_path, state)

    packet = dict(packet)
    packet["status"] = "published" if ok else "delivery_failed"
    # `delivered_at` 的语义是**覆盖到哪一天**（= 游标），不是"几点发出去的"。
    # 两者必须分开记：混成一个字段时，无法核对"是否准点推送"（2026-11-28 实测踩到）。
    packet["delivered_at"] = pending["cursor"]
    sent_at = datetime.now().astimezone().isoformat()
    packet["sent_at"] = sent_at
    _st = _inc.load_state(state_path)
    _st["last_push_at"] = sent_at
    _inc.save_state(state_path, _st)
    packet["delivery"] = {"token": token, "settled": ok,
                          "error": state.get("last_delivery_error")}
    outbox_path = write_outbox(packet, state_path.parent / "outbox")

    return {"delivered": ok, "channels": state.get("delivered", {}),
            "error": state.get("last_delivery_error"), "outbox": str(outbox_path)}
