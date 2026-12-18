"""平台类来源：PubMed / bioRxiv / medRxiv / OpenAlex / arXiv / ChemRxiv。

为什么补这一块：SKILL §9 早就把预印本(bioRxiv/medRxiv)列为反抢发的第一优先级，
但**运行的 Python 管线从来没接过**——每天只查 Europe PMC + 期刊。
而预印本是抢发信号**最早出现**的地方：论文先挂预印本，几个月后才正式见刊。
盯着期刊 = 只看已经发生的事；盯预印本才叫预警。

三个来源都已于 2026-11-17 真实探测通过：
  PubMed  E-utilities  count=28（窗口内）
  bioRxiv /details    total=6891（30 天，每页 30，必须分页）
  medRxiv /details    total=1868

统一约定（与 journal_sources 一致）：
- 返回 (items, coverage)，逐源如实报告状态；
- 失败 ≠ 查无；翻页没跑完要标明"未完整覆盖"；
- 论文 dict 带 doi，便于跨源去重。
"""
import re
import xml.etree.ElementTree as ET

import requests

from . import net

UA = {"User-Agent": "stage-radar/0.5 (mailto:stage-radar@example.org)"}
TIMEOUT = 40
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
PREPRINT_API = "https://api.biorxiv.org/details/{server}/{start}/{end}/{cursor}"
PREPRINT_PAGE = 30
PREPRINT_MAX_PAGES = 40      # 单源单窗口页上限；到顶就如实报告未完整覆盖


