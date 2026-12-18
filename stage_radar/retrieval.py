"""检索适配层：欧洲 PMC / PubMed / bioRxiv / medRxiv / RSS。

统一返回 dict 列表，字段：id/title/abstract/date/url/source/source_type。
避免把已组合的查询再包一层 TITLE:"..."。
"""
import re

import requests

from . import net


def split_queries(text):
    """把查询文本拆成去重后的词/短语。"""
    terms = re.findall(r"[\w\u4e00-\u9fff-]+", text or "")
    return list(dict.fromkeys(terms))


def europepmc_query(query, n=50, since=None, until=None):
    """欧洲 PMC REST：完整查询表达式（已组合好则不再包 TITLE）。

    时间窗必须写进 query（FIRST_PDATE），不能用 fromPubDate 参数——
    实测该参数被欧洲 PMC **静默忽略**：加与不加，hitCount 与返回日期范围完全相同。
    那会导致每天拿到的都是同一批按相关度排序的旧结果，新文章可能根本不在前 N 条里，
    系统却照样报"今日暂无新文章"。同时显式 sort_date:y 保证按时间倒序。
    """
    expr = query
    if since:
        import datetime as _dt
        upper = until or _dt.date.today().isoformat()
        expr = f"({query}) AND FIRST_PDATE:[{since} TO {upper}]"
    expr = f"{expr} sort_date:y"
    params = {"query": expr, "format": "json", "pageSize": n, "resultType": "core"}
    r = net.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                params=params, timeout=30)
    r.raise_for_status()
    out = []
    for item in r.json().get("resultList", {}).get("result", []):
        out.append({
            "id": item.get("id", ""),
            "doi": item.get("doi", ""),
            "title": item.get("title", ""),
            "abstract": item.get("abstractText", ""),
            "date": item.get("firstPublicationDate", ""),
            "url": f"https://europepmc.org/article/{item.get('source', '').upper()}/{item.get('id', '')}",
            "source": "europepmc",
            "source_type": item.get("pubType", ""),
        })
    return out


def pubmed_query(ids):
    """PubMed：按 ID 拉取标题/摘要。"""
    out = []
    if not ids:
        return out
    # 走 net.get：一是拿到重试，二是拿到按主机限速（原来直连 requests，
    # 既无限速也无重试 —— PubMed 偶发失败即源于此）。
    r = net.get(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
        params={"db": "pubmed", "id": ",".join(str(i) for i in ids), "retmode": "json"},
        timeout=30,
    )
    r.raise_for_status()
    for uid, doc in r.json().get("result", {}).items():
        if uid == "uids":
            continue
        out.append({
            "id": uid,
            "title": doc.get("title", ""),
            "date": doc.get("pubdate", ""),
            "source": "pubmed",
            "source_type": "journal",
        })
    return out


