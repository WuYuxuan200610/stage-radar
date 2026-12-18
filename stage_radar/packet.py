"""统一卡片/投递协议：飞书、邮件、本地输出共享 IDs、中文解释与来源覆盖状态。"""
import html
import json
import re
from datetime import datetime
from pathlib import Path

from . import llm
from .models import Project
from .source_pipeline import SOURCE_NAMES, canonical_id, normalized_date


def chinese(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def _clean_title(raw: str) -> str:
    """标题清洗：去标签、解实体、**压平空白**。

    PubMed / Crossref 会把上下标与斜体标签替换成大量换行和缩进，
    不压缩就会出现 `Head-to-Tail\\nPeptide Cyclization of\\n      N\\n      -Aryl ...` 这种碎标题。
    """
    t = re.sub(r"<[^>]+>", " ", raw or "")
    t = html.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


def create_packet(project: Project, candidates: list[dict], coverage: list[dict],
                  now: datetime, llm_client=None) -> dict:
    cards = []
    needs_ai = False
    for p in candidates[:10]:
        abstract = p.get("abstract", "")
        interpretation = {}
        if llm_client is not None:
            try:
                interpretation = llm.summarize(llm_client, p["title"], abstract, project.scoop)
                if not chinese(interpretation.get("tl_dr", "")) or not chinese(interpretation.get("reason", "")):
                    raise ValueError("模型未按中文格式返回概述")
            except Exception as e:
                needs_ai = True
                interpretation["error"] = str(e)[:180]
        else:
            needs_ai = True
        card = {
            "paper_id": canonical_id(p), "aliases": list(dict.fromkeys([p.get("id", ""), *p.get("aliases", [])])),
            "title": _clean_title(p.get("title", "")),
            "date": normalized_date(p.get("date", "")), "url": p.get("url") or "",
            "sources": p.get("sources") or [p.get("source", "")],
            "source_names": [SOURCE_NAMES.get(s, s) for s in (p.get("sources") or [p.get("source", "")])],
            "kind": "预印本" if p.get("source_type") in ("PPR", "preprint", "posted-content") else "期刊论文",
            # ── 三个日期必须分开携带，且**取不到就留空**，不得互相冒充 ──
            # 检索层已经算出这三者（Crossref 给 submission/publication/issue；预印本只有 online）。
            # 之前只往下传一个 date，导致推送里无法按要求标注投稿/在线公开/见刊。
            "dates": {
                "submission": normalized_date(p.get("submission_date", "")),
                "online": normalized_date(p.get("publication_date", "") or p.get("date", "")),
                "issue": normalized_date(p.get("issue_date", "")),
                "basis": p.get("publication_date_kind", "") or "",
            },
            "tl_dr_zh": interpretation.get("tl_dr", ""),
            "reason_zh": interpretation.get("reason", ""),
            "hit_circle": interpretation.get("circle", "待 AI 复核"),
            "threat": interpretation.get("threat", "待复核"),
            # 图版功能已移除：实测能合法取到图的比例只有约 14%
            # （Europe PMC/PubMed 中 OA 且被 PMC 收录的才 ~14%，预印本与 Crossref 刊源结构上为 0%），
            # 也就是十条推送里八九条没有图。低命中率的功能不如不做——
            # 见 tools/probe_figure_rate.py 的实测数据。
            "abstract_public": abstract,  # 仅本地/经选定模型使用；不直接当推送正文
        }
        cards.append(card)
        if llm_client is not None and not all(chinese(interpretation.get(k, "")) for k in ("tl_dr", "reason")):
            needs_ai = True
    return {
        "schema_version": 1,
        "run_id": f"{project.project_id}-{now.strftime('%Y%m%dT%H%M%S')}",
        "project": {"project_id": project.project_id, "name": project.name, "stage": project.stage.value,
                    "inputs": project.inputs, "scoop_profile": {
                        "novelty_points": project.scoop.novelty_points,
                        "engineering_points": project.scoop.engineering_points,
                        "ignore_terms": project.scoop.ignore_terms}},
        "project_identity": project.project_id,
        "created_at": now.isoformat(),
        # **首批就要带 `first_pending_at`**（SKILL §13.4）：停滞告警只认它；
        # 以前只有"第二次合并时"才补，于是只有一批积压时计时起点缺失，
        # 告警会退化成按 `created_at` 算（并入新候选时会被刷新 → 永不触发）。
        "first_pending_at": now.isoformat(),
        "coverage": coverage,
        "cards": cards,
        "status": "awaiting_ai" if needs_ai and cards else "ready",
        "reviewed": False,
    }


def validate_deliverable(text: str) -> None:
    """**推送前的格式校验**（2026-11-24 用户要求：发出去的文字必须经 AI 审查、
    确认**格式符合且成立**才算推送成功——不能"传输返回 0 就算成功"）。

    只校验**成品该有的结构**，不判断内容好坏（那是中文审核的事）。
    缺任何一项就抛错、**不发送**。
    """
    missing = []
    if "TL;DR" not in text and "结论" not in text:
        missing.append("TL;DR（这篇文章做了什么）")
    if "为什么推你" not in text and "为什么可能与你竞争" not in text:
        missing.append("为什么推你")
    for k in ("投稿", "在线", "见刊"):
        if k not in text:
            missing.append("日期栏「%s」" % k)
    if "候选圈" not in text and "威胁" not in text:
        missing.append("候选圈/威胁档")
    if missing:
        raise RuntimeError(
            "推送内容未通过格式校验，已拒绝发送（缺失：%s）。"
            "请回到 AI 工具里补齐后重试。" % "、".join(missing))


def coverage_text(coverage: list[dict]) -> str:
    if not coverage:
        return ""
    ok = [c for c in coverage if c["status"] == "ok"]
    # **`partial` 不算"未成功"**：它是"查了但没翻完"，下面单独用"窗口未翻完"说，
    # 否则同一件事在一句话里出现两遍（实测输出里 OpenAlex 被点了两次）。
    failed = [c for c in coverage if c["status"] not in ("ok", "partial")]
    # 这里必须区分"来源"与"查询次数"：Europe PMC 会用多个检索词各查一次，
    # 之前直接把 coverage 条数说成"来源数"，出现过"6 次 europepmc 查询 = 6 个来源"。
    distinct = sorted({c["source"] for c in coverage})

    def label(src):
        if src == "crossref-journals":
            j = next((c.get("journals") for c in coverage if c["source"] == src), None)
            return f"Crossref 刊源（{j} 本已核验刊）" if j else "Crossref 刊源"
        return SOURCE_NAMES.get(src, src)

    # **给用户看的只有三件事：查了几次、成几次、哪次没成**（2026-11-24 用户要求）。
    # 去掉两类噪音：
    #   ① 来源清单（"来源：arxiv、bioRxiv、chemrxiv、Crossref 刊源（51 本已核验刊）…"）——
    #      用户不需要知道内部接了哪些源，看晕了；
    #   ② "51 本刊批量查询、只算 1 次"这种**内部计账说明**——那是给我们自己看的，
    #      写进推送只会让人以为哪里算错了。
    # **失败按「来源」归并，不按「查询次数」**（2026-11-27 用户明确要求）：
    # 同一个网站重试 8 次失败，列 8 行是噪音——用户看不到多出来的信息，
    # 只会以为哪里算错了。改成"某站已尝试 N 次，无法连接，本次暂时放弃"。
    failed_by_src: dict[str, int] = {}
    for c in coverage:
        if c["status"] not in ("ok", "partial"):
            failed_by_src[c["source"]] = failed_by_src.get(c["source"], 0) + 1

    text = (f"本轮覆盖 {len(distinct)} 个来源、共查询 {len(coverage)} 次，"
            f"成功 {len(ok)} 次。")
    if failed_by_src:
        text += "\n" + "；".join(
            "%s 已尝试 %d 次，无法连接，本次暂时放弃" % (label(src), n)
            for src, n in failed_by_src.items()) + "。"
        # **有没成功的就指路**（2026-11-24 用户要求：不得暴露内部工具名）。
        # 本 Skill 只负责推送与检验推送，取数/源侧的问题回到**本 Skill 依附的 AI 工具**排查。
        text += ("\n要解决这个连接问题，"
                 "请回到本 Skill 依附的 AI 工具里排查 (｡•́︿•̀｡)～")
    # 刊源窗口未翻完的，单独点名（这是"没查全"，与"失败"不同）
    partial = [c for c in coverage if c.get("status") == "partial"]
    if partial:
        text += "\n窗口未翻完（不得视为已查完）：" + "、".join(
            f"{c.get('name', c['source'])}（{c.get('error', '')}）" for c in partial) + "。"
    if partial and not failed_by_src:
        text += ("\n要解决这个连接问题，"
                 "请回到本 Skill 依附的 AI 工具里排查 (｡•́︿•̀｡)～")
    return text


def date_line(card: dict) -> str:
    """投稿 / 在线公开 / 见刊 三栏。

    规则（SKILL §12）：**取不到就写「未取得」**，
    不得用接收年份、索引日期或抓取日期冒充首次公开。
    """
    d = card.get("dates") or {}
    def show(v):
        return v if v else "未取得"
    return ("投稿：%s｜在线公开：%s｜见刊：%s"
            % (show(d.get("submission")), show(d.get("online")), show(d.get("issue"))))


def render_packet(packet: dict, greeting: str = "") -> str:
    """渲染推送文本。

    **写不出竞争关系的候选按篇丢弃，不整批拒收**（SKILL §13.2「没有这一条就不进候选」）：
    原先只要有一篇缺中文概述/竞争解释就 raise，后果是审核时漏填一条理由
    → 用户当天**什么都收不到**，而且看起来像"今天没有新文章"。
    按篇隔离才能既挡住噪音、又不让一次笔误吞掉整轮推送；被拦下的篇数会显式写出。
    """
    p = packet["project"]
    usable, blocked = [], []
    for c in packet["cards"]:
        if not (chinese(c.get("tl_dr_zh")) and chinese(c.get("reason_zh"))):
            blocked.append(c)
            continue
        # `is_competitor` 的**自相矛盾**必须拦下（SKILL §12）：
        # "威胁档高"与"非竞争"不能同时成立——否则"显式标注非竞争"就变成了
        # 一个可以随便贴、机器也读不到的标签。第四轮复测点名这个字段原先无处可放。
        if c.get("is_competitor") is False and str(c.get("threat") or "").startswith("高"):
            blocked.append(c)
            continue
        usable.append(c)
    lines = [f"【{p['name']}｜阶段雷达】", f"检索时间：{packet['created_at']}"]
    if packet.get("note"):
        lines.append(packet["note"])
    if not usable:
        # **"审核判定无关"与"窗口内没有"是两件事，文案不得混为一谈。**
        # 只按 `blocked`（字段缺失）判断会漏掉"候选全被按篇丢弃"的情形——
        # 那时 cards 已被清空、blocked 也是空，就会错说成"今日暂未发现"，
        # 而事实是**查到了、判定与本课题无关**（SKILL §13.2 与 §12 同源）。
        n_dropped = len(packet.get("dropped") or [])
        if blocked or n_dropped:
            n = len(blocked) + n_dropped
            why = ("说不出与本课题的具体关系" if n_dropped else "中文字段缺失")
            lines += ["", "本轮 %d 篇候选%s，已全部拦截、未推送。" % (n, why),
                      "", coverage_text(packet["coverage"])]
        else:
            lines += ["", greeting, "", coverage_text(packet["coverage"])]
        return "\n".join(x for x in lines if x)
    lines.append("说明：候选圈需结合全文复核；不是标题一命中就宣布被抢发。")
    for idx, card in enumerate(usable, 1):
        lines += ["", f"#{idx} {card['title']}",
                  f"TL;DR（这篇文章做了什么）：{card['tl_dr_zh']}"]
        if card.get("caveat"):
            lines.append(f"⚠️ {card['caveat']}")
        lines += [f"为什么推你：{card['reason_zh']}",
                  f"候选圈：{card['hit_circle']}｜威胁：{card.get('threat', '待复核')}",
                  date_line(card),
                  f"{card['kind']}｜{'、'.join(card['source_names'])}",
                  f"链接：{card['url']}"]
    # **被按篇丢弃的候选也必须计数**：它们是"查到了、判定与本课题无关"，
    # 不是"没有"。只统计 `blocked`（字段缺失）会让用户以为一篇没拦。
    n_dropped = len(packet.get("dropped") or [])
    n_extra = len(blocked) + n_dropped
    if n_extra:
        lines += ["", "（另有 %d 篇候选说不出与本课题的具体关系，已被拦截、未推送。）"
                  % n_extra]
    lines += ["", coverage_text(packet["coverage"]),
              "回到本产品的 AI 对话里给文章打分：对第 N 篇回复「N 符合」「N 不符合」"
              "或「N 加大类似」。",
              "每日窗口从上次成功位置接着查；已推 ID 与别名均去重。"]
    return "\n".join(x for x in lines if x)


def write_outbox(packet: dict, directory: Path = Path("data/outbox")) -> Path:
    directory = directory / packet["project_identity"]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "latest.json"
    path.write_text(json.dumps(packet, ensure_ascii=False, indent=2), encoding="utf-8")
    # **另存一份"审核前基准"**（SKILL §13.4）。
    # 丢弃的兜底推断要拿"审核前的全量候选"做比对；但 §13.1.1 又要求审核产物
    # 写回同一份 `latest.json`——**若基准也读 `latest.json`，它早已被覆盖，
    # 比对永远是空集，兜底形同虚设**（第五轮复测点名这处没说清）。
    # 只在"刚取到候选"时写：已审核过的批次（reviewed=True）不覆盖基准。
    if not packet.get("reviewed"):
        (directory / "baseline.json").write_text(
            json.dumps({"cards": packet.get("cards") or []},
                       ensure_ascii=False, indent=2),
            encoding="utf-8")
    return path
