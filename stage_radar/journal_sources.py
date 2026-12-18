"""刊源检索：按 ISSN 逐刊查 Crossref。

这是补上的那块缺口——之前刊源只存在于 App 与 SKILL.md，
真正每天跑推送的 Python 管线完全没接，于是每天只查 Europe PMC。

设计要点（都是踩过的坑或硬规则）：
- 一个刊 = 一个 ISSN = 一条独立记录。不把某本主刊当成整个系列。
- 时间窗用 Crossref 的 created 时间戳（from-created-date / until-created-date，不带 Z），
  它记录"这条 DOI 什么时候入库"，是判断"新出现"最靠前的信号。
- 翻页跟随 next-cursor；游标缺失/重复/某页失败/达页上限，都记入 coverage 并标明未完整覆盖，
  绝不把没翻完的窗口说成"已查完"。
- 逐刊记录成功/失败与条数，失败 ≠ 查无。
"""
from pathlib import Path

import requests

from . import net

CATALOG = Path(__file__).resolve().parent.parent / "sources_catalog.json"
CROSSREF = "https://api.crossref.org/journals/{issn}/works"
UA = "stage-radar/0.5 (mailto:stage-radar@example.org)"
PAGE_SIZE = 50
MAX_PAGES = 12          # 单刊单窗口页上限；到顶就如实报告"未完整覆盖"
TIMEOUT = 40


def load_catalog():
    import json
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def enabled_journals(catalog=None, only_ids=None):
    """默认启用集合：audit=CROSSREF_OK 且 defaultOn。only_ids 可指定课题级增减。"""
    catalog = catalog or load_catalog()
    out = []
    for j in catalog["journals"]:
        if j.get("audit") != "CROSSREF_OK":
            continue
        if only_ids is not None:
            if j["id"] not in only_ids:
                continue
        elif not j.get("defaultOn"):
            continue
        out.append(j)
    return out


def strip_markup(raw):
    if not raw:
        return ""
    import re
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", raw)).strip()


def _date_from(parts):
    """Crossref date-parts -> ISO 字符串（可能只有年到月）。"""
    if not parts:
        return ""
    p = parts[0]
    if not p:
        return ""
    if len(p) >= 3:
        return f"{p[0]:04d}-{p[1]:02d}-{p[2]:02d}"
    if len(p) == 2:
        return f"{p[0]:04d}-{p[1]:02d}"
    return f"{p[0]:04d}"


def _to_paper(item, journal):
    titles = item.get("title") or []
    title = titles[0] if titles else ""
    if not title:
        return None
    doi = (item.get("DOI") or "").strip()
    online = _date_from((item.get("published-online") or {}).get("date-parts"))
    issued = _date_from((item.get("published") or {}).get("date-parts"))
    printed = _date_from((item.get("published-print") or {}).get("date-parts"))
    created = (item.get("created") or {}).get("date-time", "")
    publication_date = online or issued or created[:10]
    return {
        "id": doi or title,
        "doi": doi,
        "title": title,
        "abstract": strip_markup(item.get("abstract")),
        "date": publication_date,
        # 三个日期分开存，后面出卡片时不许互相冒充
        "submission_date": "",                 # Crossref 一般拿不到 received，留空，由 JATS 补齐
        "publication_date": publication_date,
        "publication_date_kind": "electronic" if online else ("issued" if issued else "created"),
        "issue_date": printed,
        "created": created,
        "journal": journal["name"],
        "journal_id": journal["id"],
        "url": f"https://doi.org/{doi}" if doi else "",
        "source": f"crossref:{journal['id']}",
        "source_type": "journal",
    }


