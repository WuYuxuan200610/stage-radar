# -*- coding: utf-8 -*-
"""会话式阶段产出落盘（README §3.4 / SKILL §3.5）。

**为什么需要它**：README 承诺——「选题中」「定题设计实验」这两个会话阶段的产出
**会特地写成文件存下来**，用户搁置几天回来说一句「继续 <课题> 的选题」就能接着走，
**不用翻历史、也不用复述**。

这条链路此前**只有规格、没有实现**：主档只有结论（`stage_evidence` /
`previously_confirmed_profile`），没有「上次聊到哪、铺了哪些候选方向、下一步等你做什么」。
宿主聊天记录一旦被截断或换会话，恢复就断了。

**落盘位置**：`data/notes/<project_id>.json`（跟在主档同级的 `data/` 下）

**结构（与 SKILL §3.5 写死的一致）**：
```json
{
  "project_id": "raft-applications",
  "stage": "topic_selection",
  "updated_at": "2026-11-25T10:00:00+08:00",
  "summary": "一句话说明这次聊到哪",
  "items": [{"label": "方向名", "why": "为什么值得做", "evidence": "支撑文献 / 缺口"}],
  "next_actions": ["等你和导师确认后再定题"],
  "history": [{"at": "...", "summary": "..."}]
}
```

`history` 是追加的，**不覆盖**——这样"上次、上上次"都还在，恢复时不至于只剩一句话。
"""
from __future__ import annotations

import io
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))

#: 只有这两个阶段需要落盘（README §3.4 写死）
PERSIST_STAGES = ("topic_selection", "design")

MAX_HISTORY = 20


def _now() -> str:
    return datetime.now(TZ).isoformat()


def notes_dir(data_dir) -> Path:
    return Path(data_dir) / "notes"


def note_path(data_dir, project_id: str) -> Path:
    return notes_dir(data_dir) / ("%s.json" % project_id)


def write_note(data_dir, project_id: str, summary: str, items=None,
               next_actions=None, stage: str = "") -> Path:
    """写入/更新会话产出。

    - `summary` 为空 → 直接报错（不允许写空产出，否则"恢复"时等于没存）。
    - `history` 追加，最多保留 `MAX_HISTORY` 条。
    """
    if not summary or not summary.strip():
        raise ValueError("summary 不得为空——空产出会让『继续 …』恢复到一片空白")

    path = note_path(data_dir, project_id)
    notes_dir(data_dir).mkdir(parents=True, exist_ok=True)

    old = read_note(data_dir, project_id) or {}
    history = list(old.get("history") or [])
    if old.get("summary"):
        history.append({"at": old.get("updated_at", ""), "summary": old["summary"]})
    history = history[-MAX_HISTORY:]

    doc = {
        "project_id": project_id,
        "stage": stage or old.get("stage", ""),
        "updated_at": _now(),
        "summary": summary.strip(),
        "items": list(items or []),
        "next_actions": list(next_actions or []),
        "history": history,
    }
    tmp = path.with_suffix(".json.tmp")
    io.open(tmp, "w", encoding="utf-8").write(
        json.dumps(doc, ensure_ascii=False, indent=2))
    os.replace(tmp, path)
    return path


def read_note(data_dir, project_id: str):
    """读回会话产出；没有则返回 None（**不抛异常**——首次运行时本来就没有）。"""
    path = note_path(data_dir, project_id)
    if not path.exists():
        return None
    try:
        return json.load(io.open(path, encoding="utf-8"))
    except (ValueError, OSError):
        return None


def resume_brief(data_dir, project_id: str) -> str:
    """给「继续 <课题> 的选题」用的恢复简报。

    **不得要求用户复述**（SKILL §3.5）——没有落盘时也要明确说"没有记录"，
    而不是假装记得、更不是让用户自己翻历史。
    """
    doc = read_note(data_dir, project_id)
    if not doc:
        return ("课题 `%s` 没有会话产出记录（可能是首次，或产出从未落盘）。\n"
                "请告诉我这次想做什么，我从头开始。" % project_id)

    out = ["## %s · 上次聊到哪" % project_id]
    if doc.get("stage"):
        out.append("- 阶段：%s" % doc["stage"])
    out.append("- 时间：%s" % doc.get("updated_at", "未知"))
    out.append("- 上次：%s" % doc.get("summary", ""))
    if doc.get("items"):
        out.append("\n### 已铺开的候选方向")
        for it in doc["items"]:
            out.append("- **%s** — %s%s" % (
                it.get("label", ""), it.get("why", ""),
                ("（依据：%s）" % it["evidence"]) if it.get("evidence") else ""))
    if doc.get("next_actions"):
        out.append("\n### 等你决定")
        for a in doc["next_actions"]:
            out.append("- %s" % a)
    if doc.get("history"):
        out.append("\n### 更早的进展（%d 条）" % len(doc["history"]))
        for h in doc["history"][-3:]:
            out.append("- %s：%s" % (h.get("at", "")[:16], h.get("summary", "")))
    return "\n".join(out)
