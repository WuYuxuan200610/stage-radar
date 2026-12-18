"""真实增量推送：首次回看 N 天，后续按上次成功窗口只查新发布。

无候选必须报“暂无”，检索失败必须报“未完成”，两者不可混同。
Cursor 仅在检索成功后推进；去重 ID 仅在通道投递成功后持久化。
"""
import argparse
import json
import sys
import hashlib
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from . import delivery, retrieval
from .cli import build_client
from .cli import load_projects
from .models import Project, Stage

# 一批候选等待人工/agent 审核超过这么久，就判定为「审核停滞」并重新取数。
# 为什么必须有：拦截逻辑原本没有超时也没有告警，一次审核没走完 = 该课题永久静默冻结。
# 取值必须**大于一个每日周期**（48h > 24h）：这样正常的「隔天再跑」仍会被拦住，
# 保住「不覆盖未审核成果」的保护性；只有真正停滞两天以上才自愈。
STALE_HOURS = 48.0

# 候选卡在待审核超过这么久，就必须**告诉用户**（每课题每天最多一次）。
# 为什么必须有：原实现静默——审核停滞时该课题永不推送也不报错，用户以为"今天没事"。
STALL_ALERT_HOURS = 12.0


def _maybe_alert_stall(project, state_path, state, payload, age_h, now) -> bool:
    """候选待审核过久 → **只做内部登记，不给用户推消息**（2026-11-27 用户改定）。

    **为什么不再投递给用户**：那条「推送停着，请补跑审核」是让用户替我们收拾残局；
    而且"解决不了就一直等"会变成死循环。用户的推送时间点应该**总有东西收**，
    收不到就是我们的问题，不是他的任务。

    **改为**：在 state 上写 `needs_review_urgent`，并在控制台提示——
    下次醒来的 AI 读到它就直接**先把积压审完推出去**（daily 任务提示词第 4 条）。
    真正卡死（超过 `STALE_HOURS`）时，旧批次仍会被放弃并重查，不会永久冻结。
    """
    if age_h is None or age_h < STALL_ALERT_HOURS:
        state.pop("needs_review_urgent", None)
        return False
    n = len(payload.get("cards") or [])
    state["needs_review_urgent"] = {
        "cards": n,
        "age_hours": round(age_h, 1),
        "since": (payload.get("first_pending_at") or ""),
        "note": "下次醒来先把这批审完并推出去，不要只发告警",
    }
    save_state(state_path, state)
    print("   ↑ 待审批次已积压 %.0f 小时（%d 条）——已登记，等下轮直接清掉，"
          "**不向用户发告警**" % (age_h, n))
    return False


def _packet_age_hours(payload: dict, now: datetime):
    """返回「待审批次已经等了多久」；无时间戳或解析失败返回 None。

    **优先用 `first_pending_at`（最早一批的时间），不是 `created_at`。**
    为什么：新候选会**并入**同一批次并刷新 `created_at`
    （SKILL §13.4 要求累积），若按 `created_at` 计时，
    一个积压了三天、每天都有新候选并入的批次会**永远显示"刚刚"**，
    于是「卡满 12 小时就告警」这条防线**永远不会触发**——实测踩到过。
    """
    raw = payload.get("first_pending_at") or payload.get("created_at")
    if not raw:
        return None
    try:
        created = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if created.tzinfo is None:
        created = created.replace(tzinfo=now.tzinfo)
    return (now - created).total_seconds() / 3600.0


EMPTY_MESSAGE = "今日暂未发现符合您当前课题画像的新论文或新预印本。先安心推进研究，明天我继续帮您盯着！(๑•̀ㅂ•́)و✧"
# 有来源失败时**绝不能**用上面那句：那会把"没查全"说成"没有新文章"。
PARTIAL_MESSAGE = ("本轮部分来源未完成，**不能算作「没有新文章」**。"
                   "未取回的窗口下次会从上次成功的位置补查，请不必担心遗漏。")
# 部分来源失败时追加：必须让用户知道游标**没有**推进、那段窗口会被补查。
PARTIAL_HOLD_NOTE = "\n（连续第 %d 次有来源未完成；游标**未推进**，下次补查同一窗口。）"
FAILURE_MESSAGE = "本轮检索未完成，不计入「暂无新文章」；游标未推进，下次会从上次成功的位置补查，请放心。"
# 连续失败多少次才打扰用户。单次抖动只记录、不通知——否则每天早上都可能收到一条失败消息。
FAILURE_NOTIFY_AFTER = 3
TIMEZONE = ZoneInfo("Asia/Shanghai")


