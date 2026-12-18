# -*- coding: utf-8 -*-
"""把主入口与 references/ 拼成单文件分发版 dist/SKILL.full.md。"""
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent.parent
    main = (root / "SKILL.md").read_text(encoding="utf-8").rstrip()
    # 单文件版说明：文中 references/*.md 指向的章节已全部拼接在文末
    note = ("> **单文件分发版说明**：本文件已把 `references/` 的全部内容拼接在文末；"
            "文中 `references/*.md` 指向的章节可直接在本文件内按标题搜索。\n")
    if main.startswith("---\n"):
        end = main.find("\n---\n", 4)
        if end != -1:
            main = main[: end + 5] + "\n" + note + main[end + 5 :].lstrip("\n")
    parts = [main]
    for r in sorted((root / "references").glob("*.md")):
        parts.append(r.read_text(encoding="utf-8").rstrip())
    out = root / "dist" / "SKILL.full.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    print("生成: %s (%d 字符)" % (out, len(out.read_text(encoding="utf-8"))))


if __name__ == "__main__":
    main()