def fetch_journal(journal, since, until, query_title=None):
    """单刊单窗口。返回 (items, coverage_entry)。

    **offset 翻页触顶时不得"按时间前缀推进"**（SKILL §14.7⑧）。
    Crossref 的 offset **不对应任何时间点**，按前缀推进等于静默丢掉剩下的几百条。
    这里的做法：**触顶就把窗口切小重取**（一次一级，切成两半），
    切到 **1 天**仍触顶才如实标 `unavailable` 并记 `uncoverable_day`。
    只切一级是为了**不让一次运行把请求数炸开**——下一轮会继续切。
    """
    items, cov = _fetch_journal_once(journal, since, until, query_title)
    if cov.get("status") != "partial":
        return items, cov

    span = _span_days(since, until)
    if span <= 1:
        # 已经切到单日还触顶：如实说这一天没查全，**不得**假装覆盖了
        cov = dict(cov)
        cov["status"] = "unavailable"
        cov["uncoverable_day"] = since
        cov["error"] = "%s 单日仍触顶（%s），该日不计入已覆盖" % (
            since, cov.get("error") or "")
        return items, cov

    mid = _mid_date(since, until)
    a_items, a_cov = _fetch_journal_once(journal, since, mid, query_title)
    b_items, b_cov = _fetch_journal_once(journal, mid, until, query_title)
    seen_ids = set()
    merged = []
    for it in list(a_items) + list(b_items):
        k = it.get("id") or it.get("doi")
        if k in seen_ids:
            continue
        seen_ids.add(k)
        merged.append(it)

    unavail = [c for c in (a_cov, b_cov) if c.get("status") == "unavailable"]
    partials = [c for c in (a_cov, b_cov) if c.get("status") == "partial"]
    errs = [c for c in (a_cov, b_cov) if c.get("status") == "error"]
    if errs:
        status, err = "error", "切窗后仍有失败：" + str(errs[0].get("error"))
    elif partials:
        status, err = "partial", "已切窗一半，仍有半段未翻完（共 %s 条）" % cov.get("count")
    elif unavail:
        status, err = "unavailable", "该刊存在单日超量的日子：%s" % unavail[0].get("uncoverable_day")
    else:
        status, err = "ok", None
    return merged, {"source": f"crossref:{journal['id']}", "status": status,
                    "count": len(merged), "name": journal["name"], "error": err,
                    "split_window": True,
                    # **Crossref 的 offset 不对应任何时间点**：这类"没扫完"
                    # 不得参与 `cursor_fetch` 的前缀计算（否则一本刊会把整个课题冻住）。
                    # 它仍如实计入"本轮未覆盖"（§14.7⑧）。
                    "no_time_prefix": True}


def _span_days(since, until) -> int:
    from datetime import datetime
    a = datetime.strptime(since[:10], "%Y-%m-%d")
    b = datetime.strptime(until[:10], "%Y-%m-%d")
    return (b - a).days


def _mid_date(since, until) -> str:
    from datetime import datetime, timedelta
    a = datetime.strptime(since[:10], "%Y-%m-%d")
    b = datetime.strptime(until[:10], "%Y-%m-%d")
    return (a + timedelta(days=(b - a).days // 2)).strftime("%Y-%m-%d")


def _fetch_journal_once(journal, since, until, query_title=None):
    """单刊单窗口，只翻一遍（不切窗）。"""
    url = CROSSREF.format(issn=journal["issn"])
    filt = f"from-created-date:{since},until-created-date:{until},type:journal-article"
    cursor = "*"
    seen_cursors = set()
    items, pages = [], 0
    while True:
        params = {
            "filter": filt, "rows": PAGE_SIZE, "cursor": cursor,
            "sort": "created", "order": "desc",
            "select": "DOI,title,abstract,author,container-title,created,published,published-online,published-print,type",
            "mailto": "stage-radar@example.org",
        }
        if query_title:
            params["query.title"] = query_title
        r = net.get(url, params=params, headers={"User-Agent": UA}, timeout=TIMEOUT)
        if r.status_code != 200:
            return items, {"source": f"crossref:{journal['id']}", "status": "error",
                           "error": f"HTTP {r.status_code}", "name": journal["name"]}
        msg = r.json().get("message", {})
        batch = msg.get("items") or []
        pages += 1
        if not batch:
            break
        for it in batch:
            p = _to_paper(it, journal)
            if p:
                items.append(p)
        total = msg.get("total-results", 0)
        if total and len(items) >= total:
            break
        if pages >= MAX_PAGES:
            return items, {"source": f"crossref:{journal['id']}", "status": "partial",
                           "count": len(items), "name": journal["name"],
                           "no_time_prefix": True,
                           "error": f"达到 {MAX_PAGES} 页上限，窗口未翻完（共 {total} 条）"}
        nxt = msg.get("next-cursor")
        if not nxt or nxt in seen_cursors:
            status = "ok" if len(items) >= total else "partial"
            err = None if status == "ok" else f"分页游标{'重复' if nxt in seen_cursors else '缺失'}，窗口未翻完（已取 {len(items)}/{total}）"
            return items, {"source": f"crossref:{journal['id']}", "status": status,
                           "count": len(items), "name": journal["name"], "error": err}
        seen_cursors.add(nxt)
        cursor = nxt
    return items, {"source": f"crossref:{journal['id']}", "status": "ok",
                   "count": len(items), "name": journal["name"]}


def search(project, since, until, journal_ids=None, query_title=None, progress=None):
    """遍历已启用刊源。返回 (items, coverage_list)。

    journal_ids=None 时用默认启用集合；课题级增减由调用方传集合进来。
    """
    items, coverage = [], []
    for j in enabled_journals(only_ids=journal_ids):
        try:
            got, cov = fetch_journal(j, since, until, query_title=query_title)
        except Exception as e:                     # 网络/解析异常：记失败，不当作查无
            coverage.append({"source": f"crossref:{j['id']}", "status": "error",
                             "error": f"{type(e).__name__}: {e}"[:120], "name": j["name"]})
            continue
        items.extend(got)
        coverage.append(cov)
        if progress:
            progress(j, cov)
    return items, coverage