def load_state(path: Path) -> dict:
    if not path.exists():
        # **首次运行要回看全部历史**（2026-11-24 用户明确要求，此前被误改成 7 天）。
        # 防抢发工具的价值在于"查全"，不能用"跑得慢"来换"查得少"——
        # 那和我被否掉的"请求预算"是同一个错误：拿性能问题缩小产品范围。
        #
        # 正确的做法是**分批跑完**：`lookback_days` 给一个大范围（默认 3650 天 ≈ 全部档案），
        # 由 `backfill_windows` 按 7 天一段逐个消化，**每轮推进一段**，
        # 并在报告里如实显示「历史回补进行中：已覆盖 X/Y 天」。
        # 注意：分段大小是**独立的常量**（7 天），不能等于 lookback_days，
        # 否则一段就是 3650 天、等于没分批。
        return {"lookback_days": 3650, "seen": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def is_fresh(paper: dict, since: str, seen: set[str]) -> bool:
    from .source_pipeline import canonical_id
    aliases = {str(paper.get("id", "")), canonical_id(paper), *paper.get("aliases", [])}
    return bool(aliases) and not (aliases & seen) and (paper.get("date") or "")[:10] >= since


def queries(project: Project) -> list[str]:
    """大课题锚点与画像结合，避免裸 m6A 等宽泛词把无关生物学论文塞进来。"""
    fields = project.scoop.novelty_points + project.scoop.engineering_points
    terms = list(dict.fromkeys(fields or project.inputs))
    return [f"TITLE:\"{term}\"" for term in terms]


def retrieve_scope(project: Project, query: str, since: str) -> list[dict]:
    from .source_pipeline import scope_query
    return retrieval.europepmc_query(scope_query(project, query), n=50, since=since)


def fetch_window(project: Project, since: str, until: str | None = None) -> list[dict]:
    from .source_pipeline import search_all
    return search_all(project, since, until)


def _now_stamp() -> str:
    """本地文件名用的时间戳：冒号在 Windows 文件名里非法，必须换掉。"""
    return datetime.now().strftime("%Y%m%dT%H%M%S")


# 不再提供“英文原始摘要降级成推送成品”的路径。
def pending_delivery(project: Project, state_path: Path, state: dict) -> bool:
    """逐通道确认；半失败只重试失败通道，避免漏文和重复推送。"""
    pending = state.get("pending")
    if not pending:
        return True
    text = pending["text"]
    token = pending["token"]
    sent = state.setdefault("delivered", {})
    errors = []
    attempted = 0                      # 真正尝试过的通道数
    if project.push.feishu_webhook and sent.get("feishu") != token:
        attempted += 1
        try:
            delivery.feishu(project.push.feishu_webhook, text)
            sent["feishu"] = token
            save_state(state_path, state)
        except Exception as e:
            errors.append(f"飞书：{e}")
    if project.push.email_user and sent.get("email") != token:
        attempted += 1
        try:
            delivery.email(project.push, text, subject="阶段雷达｜每日文献雷达")
            sent["email"] = token
            save_state(state_path, state)
        except Exception as e:
            errors.append(f"邮件：{e}")
    if getattr(project.push, "local", False) and sent.get("local") != token:
        # **本地通道**：写到 outbox 下的 delivered/，不外发（SKILL §13.1 规则 2）。
        # 它必须与飞书/邮件同等计入"已结算"——否则配了本地的用户
        # 会被 §14.8 判成"一个通道都没发"，课题永远推不动。
        attempted += 1
        try:
            stamp = _now_stamp()
            delivery.local_file(
                state_path.parent / "outbox" / project.project_id / "delivered"
                / ("%s.local.txt" % stamp), text)
            sent["local"] = token
            save_state(state_path, state)
        except Exception as e:
            errors.append(f"本地：{e}")
    if attempted == 0:
        # **没有任何通道可用**：绝不能说成"已推送"。
        # 原实现直接落到下面推进游标并返回 True——用户什么都收不到，
        # 系统却以为成功了，那段窗口的论文永久丢失。
        state["last_delivery_error"] = (
            "未配置任何可用推送通道（`channels` 为空，或白名单内的通道全缺凭据；"
            "合法通道为 feishu / email / local），本轮内容没有发出去。"
            "游标未推进，配置好通道后会自动补发。")
        save_state(state_path, state)
        print("   !! 未配置任何推送通道：本轮**没有发出**，游标不推进。"
              "请在推送设置里填飞书 webhook 或邮箱。", flush=True)
        return False
    if errors:
        state["last_delivery_error"] = "；".join(errors)
        save_state(state_path, state)
        return False
    # cursor_delivered：**推送**结清到哪一刻（与 cursor_fetch 分开，§3.4/§13.4）。
    # `cursor` 保留写一份，兼容只认单游标的旧读法。
    #
    # **单调不回退**（SKILL §13.4）：回填历史批次时，新值可能比旧值早——
    # 实测过游标被从 11-17 拉回 10-27；不取 max 的话窗口会被反复重查、
    # 甚至覆盖已结清的记录。
    _new_del = pending["cursor"]
    # **只跟上次的 `cursor_delivered` 比，不得拿 `cursor` 兜底。**
    # `cursor` 现在是**取数**游标的兼容名，它合法地可能**晚于**投递游标
    # （取数跑得快、审核慢时就是这种情形）。拿它兜底会把 `cursor_delivered`
    # 向前钳制到取数位置，等于**虚报"已推送到更晚的时间"**——实测踩到。
    _old_del = state.get("cursor_delivered") or ""
    if _old_del and _new_del and _new_del < _old_del:
        _new_del = _old_del
    # **安全网：投递游标不得超过取数游标（2026-11-25 实测）**
    # 没取到的东西推不出去。出现过 cursor_delivered=11-24 而 cursor_fetch=11-22 的状态
    # （取数失败没推进，但老批次的 pending.cursor 是当天时刻），
    # 报表若只看 cursor_delivered 就会虚报"已覆盖 11-22→11-24"，而那段从未取过。
    _fetch = state.get("cursor_fetch") or state.get("cursor") or ""
    if _fetch and _new_del and _new_del > _fetch:
        # 只警告、不静默改数——静默钳制会让"取数失败"更难被发现。
        # 但必须把**不成立的主张**从游标里拿掉：投递结清的最远处只能到取数到达处。
        print("[warn] cursor_delivered(%s) 晚于 cursor_fetch(%s)，"
              "已钳制到取数位置（说明取数有缺口未补齐）" % (_new_del, _fetch), flush=True)
        _new_del = _fetch
    state["cursor_delivered"] = _new_del
    # **绝不能把投递游标写进旧的单一 `cursor`。**
    # 旧 `cursor` 是**取数游标**的兼容读法（§3.4：无 `cursor_fetch` 时的 T_prev）。
    # 实测踩到：`raft-applications` 取数因 biorxiv 超时**没推进**（cursor_fetch 仍为 None），
    # 而投递把它覆盖成当天 09:30 —— 下一轮窗口就从 09:30 开始，
    # **11-22 到 11-24 那段（含没扫到的 11-23）被永久跳过**。这是静默数据丢失。
    # `cursor` 只在**取数推进时**跟随 cursor_fetch 写（见下面的 advance 分支）。
    state["seen"] = sorted(set(state.get("seen", [])) | set(pending["ids"]))[-5000:]
    state["last_success"] = pending["cursor"]
    state["last_count"] = len(pending["ids"])
    state.pop("pending", None)
    state.pop("last_delivery_error", None)
    save_state(state_path, state)
    return True


def run(project: Project, state_path: Path, dry_run: bool = True,
        now: datetime | None = None, llm_client=None,
        window: tuple | None = None) -> str:
    """跑一轮。

    `window=(since, until)` 用于**历史补扫**（SKILL §5.4 的 `backfill_windows`）：
    指定就扫这一段，且**不推进 `cursor_fetch`**（历史段不是"当前位置"）。
    不指定就按 `cursor_fetch` / `lookback_days` 走正常那一轮。
    """
    now = now or datetime.now(TIMEZONE)
    state = load_state(state_path)
    queued = state_path.parent / "outbox" / project.project_id / "latest.json"
    if not dry_run and queued.exists():
        payload = json.loads(queued.read_text(encoding="utf-8"))
        # 只有**真的有待审核候选**才拦截。此前判断的是 `!= "published"`，
        # 于是空结果轮次写下的 status="ready" 会把第二天的正常运行挡住——
        # 实测由 test_delivery_then_dedup 抓到。
        #
        # **绝不因为"有待审候选"就停止检索**（SKILL §13.4）。
        # 原实现在这里 return，于是"审核没做"连带把"检索"也停了：
        # 该课题永不推送、永不推进游标、一句话都不说——静默冻结。
        # 实测 2026-11-23 raft-applications 即卡死于此；一个从零照规格实现的 AI
        # 也独立撞上了同一个坑。取数与审核是**两段**，互不阻塞。
        #
        # 这里只做巡检与告警，不改变流程走向：新候选会**合并进**待审批次（见下），
        # 因此"重新取同一窗口"是幂等的。
        if payload.get("status") == "awaiting_ai":
            coverage = payload.get("coverage") or []
            incomplete = [c for c in coverage if c.get("status") != "ok"]
            age_h = _packet_age_hours(payload, now)
            n_pending = len(payload.get("cards") or [])
            print("（仍有上一批 %d 条候选待审核，已 %.1f 小时；本轮检索**照常进行**，"
                  "新发现会并入该批次）" % (n_pending, age_h or 0.0), flush=True)
            if _maybe_alert_stall(project, state_path, state, payload, age_h, now):
                print("   ↑ 已推送停滞告警（候选待审核已超 %.0f 小时）"
                      % STALL_ALERT_HOURS, flush=True)
            if age_h is not None and age_h >= STALE_HOURS:
                state["stale_awaiting_dropped"] = (state.get("stale_awaiting_dropped", 0) + 1)
                save_state(state_path, state)
    if not dry_run and not pending_delivery(project, state_path, state):
        print("上次投递仍有失败通道，已保留待重试内容；本轮回看窗口未推进。", flush=True)
        return "上次投递未完成，正在等待重试。"
    baseline = now - timedelta(days=state.get("lookback_days", 7))
    # 回看窗口用 **cursor_fetch**（检索跑到哪），不是 cursor_delivered（推送到哪）。
    # 用后者会漏：若审核延迟，这期间新公开的文章不在 (cursor_delivered, now] 之外，
    # 反而会被下一次窗口覆盖过去。兼容旧的单一 `cursor`（§3.4 的兼容读法）。
    cursor = (state.get("cursor_fetch") or state.get("cursor")
              or baseline.strftime("%Y-%m-%dT%H:%M:%S"))
    since = cursor[:10]
    # 历史补扫（§5.4）：只覆盖指定那一段，且**不得推进 cursor_fetch**。
    _backfill = window is not None
    if _backfill:
        since, _until_b = window
    else:
        _until_b = now.strftime("%Y-%m-%d")
        # **当前窗口的天数要记账**（第七轮复测：只记补扫段，当前 7 天没字段承载，
        # 于是「目标/已覆盖/待补」三个数算术不通）。
        state["current_window_days"] = _seg_days([since, _until_b])
    seen = set(state.get("seen", []))
    try:
        pool = fetch_window(project, since, _until_b)
    except Exception as e:
        # 检索没拿到完整窗口：**绝不推进 cursor，也绝不说成"暂无新文章"**。
        # 但是否立刻打扰用户要分情况——单次抖动就发一条失败通知，等于每天给用户发噪音。
        # 因此连续失败达到阈值才通知；期间只记录，下一轮从原位置补查。
        fails = int(state.get("consecutive_fetch_failures", 0)) + 1
        state["consecutive_fetch_failures"] = fails
        state["last_fetch_error"] = f"{type(e).__name__}: {e}"[:200]
        save_state(state_path, state)
        text = (f"【{project.name}｜阶段雷达】\n"
                f"{FAILURE_MESSAGE}\n"
                f"（连续第 {fails} 次；技术信息：{type(e).__name__}）")
        if not dry_run and fails >= FAILURE_NOTIFY_AFTER:
            state["pending"] = {"text": text, "token": hashlib.sha256(text.encode()).hexdigest(),
                                "cursor": cursor, "ids": []}
            pending_delivery(project, state_path, state)
        print(text, flush=True)
        return text

    state["consecutive_fetch_failures"] = 0
    state.pop("last_fetch_error", None)

    if getattr(pool, "coverage", None) and not any(c["status"] == "ok" for c in pool.coverage):
        raise RuntimeError("本轮所有来源均未成功，不能报为没有新文章")
    candidates = [p for p in pool if is_fresh(p, since, seen)]
    # 仅按标题初筛卖点；与 AI 对话阶段判断保持分离，不宣称这是最终竞争审查。
    if project.stage == Stage.ACTIVE:
        candidates = [p for p in candidates if not any(t.lower() in p["title"].lower()
                       for t in project.scoop.ignore_terms)]
    from .packet import create_packet, render_packet, write_outbox
    packet = create_packet(project, candidates, getattr(pool, "coverage", []), now,
                           llm_client=llm_client)
    # **每批都要记下自己的窗口**：合并后若只剩最后一个 `window`，
    # "已结算到哪一段"就没有输入，`cursor_delivered` 会少报（第七轮复测实测丢了 7 天）。
    packet["window"] = [since, _until_b]
    packet["batch_windows"] = [[since, _until_b]]
    if packet["status"] == "awaiting_ai":
        outdir = state_path.parent / "outbox" if not dry_run else state_path.parent / "previews"
        merged = packet
        if not dry_run and queued.exists():
            # **合并进已有待审批次**，按 paper_id 去重：这样"重新取同一窗口"是幂等的
            # ——既不丢旧候选，也不会把同一篇重复塞进去（§13.4）。
            try:
                old = json.loads(queued.read_text(encoding="utf-8"))
            except Exception:
                old = None
            if old and old.get("status") == "awaiting_ai":
                by_id = {c.get("paper_id"): c for c in (old.get("cards") or [])}
                before = len(by_id)
                for c in packet["cards"]:
                    by_id.setdefault(c.get("paper_id"), c)
                merged = dict(old)
                merged["cards"] = list(by_id.values())
                merged["coverage"] = packet.get("coverage") or old.get("coverage") or []
                merged["created_at"] = packet.get("created_at") or old.get("created_at")
                # **但"最早一批"的时间不能被刷新**：停滞告警按它计时（SKILL §13.4）。
                # 用旧值优先，否则积压了三天也会显示成"刚刚"、告警永不触发。
                merged["first_pending_at"] = (old.get("first_pending_at")
                                              or old.get("created_at")
                                              or packet.get("created_at"))
                merged["run_id"] = packet.get("run_id") or old.get("run_id")
                # **批次窗口不能丢**（第七轮复测实测）：合并只留最后一个 `window`，
                # 于是"本轮已结算到哪"没有输入 → `cursor_delivered` 少报整整一段
                # （实测 11-18…24 那段记不进去，只报 11-17）。
                # 因此把每一批的窗口都留着，供"连续已结清前缀"计算。
                _old_wins = list(old.get("batch_windows") or [])
                if old.get("window") and old["window"] not in _old_wins:
                    _old_wins.append(old["window"])
                # **本轮这批的窗口也要并进去**（否则"已结算到哪"仍缺最新一段）。
                for _w in (packet.get("batch_windows") or [packet.get("window")]):
                    if _w and _w not in _old_wins:
                        _old_wins.append(_w)
                merged["batch_windows"] = _old_wins
                merged["window"] = (packet.get("window")
                                    or old.get("window") or [since, _until_b])
                print("  待审批次合并：原有 %d 条 + 本轮 %d 条 → %d 条（按 paper_id 去重）"
                      % (before, len(packet["cards"]), len(merged["cards"])), flush=True)
        write_outbox(merged, outdir)
        packet = merged
        # ── A 类「预算触顶」与 B 类「失败」必须分开（SKILL §9.3 规则 3b）──
        # 原实现是"只要有任何非 ok 就不推进"，于是 bioRxiv 在长窗口必然触顶 →
        # 每轮 partial → 游标**永远不动**。这是"第三扇静默冻结的门"：
        # 和 §13.4 要根治的病同一个——不是没有内容，是它永远开始不了。
        #   B 类（error/超时/限流）→ 不可预期，仍不推进，下轮重查同一窗口；
        #   A 类（partial：按规格设的上限主动停下）→ 可按「连续已扫完前缀」推进。
        # **失败安全**：不认识的状态一律当作"失败"处理。
        # 原来写的是 `status == "error"`，于是任何别的写法（如 `"failed"`）
        # 都会落进"没问题"那一支 → 游标照样推进、甚至报"今日暂未发现"。
        # **宁可多阻塞一轮，也不能把没查全说成没有。**
        _ok = {"ok"}
        _unavail = {"unavailable"}
        failed_now = [c for c in (packet.get("coverage") or [])
                      if c.get("status") not in _ok | _unavail | {"partial"}]
        partial_now = [c for c in (packet.get("coverage") or []) if c.get("status") == "partial"]
        # **没有"时间前缀"的截断不得参与前缀计算**（SKILL §14.7⑧）。
        # Crossref 按 ISSN 的 offset 翻页触顶就是这类：offset 不对应任何时间点，
        # `complete_through` 自然是空。若把它算进 `partial_now`，`min(prefixes)` 永远凑不齐，
        # **一本刊切不完就会把整个课题的游标冻住**——正是 §9.3 规则 3b 花一整节
        # 消除掉的"第三扇静默冻结门"（第六轮复测实测撞到）。
        # 处理：它**不阻塞游标**（与 C 类同待遇），但**必须如实计入"未覆盖"**。
        noprefix_now = [c for c in partial_now if c.get("no_time_prefix")]
        partial_now = [c for c in partial_now if not c.get("no_time_prefix")]
        # **C 类·源不可用**（未配 key / 日预算耗尽）：它既不是"这次取数失败"，
        # 也不是"预算内主动停下"，而是"这个源整段时间用不了"——重试不会变好。
        # 若让它阻塞游标，一个整段时间不可用的源就会把课题**整天钉死**
        # （第四扇静默冻结的门）。因此它**不参与**覆盖判定，但**必须如实列入报告**。
        unavailable_now = [c for c in (packet.get("coverage") or [])
                           if c.get("status") == "unavailable"]
        incomplete_now = failed_now + partial_now + noprefix_now + unavailable_now
        advance_to = None
        # **历史补扫绝不推进 `cursor_fetch`**（§5.4）：它扫的是 `backfill_windows` 里的
        # 旧段，不是"当前位置"。推进了等于宣布"这段历史就是当前进度"，
        # 会把正常那一路的窗口一起带偏。
        if not dry_run and not _backfill:
            if not failed_now and not partial_now:
                # 全覆盖，或只有 C 类不可用源（后者不阻塞：它不是"没取到"，是"用不了"）
                advance_to = now.isoformat()
            elif not failed_now:
                # 只有 A 类触顶：推进到所有触顶源里**最早**的「扫完点」。
                # 取最早才安全——晚于它的那些天，别的源也未必扫过。
                prefixes = [c.get("complete_through") for c in partial_now]
                if all(prefixes) and min(prefixes) > since:
                    advance_to = min(prefixes)[:10] + "T23:59:59+08:00"
        if advance_to:
            state["cursor_fetch"] = advance_to
            # 旧的单一 `cursor` 镜像**取数**游标（兼容只认 cursor 的旧读法）。
            state["cursor"] = advance_to
            state["last_coverage"] = packet["coverage"]
            save_state(state_path, state)
        # **话必须跟实际结果一致**：原文案无条件写"检索照常推进"，
        # 但 B 类失败（报错/超时）时游标其实**没有**推进——
        # 那就成了"说的和做的不一致"（SKILL 反复强调的那一条）。
        if advance_to:
            _tail = "检索游标已推进到 %s。" % advance_to[:10]
        else:
            _tail = ("但本轮有来源失败，**游标未推进**，下轮重查同一窗口（不丢内容）。")
        text = (f"已取得 {len(packet['cards'])} 条新候选；等待 DSH 按 SKILL 格式完成中文审核。"
                "不会直接把英文摘要当推送成品；候选已并入待审批次。" + _tail)
    else:
        # 0 候选 + 有来源未完成：**不得**说成"暂无新文章"——那等于把"没查到"说成"没有"。
        # 实测出现过：本轮 3 次 Europe PMC 查询失败，却仍然投递"今日暂未发现"。
        #
        # **判据必须与 §9.3 规则 3b 的三类一致**（原来是一刀切 `status != "ok"`）：
        #   - `error` → 阻塞；
        #   - `partial` **且有时间前缀** → 阻塞（窗口有洞）；
        #   - `partial` **且无时间前缀**（Crossref offset 触顶）→ **不阻塞**（否则冻死）；
        #   - `unavailable`（C 类，如 OpenAlex 日预算）→ **不阻塞**，但如实计入"未覆盖"。
        # 一刀切会让"OpenAlex 今天没额度"也把游标钉死——实测过：早上 6 个源全是
        # unavailable，游标本该推进却原地不动。
        _cov = packet.get("coverage") or []
        # **失败安全 + 与 3b 三类对齐（第七轮复测抓到我上一版把 A 类死锁装了回来）**：
        # 放行清单必须包含 **有时间前缀的 `partial`（A 类）**——它的处理方式是
        # "按「连续已扫完前缀」推进"，不是"阻塞"。上一版把"非 ok 即阻塞"写成放行清单，
        # 于是 bioRxiv 触顶这种 A 类又被判死锁（第四轮那个病**原样回来了**）。
        #
        # 现在的判据：
        #   - `ok` / `unavailable` / `partial`（有无前缀都算）→ **不阻塞**
        #     （`unavailable` 是 C 类；`partial` 交给下面的前缀推进处理）
        #   - **其余一切（`error`、拼错的、将来新增的）→ 阻塞**（失败安全）
        def _is_known_ok(c):
            return c.get("status") in ("ok", "unavailable", "partial")
        partials = [c for c in _cov if c.get("status") == "partial"
                    and not c.get("no_time_prefix")]
        # **A 类触顶时推进到「连续已扫完前缀」，不是 `now`**（§9.3 规则 3b）。
        # 而且：**凑不出前缀的 partial 按 B 类处理**（不推进、计入未完成）——
        # 否则它就变成"既不推进、又不算失败"的无声状态。
        _advance_to = now.isoformat()
        _pfx = [c.get("complete_through") for c in partials]
        if partials and all(_pfx) and min(_pfx) > since:
            _advance_to = min(_pfx)[:10] + "T23:59:59+08:00"
            partials_stuck = []
        elif partials:
            _advance_to = None
            partials_stuck = partials
        else:
            partials_stuck = []
        blocking = ([c for c in _cov if not _is_known_ok(c)] + partials_stuck)
        uncovered = [c for c in _cov
                     if c.get("status") == "unavailable"
                     or (c.get("status") == "partial" and c.get("no_time_prefix"))]
        incomplete = blocking
        packet["partial"] = bool(blocking or uncovered or partials)
        text = render_packet(packet,
                             greeting=PARTIAL_MESSAGE if incomplete else EMPTY_MESSAGE)
        if incomplete:
            # **有源未完成时必须拒绝推进游标**（SKILL §12）。
            # 否则那段窗口里该源的论文永远查不到：实测 biorxiv 当日失败、游标仍从
            # 11-18 推到 11-19，等于永久丢失 11-18 的预印本。
            # 与"检索整体失败"同一处理：先只记录，达阈值才通知，下次补查同一窗口。
            fails = int(state.get("consecutive_fetch_failures", 0)) + 1
            state["consecutive_fetch_failures"] = fails
            state["last_coverage"] = packet["coverage"]
            state["last_partial_sources"] = sorted({c["source"] for c in incomplete})
            hold = state.get("cursor") or ""
            note = PARTIAL_HOLD_NOTE % fails
            if not dry_run:
                if fails >= FAILURE_NOTIFY_AFTER:
                    state["pending"] = {"text": text + note,
                                        "token": hashlib.sha256(text.encode()).hexdigest(),
                                        "cursor": hold, "ids": []}   # 游标保持原值
                    pending_delivery(project, state_path, state)
                else:
                    save_state(state_path, state)
                packet["status"] = "partial_hold"
            text += note
        elif not dry_run:
            state["consecutive_fetch_failures"] = 0
            state.pop("last_partial_sources", None)
            state["last_coverage"] = packet["coverage"]
            today = now.strftime("%Y-%m-%d")
            # 同一天每个课题的「今日暂未发现」**最多推一次**。
            # 事故（2026-11-23）：为验证修复带 --deliver 重跑了 5 次，每轮 0 候选
            # 都推一张同样的卡，用户连收 5 条重复通知。检索本身照做、游标照推进，
            # 只是不再重复打扰用户。
            if not candidates and state.get("last_empty_delivered_date") == today:
                # 空结果且覆盖完整：取数与投递同时结清
                if _advance_to:
                    state["cursor_fetch"] = _advance_to
                    state["cursor"] = _advance_to
                save_state(state_path, state)
                packet["status"] = "published"
                text = "本轮仍无新论文；当天已推送过空结果通知，**不重复发送**。"
            else:
                state["pending"] = {"text": text, "token": hashlib.sha256(text.encode()).hexdigest(),
                                    "cursor": _advance_to or (state.get("cursor") or ""),
                                    "ids": [p["id"] for p in candidates]}
                settled = pending_delivery(project, state_path, state)
                # outbox 反映**真实结算结果**，而不是"准备投递"。写早了会让下游把
                # 未结算的一轮当成已发布。
                packet["status"] = "published" if settled else "delivery_failed"
                if settled and not candidates:
                    state["last_empty_delivered_date"] = today
                    # **空窗口且全覆盖时，取数游标也要推进。**
                    # 这里原先是靠 `pending_delivery` 顺手写 `cursor` 做到的；
                    # 那个副作用已移除（投递不得改写取数游标），所以必须在此显式推进，
                    # 否则下一轮会重扫同一窗口（虽有一天一次的去重兜底，但语义不对）。
                    # 注意用 `_advance_to`：A 类触顶时它等于"连续已扫完前缀"，**不是 now**；
                    # 凑不出前缀时它是 `None`，此时**不推进**。
                    if _advance_to:
                        state["cursor_fetch"] = _advance_to
                        state["cursor"] = _advance_to
                    save_state(state_path, state)
        # 空结果也要覆写 outbox：否则界面/下游读到的仍是上一轮的卡片，把昨天的内容当成今天的。
        write_outbox(packet, state_path.parent / "outbox" if not dry_run
                     else state_path.parent / "previews")
    _log_run(state_path, project, now, since, packet, state, candidates, text)
    print(text, flush=True)
    return text


def _log_run(state_path, project, now, since, packet, state, candidates, text) -> None:
    """把本轮运行落盘到 `data/logs/<project_id>.jsonl`（SKILL §14.11D）。

    为什么必须有：§9.3 的覆盖核查、以及"到底哪一步静默失败了"的排查，全靠它。
    没有它，问题只能靠复现——而那往往复现不出来（今天遇到的限流、空转都是这类）。
    **只记事实，不做判断**；失败要如实进日志，不得只记成功。
    """
    try:
        coverage = packet.get("coverage") or []
        entry = {
            "at": now.isoformat(),
            "window": [since, now.strftime("%Y-%m-%d")],
            "sources": [
                {"source": c.get("source"), "status": c.get("status"),
                 "count": c.get("count"), "error": c.get("error")}
                for c in coverage
            ],
            "requests": len(coverage),
            # **不要再只看这个字段判断"游标为什么没推进"**（2026-11-25 实测踩到）：
            # 它收的是"非 ok"，把 `unavailable`(C 类) 与 `partial`(A 类) 也算进来了，
            # 而这两类**都不阻塞游标**。想判断阻塞原因，看下面的 `blocking_sources`。
            "failed_sources": sorted({c.get("source") for c in coverage
                                      if c.get("status") not in ("ok", "unavailable", "partial")}),
            # 按 §9.3 规则 3b 分类如实分列——**哪一类阻塞、哪一类不阻塞**一目了然。
            "blocking_sources": sorted({c.get("source") for c in coverage
                                        if c.get("status") == "error"
                                        or (c.get("status") == "partial"
                                            and not c.get("no_time_prefix"))}),
            "nonblocking_sources": sorted({c.get("source") for c in coverage
                                           if c.get("status") == "unavailable"
                                           or (c.get("status") == "partial"
                                               and c.get("no_time_prefix"))}),
            "candidates": len(candidates),
            "cards": len(packet.get("cards") or []),
            "status": packet.get("status"),
            "cursor_fetch": state.get("cursor_fetch"),
            "cursor_delivered": state.get("cursor_delivered"),
            "note": text[:200],
        }
        d = state_path.parent / "logs"
        d.mkdir(parents=True, exist_ok=True)
        with (d / ("%s.jsonl" % project.project_id)).open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:                      # 记日志失败绝不能影响主流程
        print("（日志写入失败：%s）" % e, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="阶段雷达增量推送")
    parser.add_argument("-c", "--config", required=True)
    parser.add_argument("--dry-run", action="store_true", help="不投递、不保存 cursor/seen")
    parser.add_argument("--provider", default="deepseek", choices=["kimi", "deepseek", "boler", "offline"])
    args = parser.parse_args(argv)
    client = None if args.dry_run or args.provider == "offline" else build_client(args.provider)
    if client is None and not args.dry_run:
        print("未配置独立 LLM：新候选先排队给 DSH 汉语审核，不直接发送英文摘要。", flush=True)
    with open(args.config, encoding="utf-8") as f:
        registry = json.load(f)
    is_dsh_registry = isinstance(registry, dict) and registry.get("source_of_truth") == "DSH / stage-radar"
    for p in load_projects(args.config):
        if is_dsh_registry and not p.tracking_enabled and not args.dry_run:
            print(f"{p.project_id}: 档案存在但未获准每日推送，跳过，不擅自推断阶段。", flush=True)
            continue
        run(p, Path("data") / f"{p.project_id}.state.json", dry_run=args.dry_run, llm_client=client)


if __name__ == "__main__":
    main()


# ── 历史补扫队列（SKILL §5.4 的 coverage_target_days / backfill_windows）──────────
#
# 只靠向前的 `cursor_fetch`，"3 个月"这个目标永远达不到：冷启动从 now-7d 起，
# 前缀只会往前走，now-90d 到 now-7d 那 83 天永远不会被扫（第五轮复测实测证伪）。
# 所以要有一条**向后的补扫队列**，用剩余预算逐段补。

def coverage_ledger(state: dict) -> dict:
    """覆盖账本：**三个数必须加得起来**（第七轮复测实测"7+76≠90"）。

    目标 = 已覆盖 + 待补 + 已知的洞

    - 已覆盖：`backfill_done_days`（补扫确认扫完的）+ `current_window_days`（当前窗口）
    - 待补：`backfill_windows`（还没轮到）+ `backlog_windows`（扫过但没扫完）里的天数
    - 洞：`uncoverable_days`（切到 1 天仍触顶、如实标"没查全"的那些天）

    以前只报 `backfill_done_days`，当前窗口那 7 天没字段承载，
    于是"目标 / 已覆盖 / 待补"三个数**算术都不通**——用户一眼就该发现账错，
    但错法看起来像"进度慢"，而不是"账本身是错的"。
    """
    target = int(state.get("coverage_target_days") or 90)
    covered = int(state.get("backfill_done_days") or 0) + int(
        state.get("current_window_days") or 0)
    days = 0
    for seg in (state.get("backfill_windows") or []):
        days += _seg_days(seg)
    for seg in (state.get("backlog_windows") or []):
        days += _seg_days(seg)
    pending = days
    holes = len(state.get("uncoverable_days") or [])
    return {"target": target, "covered": covered, "pending": pending,
            "holes": holes, "sum": covered + pending + holes,
            "balanced": (covered + pending + holes) == target}


def _seg_days(seg) -> int:
    try:
        from datetime import date
        a = date.fromisoformat(str(seg[0])[:10])
        b = date.fromisoformat(str(seg[1])[:10])
        return max(1, (b - a).days)
    except Exception:
        return 7


def init_backfill(state: dict, now: datetime,
                  target_days: int | None = None, chunk_days: int | None = None) -> dict:
    """初始化历史补扫队列（幂等：已有队列就不动）。

    队列从**新到旧**排（`backfill_windows[0]` 是最新的一段），
    因为越新的历史越可能与当前研究相关。
    """
    if state.get("backfill_windows"):
        return state                                   # 已有进度，不重置
    target = int(target_days or state.get("coverage_target_days")
                 or state.get("lookback_days") or 90)
    # **分段大小必须独立于 `lookback_days`**：后者现在默认 3650（全部历史），
    # 若拿它当段长，一段就是十年、等于没分批，首次运行必然跑不完。
    chunk = int(chunk_days or 7)
    state["coverage_target_days"] = target
    state.setdefault("backfill_done_days", 0)
    state["uncoverable_days"] = state.get("uncoverable_days") or []

    segs = []
    # 最近的一段是 [now-target+chunk, now-target+2*chunk)，最旧的一段贴着 now-target
    cursor = now - timedelta(days=target)
    while cursor < now - timedelta(days=chunk):
        nxt = min(cursor + timedelta(days=chunk), now - timedelta(days=chunk))
        segs.append([cursor.strftime("%Y-%m-%d"), nxt.strftime("%Y-%m-%d")])
        cursor = nxt
    state["backfill_windows"] = list(reversed(segs))    # 新 → 旧
    return state


def finish_backfill(state: dict, seg, covered: bool) -> None:
    """一段回填跑完后记账。

    **只有整段真正扫完才允许"消失在队列里"**；被截断的段必须转投
    `backlog_windows`（§9.3 规则 3b 的待补清单，同一个队列，不另造名字）。
    第六轮复测实测：按旧写法"每补完一段就删"，3 段并成 21 天只扫完 8 天却全删了
    → **净丢 14 天覆盖**，而报告的「已覆盖 + 待补段数」算术都凑不上总数。
    """
    if covered:
        state["backfill_done_days"] = int(state.get("backfill_done_days") or 0) + 7
        return
    bl = state.get("backlog_windows") or []
    s = list(seg)
    if s not in bl:
        bl.append(s)
    state["backlog_windows"] = bl


def next_backfill(state: dict, skip_before: str | None = None):
    """取下一段历史窗口（从新到旧），并从队列里摘掉它。没有则返回 None。

    `skip_before`：`cursor_fetch` 的日期部分。当前窗口 `(cursor_fetch, now]` 已经覆盖到的
    历史段就不必再花预算去补——**整段落在其后的直接丢弃**（SKILL §5.4 第 6 条）。
    """
    q = state.get("backfill_windows") or []
    if skip_before:
        kept = [s for s in q if s[1] <= skip_before]     # 只留"止于 cursor_fetch 之前"的段
        if len(kept) != len(q):
            state["backfill_windows"] = q = kept
    if not q:
        return None
    seg = q.pop(0)
    state["backfill_windows"] = q
    # **取出时不得计入进度**——那段还没扫。进度只在 `finish_backfill(covered=True)` 时加。
    # 实测踩到：取出就 +7，于是"3 段只扫完 8 天"也会报成已覆盖 21 天。
    return tuple(seg)
