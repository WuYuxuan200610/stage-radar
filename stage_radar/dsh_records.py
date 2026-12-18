"""从 DSH v4 zstd 会话记录迁移真实课题事实（只读，不覆盖已有主档）。"""
import json
from pathlib import Path


def read_dsh_records(session_path: Path):
    """读取 DSH v4 zstd 会话记录，过滤真实 source.kind=='user' 消息。

    惰性 import zstandard，未安装时给出明确提示而不是静默失败。
    """
    try:
        import zstandard as zstd
    except ImportError as e:
        raise RuntimeError("需要 zstandard 库读取 DSH v4 zstd 记录") from e
    with open(session_path, "rb") as f:
        dctx = zstd.ZstdDecompressor()
        text = dctx.stream_reader(f).read().decode("utf-8", errors="replace")
    records = []
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("source", {}).get("kind") == "user":
            records.append(rec)
    return records


def user_texts(records):
    """提取用户消息文本（带 seq），供迁移课题事实。"""
    out = []
    for rec in records:
        msg = rec.get("message") or rec.get("content") or {}
        text = msg.get("content") or msg.get("text") or ""
        if isinstance(text, list):
            text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
        if text:
            out.append({"seq": rec.get("seq"), "text": text})
    return out