def _strip(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


# ── PubMed ──────────────────────────────────────────────────
def fetch_pubmed(query, since, until, retmax=100):
    """E-utilities：esearch 拿 ID，efetch 拿标题/摘要/日期/DOI。

    PubMed 支持服务端日期窗（datetype=pdat），不需要客户端过滤。
    """
    try:
        r = net.get(f"{EUTILS}/esearch.fcgi", params={
            "db": "pubmed", "term": query, "datetype": "pdat",
            "mindate": since, "maxdate": until, "retmode": "json", "retmax": retmax,
        }, headers=UA, timeout=TIMEOUT)
        r.raise_for_status()
        ids = r.json().get("esearchresult", {}).get("idlist", [])
    except Exception as e:
        return [], {"source": "pubmed", "status": "error", "error": f"{type(e).__name__}: {e}"[:120]}
    if not ids:
        return [], {"source": "pubmed", "status": "ok", "count": 0}

    try:
        r = net.get(f"{EUTILS}/efetch.fcgi", params={
            "db": "pubmed", "id": ",".join(ids), "retmode": "xml",
        }, headers=UA, timeout=TIMEOUT)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as e:
        return [], {"source": "pubmed", "status": "error",
                    "error": f"efetch {type(e).__name__}: {e}"[:120]}

    items = []
    for art in root.findall(".//PubmedArticle"):
        pmid = art.findtext(".//PMID") or ""
        title = _strip(art.findtext(".//ArticleTitle") or "")
        if not title:
            continue
        abstract = " ".join(_strip(a.text) for a in art.findall(".//Abstract/AbstractText"))
        doi = ""
        for eid in art.findall(".//ArticleIdList/ArticleId"):
            if eid.get("IdType") == "doi":
                doi = (eid.text or "").strip().lower()
        # 日期：优先 ArticleDate（电子版），退回 PubDate（见刊）
        date = ""
        ad = art.find(".//ArticleDate")
        if ad is not None:
            y, m, dd = ad.findtext("Year"), ad.findtext("Month"), ad.findtext("Day")
            if y:
                date = f"{y}-{(m or '01').zfill(2)}-{(dd or '01').zfill(2)}"
        if not date:
            pd = art.find(".//JournalIssue/PubDate")
            if pd is not None and pd.findtext("Year"):
                date = f"{pd.findtext('Year')}-{pd.findtext('Month') or '01'}-01"
        items.append({
            "id": pmid, "doi": doi, "title": title, "abstract": abstract,
            "date": date, "submission_date": "", "publication_date": date,
            "publication_date_kind": "electronic" if ad is not None else "issued",
            "issue_date": "",
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "",
            "source": "pubmed", "source_type": "journal",
        })
    return items, {"source": "pubmed", "status": "ok", "count": len(items)}


# ── bioRxiv / medRxiv ───────────────────────────────────────
def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _day_chunks(since, until, days=1):
    """把窗口切成若干小段。bioRxiv 单窗口量大（7 天约 1700 条），
    不分段会撞页上限而漏数据——实测 7 天窗口 1682 条只取到 1200 条。"""
    import datetime as _dt
    try:
        s, u = _dt.date.fromisoformat(since), _dt.date.fromisoformat(until)
    except Exception:
        return [(since, until)]
    if (u - s).days <= days:
        return [(since, until)]
    out, cur = [], s
    while cur <= u:
        end = min(cur + _dt.timedelta(days=days - 1), u)
        out.append((cur.isoformat(), end.isoformat()))
        cur = end + _dt.timedelta(days=1)
    return out


def _fetch_preprint_chunk(server, since, until):
    cursor, pages, items = 0, 0, []
    total = None
    while True:
        try:
            r = net.get(PREPRINT_API.format(server=server, start=since, end=until, cursor=cursor),
                             headers=UA, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            return items, total, False, f"{type(e).__name__}: {e}"[:100]

        msg = (data.get("messages") or [{}])[0]
        if total is None:
            total = _int(msg.get("total"))
        coll = data.get("collection") or []
        pages += 1
        if not coll:
            break
        for it in coll:
            title = _strip(it.get("title") or "")
            if not title:
                continue
            doi = (it.get("doi") or "").strip().lower()
            items.append({
                "id": doi or title, "doi": doi, "title": title,
                "abstract": _strip(it.get("abstract") or ""),
                "date": it.get("date", ""), "submission_date": "",
                "publication_date": it.get("date", ""),
                "publication_date_kind": "preprint", "issue_date": "",
                "url": f"https://www.{server}.org/content/{doi}" if doi else "",
                "source": server, "source_type": "preprint",
                "category": it.get("category", ""),
            })
        if total and len(items) >= total:
            break
        if pages >= PREPRINT_MAX_PAGES:
            return items, total, False, f"达到 {PREPRINT_MAX_PAGES} 页上限（共 {total} 条）"
        if len(coll) < PREPRINT_PAGE:
            break
        cursor += PREPRINT_PAGE
    complete = (not total) or len(items) >= total
    return items, total, complete, None


def fetch_preprint(server, since, until):
    """bioRxiv / medRxiv 的 /details 接口，**按天分段**取全。

    两个坑都要防：
    - 接口只按日期区间返回，没有主题检索参数 → 必须整窗拉回再做本地主题过滤；
    - 单窗口量大（7 天约 1700 条）→ 不分段会撞页上限，静默漏数据。
    因此按天切段，逐段取全；任一段没取全，整体标为 partial 并写明是哪一段。
    """
    all_items, incomplete, fetched_total = [], [], 0
    # **连续已扫完前缀**：从窗口起点算起、一路没断的最后一个完整扫完的日期。
    # 为什么需要它：bioRxiv 在长窗口必然触顶（页数/时长上限），若因此就让游标原地不动，
    # 就形成"第三扇静默冻结的门"（SKILL §9.3 规则 3b）。
    # 有它才能把游标推进到"确实扫完了"的地方，剩下的进下轮补扫。
    complete_through = None
    for seg_from, seg_to in _day_chunks(since, until, days=1):
        items, total, complete, err = _fetch_preprint_chunk(server, seg_from, seg_to)
        all_items.extend(items)
        fetched_total += len(items)
        if complete:
            if not incomplete:          # 之前没断过，前缀才能继续往后延
                complete_through = seg_to
        else:
            incomplete.append(f"{seg_from}（{err or '未取全'}，已取 {len(items)}/{total}）")
    if incomplete:
        return all_items, {"source": server, "status": "partial", "count": len(all_items),
                           "fetched": fetched_total,
                           "complete_through": complete_through,
                           "error": "分段未取全：" + "；".join(incomplete[:3]) +
                                    (f" 等 {len(incomplete)} 段" if len(incomplete) > 3 else "")}
    return all_items, {"source": server, "status": "ok", "count": len(all_items),
                       "fetched": fetched_total}


# ── OpenAlex / arXiv / ChemRxiv ────────────────────────────
OPENALEX = "https://api.openalex.org/works"
ARXIV_API = "http://export.arxiv.org/api/query"
CHEMRXIV_PREFIX = "https://api.crossref.org/prefixes/10.26434/works"


def _openalex_abstract(w):
    """OpenAlex 的摘要存成倒排索引 {词: [位置,...]}，还原成正文。"""
    inv = w.get("abstract_inverted_index")
    if not isinstance(inv, dict) or not inv:
        return ""
    pos = {}
    for word, positions in inv.items():
        for p in positions:
            try:
                pos[int(p)] = word
            except (TypeError, ValueError):
                pass
    return " ".join(pos[i] for i in sorted(pos))


# **非研究类型白名单式排除**（SKILL §14.11E）：这些不是"论文"，是元数据/评议/行政记录。
# 实测不滤时 OpenAlex 会把 `Review for …`、`Decision letter for …`、
# `Author response for …`（同行评议附件）当成论文推进候选。
_OPENALEX_SKIP_TYPES = {
    "paratext", "peer-review", "grant", "dataset", "decision", "erratum",
    "editorial", "supplementary-materials", "libguides", "other", "reference-entry",
}
_PEER_ARTIFACT = __import__("re").compile(
    r"^(review for|decision letter for|author response for|reviewer report|"
    r"editor'?s? (summary|assessment)|referee report)\b", __import__("re").I)


def _err(name, e):
    return [], {"source": name, "status": "error", "error": f"{type(e).__name__}: {e}"[:120]}


# 过滤用的停用词：这些词在标题里出现**不能**算命中主题
_STOP = {"and", "or", "the", "for", "with", "from", "into", "via", "using", "based",
         "study", "studies", "new", "novel", "toward", "towards", "their", "its",
         "effect", "effects", "role", "roles", "analysis", "review", "insight",
         # 以下为补齐：原表缺这些功能词，而它们长度为 2、会漏进词元，
         # 实测查询 "role of capping analysis" 曾靠标题里的一个 `of` 通过。
         "of", "in", "on", "to", "by", "at", "as", "is", "are", "be", "was", "were",
         "an", "or", "than", "this", "that", "these", "those", "not", "no",
         "can", "may", "use", "used", "uses", "via", "per", "non"}

# **弱词表**：可以参与命中，但**不能单独代表一个多词主题**。分三类：
#   ① 泛词：任何课题都常见的填充词（enzyme / role / analysis …）；
#   ② 2 字母词：`pe`、`sp` 这类本身无法判别；
#   ③ 短歧义词：`pet`、`spr`、`gel`、`cap` —— 实测 `cap` 单查会命中
#      "Sub-5% Cap Rate"、棒球帽、《Cap. 5》。
# **注意：判"弱"只看这张表，不按词长**——`raft`、`cap1`、`crispr` 虽短但有判别力。
# 实测（第七轮）：查询 `capping enzyme` 若允许只靠 `enzyme` 命中，
# bioRxiv 单日 24 条候选 24/24 都只靠 enzyme、最终 34 张卡 0 相关。
# 注意：判"泛"只看这张表，**不按词长**——`cap`、`pe`、`spr`、`raft` 虽短但很有判别力。
_GENERIC = {
    "enzyme", "enzymes", "gene", "genes", "protein", "proteins", "cell", "cells",
    "study", "studies", "effect", "effects", "role", "roles", "analysis", "review",
    "insight", "method", "methods", "system", "systems", "mechanism", "mechanisms",
    "structure", "structures", "function", "functions", "activity", "activities",
    "expression", "regulation", "pathway", "pathways", "model", "models",
    "design", "designs", "application", "applications", "novel", "human", "mouse",
    # 短歧义词
    "pe", "pet", "spr", "gel", "cap", "caps", "array", "arrays", "assay", "assays",
    # **通用形容词**：几乎任何标题都可能带它们，单独命中毫无判别力。
    # 事故（2026-11-28）：工程卖点 "high efficiency capping" 生成的查询里，
    # `high` 单独命中 bioRxiv 当日 413 条中的精神病 MRI、风扇服装、城市排名等无关论文。
    "high", "low", "higher", "lower", "highest", "lowest",
    "efficient", "efficiency", "efficiencies", "effective", "enhanced", "improved",
    "rapid", "fast", "slow", "simple", "direct", "facile", "versatile", "robust",
    "programmable", "scalable", "sustainable", "advanced", "smart", "powerful",
    "flexible", "general", "universal", "precise", "accurate", "sensitive",
    "selective", "specific", "stable", "strong", "weak", "large", "small",
    "better", "best", "optimal", "optimized", "engineered",
    # 结构性泛词：查询里的复合词（polymerization-induced self-assembly）拆出来的
    # assembly/self/induced 单独命中毫无判别力——实测它们放行了基因组组装、
    # 衣壳组装、P-body 组装、核苷酸序列等无关论文。
    "assembly", "assemblies", "self", "induced", "sequence", "sequences",
    "defined", "conjugate", "conjugates", "guided", "editing",
    "determinants", "alternative", "alternatives", "mediated", "dependent",
}

# **镜像词不再硬挡（2026-11-27 用户定）**。
#
# 曾经这里有一张 `_MIRROR` 表，把 `decapping`/`uncapping` 从 `capping` 的命中里排除，
# 依据是第六轮复测"bioRxiv 该窗口 3 条 capping 命中全是去帽、真阳性 0 条"。
#
# **那条依据只证明"词元层分不清"，不证明"去帽与加帽无关"。**
# 实际上：**去帽和加帽是同一个战场**——做去帽的人就是你的对手，
# 你在抢"加帽"，他发表一篇"去帽机制"，对你的课题是必须知道的事。
# 硬挡掉，等于把**最该看的对手**挡在门外，换来的是"推送干净一点"。
#
# **真正的过滤在下一层**：LLM 复核 + 「说不出具体推荐理由就按篇删除」。
# 词元层只负责把明显无关的（超导、星系、气候）挡掉以省 token，**不该替 LLM 做语义判断**。
#
# 同理放宽的还有：`demethylation`↔`methylation`、`depolymerization`↔`polymerization`、
# `dephosphorylation`↔`phosphorylation` 等全部前缀变体。
_MIRROR_DISABLED = True


def _stem(token: str) -> str:
    """粗词干：去掉常见后缀并还原重叠辅音（`capping` → `cap`）。

    为什么必须做：第六轮实测丢掉的那篇正主标题写 **`5' cap`**，
    而查询是 `capping`——**同一概念的两种写法**。不还原词形，
    "措辞不同就丢"这个病就治不好。
    """
    for suf in ("ation", "ition", "ing", "ed", "ion", "es", "s"):
        if token.endswith(suf) and len(token) - len(suf) >= 3:
            base = token[: -len(suf)]
            if len(base) >= 2 and base[-1] == base[-2]:
                base = base[:-1]                     # capp → cap
            return base
    return token


def _word_hit(word: str, hay: str) -> bool:
    """整词匹配（前后不能紧邻字母），用于短词与词干：`cap` 不命中 `capacity`。"""
    import re as _re
    return _re.search(r"(?<![a-z])" + _re.escape(word) + r"(?![a-z])", hay) is not None


def _hit(token: str, hay: str) -> bool:
    """词元是否命中（含词形还原）。

    **不再排除镜像词**（2026-11-27）：`decapping` 命中 `capping` 是**期望行为**——
    去帽与加帽同一战场，交给 LLM 复核判断是否值得推。
    """
    # ① 原词：长词允许子串（含 de-/un-/non- 前缀变体），短词整词
    if len(token) <= 4:
        if _word_hit(token, hay):
            return True
    elif token in hay:
        return True
    # ② 词干：`capping` → `cap`，整词匹配（否则 cap 会命中 capacity）
    st = _stem(token)
    if st != token and len(st) >= 3:
        return _word_hit(st, hay)
    return False


def _title_matches(title: str, query: str, abstract: str = "") -> bool:
    """本地二次过滤（SKILL §9.5 规则 1）。

    **第六轮复测实测证伪了上一版「词元 AND」规则**（原规则要求命中数 ≥ min(2, 词元总数)）：
      - OpenAlex 90 天 12 条被它丢掉 7 条（**假阴性 58%**），丢的含《eIF4E 识别 mRNA 5' cap》
        《FTO 识别 mRNA 5' cap》——**课题正主**，因为标题写 `5' cap`、不写 `capping`；
      - Crossref 6 个源 657 条 → **全 0**；PubMed 1 → 0（`esummary` **没有摘要**，
        AND 退化成"标题里必须同时出现两个词"）；
      - 查询 `PE` 长度 <3 被切掉 → 词元数 0 → 命中"不过滤"分支 → **完全放行**。

    **所以改成「1 个词元即可，但歧义短词需要佐证」**——防抢发场景下，
    **漏掉一篇竞争论文是灾难，多看几篇噪音只是成本**（中文审核本来就要逐篇丢弃）。

    规则（与 SKILL §9.5 第 1 层一致，全链路只用这一套）：
      1. 切词（空白 / 连字符 / 斜杠）→ 去停用词 → 保留长度 ≥2 的词元；
      2. 匹配范围 = **标题**（不看摘要：含摘要时噪音 19 条里有 18 条是摘要偶然命中；
         只看标题后 19→0，唯一相关的那条仍在）；
      3. 长词（≥5）子串命中即可，含前缀变体（`decapping` 命中 `capping`）；
         短词（≤4）必须整词命中；词干（`capping`→`cap`）整词命中亦算；
      4. **保留条件**：单词查询 → 该词元 ≥4 字母；多词查询 → 命中 ≥1 个非泛词；
         命中全部是泛词 → 挡；命中 0 个 → 挡；
      5. 词元总数为 0 → **挡**（旧的"不过滤"分支会把 `PE` 这种全部放进来）；
      6. 调用方必须把"过滤前/过滤后条数"写进报告，让过严**可被发现**。
    """
    # **只用标题匹配（2026-11-25 实测改定）**：含摘要时，19 条候选里 18 条噪音是摘要偶然命中带进来的；
    # 仅按标题匹配后，噪音 19→0，而唯一相关的那条仍在。见 RUN-2026-11-25.md。
    hay = (title or "").lower()
    if not hay.strip():
        return False
    raw = (query or "").replace("-", " ").replace("/", " ").split()
    words = [w.strip("()[]{}:,.;'\"").lower() for w in raw]
    words = [w for w in words if len(w) >= 2 and w not in _STOP]
    if not words:
        return False                                 # 规则 4
    uniq = set(words)
    hits = [w for w in uniq if _hit(w, hay)]
    if not hits:
        return False                                 # 命中 0 个 → 挡

    # 单词查询：该词元必须 ≥4 字母且是强词才留。
    if len(uniq) == 1:
        w = uniq.pop()
        return len(w) >= 4 and w not in _GENERIC

    # 多词查询：**命中 ≥1 个强词即留**。
    # 不要求命中两个：实测「命中 ≥2」会丢掉《Enzymatic mechanism of mRNA
    # cap formation》这类真论文（查询 `capping enzyme`，标题只用到 `cap`）。
    # 但命中全部是弱词时不留——那等于把多词主题退化成搜一个泛词
    # （实测 `capping enzyme` 只靠 `enzyme` 命中：bioRxiv 单日 24 条候选 24/24 全中、
    # 最终 34 张卡 0 相关）。
    return any(len(w) > 2 and w not in _GENERIC for w in hits)


def fetch_openalex(query, since, until, n=50):
    """OpenAlex：标题检索（title.search，禁用 search= 全文检索）+ 出版日期窗。"""
    filt = f"title.search:{query},from_publication_date:{since},to_publication_date:{until}"
    try:
        r = net.get(OPENALEX, params={"filter": filt, "per-page": n,
                                            "mailto": "stage-radar@example.org"},
                         headers=UA, timeout=TIMEOUT)
        r.raise_for_status()
    except Exception as e:
        # **C 类·源不可用**：OpenAlex 无 key 时按共享 IP 的**每日预算**计数，
        # 耗尽后要等 UTC 午夜（实测 retryAfter ≈ 5 小时）。
        # 这不是"这次没取到"，而是"这个源整段时间不可用"——重试毫无意义；
        # 若当成 B 类失败，游标会**整天推不动**（第四扇静默冻结的门）。
        body = ""
        try:
            resp = getattr(e, "response", None)
            body = (getattr(resp, "text", "") or "") if resp is not None else ""
        except Exception:
            body = ""
        # 判据要宽一点：实测 `e.response.text` 常常取不到（异常可能已被上游包装过），
        # 但 OpenAlex 的 429 **就是**配额/预算问题——无 key 时它按共享 IP 的日预算计数。
        signal = "%s %s" % (body, e)
        if ("daily_budget" in signal or "Insufficient budget" in signal
                or "429" in signal):
            return [], {"source": "openalex", "status": "unavailable", "count": 0,
                        "error": "OpenAlex 免费日预算/配额已耗尽（无 key 时按共享 IP 计，"
                                 "UTC 午夜重置）——需配置 API key；本轮如实计为未覆盖"}
        return _err("openalex", e)
    items = []
    raw_n = len(r.json().get("results") or [])          # **过滤前条数**（§9.5 规则 1 要求报告）
    for w in r.json().get("results", []):
        title = w.get("title")
        if not title:
            continue
        # **非研究类型必须按 type 过滤**（SKILL §14.11E）：
        # 实测不滤时会把同行评议附件（`Review for …` / `Decision letter for …` /
        # `Author response for …`）、数据集、基金记录当成论文收进来。
        if (w.get("type") or "") in _OPENALEX_SKIP_TYPES:
            continue
        if _PEER_ARTIFACT.match(title):
            continue
        doi = (w.get("doi") or "").strip().lower()
        if doi.startswith("https://doi.org/10.5555"):   # 非真 DOI
            continue
        # OpenAlex 的 `title.search` 与 Crossref 的 `query.title` **一样只排序、不过滤**
        # （SKILL §9.5 规则 1）。实测它会把《Cap. 1. Teoría del Campo Unificado》
        # 这种"第一章"当成 cap1 命中，必须本地二次过滤。
        if not _title_matches(title, query, _openalex_abstract(w)):
            continue
        wid = (w.get("id") or "").split("/")[-1]
        pub = (w.get("publication_date") or "")[:10]
        items.append({
            "id": doi or wid or title, "doi": doi, "title": title,
            "abstract": _openalex_abstract(w), "date": pub, "submission_date": "",
            "publication_date": pub, "publication_date_kind": "issued", "issue_date": "",
            "url": w.get("id", ""), "source": "openalex", "source_type": "journal",
        })
    return items, {"source": "openalex", "status": "ok", "count": len(items),
                   "raw": raw_n,
                   # 过滤前后条数都要报（§9.5 规则 1）：raw>0 却 kept=0 必须**看得见**，
                   # 否则"过滤太严"会伪装成"这个源本来就没东西"。
                   "kept": len(items)}


def fetch_arxiv(query, since, until, n=60):
    """arXiv：标题检索 ti:"…" + submittedDate 服务端日期窗。

    时间窗写法必须是空格分隔的 TO（submittedDate:[…0000 TO …2359]）；
    写成 +TO+ 会静默返回 1 条无意义结果（实测，SKILL §9.5 第 4 条）。
    """
    lo = since.replace("-", "") + "0000"
    hi = (until.replace("-", "") + "2359")[:12]
    q = f'ti:"{query}" AND submittedDate:[{lo} TO {hi}]'
    try:
        r = net.get(ARXIV_API, params={"search_query": q, "max_results": n,
                                             "sortBy": "submittedDate", "sortOrder": "descending"},
                         headers=UA, timeout=TIMEOUT)
        r.raise_for_status()
    except Exception as e:
        return _err("arxiv", e)
    items = []
    for e in re.findall(r"<entry>(.*?)</entry>", r.text, re.S):
        t = re.search(r"<title>(.*?)</title>", e, re.S)
        title = re.sub(r"\s+", " ", (t.group(1) or "")).strip() if t else ""
        if not title:
            continue
        summ = re.search(r"<summary>(.*?)</summary>", e, re.S)
        abstract = re.sub(r"\s+", " ", (summ.group(1) or "")).strip() if summ else ""
        pub = re.search(r"<published>(.*?)</published>", e, re.S)
        date = (pub.group(1) or "")[:10] if pub else ""
        aid = re.search(r"<id>(.*?)</id>", e, re.S)
        arxid = (aid.group(1) or "").split("/abs/")[-1] if aid else ""
        doi_m = re.search(r"<arxiv:doi[^>]*>(.*?)</arxiv:doi>", e)
        doi = (doi_m.group(1) or "").strip().lower() if doi_m else ""
        items.append({
            "id": arxid or title, "doi": doi, "title": title, "abstract": abstract,
            "date": date, "submission_date": "", "publication_date": date,
            "publication_date_kind": "preprint", "issue_date": "",
            "url": f"https://arxiv.org/abs/{arxid}" if arxid else "",
            "source": "arxiv", "source_type": "preprint",
        })
    return items, {"source": "arxiv", "status": "ok", "count": len(items)}


def fetch_chemrxiv(query, since, until, n=50):
    """ChemRxiv：官方接口 403，改走 Crossref 前缀 10.26434（仅元数据，无摘要）。"""
    filt = f"from-created-date:{since},until-created-date:{until}"
    try:
        r = net.get(CHEMRXIV_PREFIX, params={
            "filter": filt, "rows": n, "query.title": query,
            "select": "DOI,title,created,author,container-title,type",
            "mailto": "stage-radar@example.org"},
            headers=UA, timeout=TIMEOUT)
        r.raise_for_status()
    except Exception as e:
        return _err("chemrxiv", e)
    items = []
    for it in r.json().get("message", {}).get("items", []):
        title = (it.get("title") or [""])[0]
        if not title:
            continue
        # **必须本地二次过滤**（SKILL §9.5 规则 1）：Crossref 的 `query.title` 只影响排序、
        # **不做过滤**。实测 2026-11-24：不本地过滤时，ChemRxiv 当天**全部**化学预印本
        # 都被当成候选捞回来（mRNA 加帽课题捞到组蛋白去甲基化酶、RAFT 课题捞到
        # PET 回收/等离子体催化/表面张力剂…），每天污染两个课题。
        if not _title_matches(title, query):
            continue
        doi = (it.get("DOI") or "").strip().lower()
        created = (it.get("created") or {}).get("date-time", "")[:10]
        items.append({
            "id": doi or title, "doi": doi, "title": title, "abstract": "",
            "date": created, "submission_date": "", "publication_date": created,
            "publication_date_kind": "preprint", "issue_date": "",
            "url": f"https://doi.org/{doi}" if doi else "",
            "source": "chemrxiv", "source_type": "preprint",
        })
    return items, {"source": "chemrxiv", "status": "ok", "count": len(items),
                   "note": "Crossref 前缀路由仅元数据，无摘要"}
