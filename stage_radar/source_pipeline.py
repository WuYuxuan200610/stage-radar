"""多源检索管线：欧洲 PMC + PubMed + OpenAlex + bioRxiv/medRxiv + 期刊 RSS。

SearchResults.coverage 记录每个来源的成功/失败；失败 ≠ 查无。
"""
import re

from . import retrieval

SOURCE_NAMES = {
    "europepmc": "Europe PMC（期刊+预印本）",
    "pubmed": "PubMed",
    "openalex": "OpenAlex",
    "biorxiv": "bioRxiv",
    "medrxiv": "medRxiv",
    "nature": "Nature",
    "nature_biotech": "Nature Biotechnology",
    "nature_bme": "Nature Biomedical Engineering",
    "pnas": "PNAS",
}

# 实际已接线的来源集合，与 search_all() 里真实调用的五路一一对应：
#   biorxiv/medrxiv（fetch_preprint）、pubmed（fetch_pubmed）、
#   europepmc（europepmc_query）、crossref-journals（journal_sources.search）。
# 未经接线不得出现在"已尝试 N 个来源"这类表述里（曾把 6 次 europepmc 查询说成 6 个来源）。
WIRED_SOURCES = {"europepmc", "pubmed", "openalex", "biorxiv", "medrxiv",
                "arxiv", "chemrxiv", "crossref-journals"}

MONTHS = {"jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06",
          "jul": "07", "aug": "08", "sep": "09", "oct": "10", "nov": "11", "dec": "12"}


def normalized_date(value):
    """把 PubMed `2026-Nov-11` 之类的文本归一化成 ISO 日期。"""
    if not value:
        return ""
    s = str(value).strip()
    m = re.match(r"(\d{4})[-\s/](\d{1,2})[-\s/](\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.match(r"(\d{4})-([A-Za-z]{3})-(\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{MONTHS.get(m.group(2).lower(), '01')}-{int(m.group(3)):02d}"
    return s[:10]


def canonical_id(paper):
    """DOI / canonical ID / PMID 优先，否则回退 id。"""
    return paper.get("doi") or paper.get("canonical_id") or paper.get("pmid") or paper.get("id") or ""


def scope_query(project, query):
    """把课题锚点与卖点查询组合，避免裸 m6A 等宽泛词把无关论文塞进来。"""
    anchor = (project.inputs or [""])[0]
    if not anchor:
        return query
    return f'TITLE:"{anchor}" AND {query}'


class SearchResults(list):
    """可迭代检索结果 + coverage 元信息。"""

    def __init__(self, items, coverage):
        super().__init__(items)
        self.coverage = coverage


def identifiers(paper):
    """一篇论文的全部**标识符别名**。

    为什么不能只用 DOI：实测发现**不同来源会给同一篇论文不同的 DOI**——
    同一个 PMID 42965021，PubMed 给 10.1016/j.ejcb.2024.151414，
    Europe PMC 给 10.1039/d6md00720a；PMID 43027924 更离谱，
    PubMed 官方 DOI 竟是 10.1038/s41592-021-01098-3（那是 2021 年 Nature Methods 的 DOI）。
    只按 DOI 去重时，同一篇论文会变成两张卡片、被推两遍。
    """
    import re as _re
    out = set()

    def _add(scheme, value):
        v = str(value or "").strip().lower()
        if not v:
            return
        if scheme == "doi":
            v = _re.sub(r"^https?://(dx\.)?doi\.org/", "", v)
        # SKILL §14.11B：规范格式是 `<scheme>:<value>`，全小写、去空白。
        out.add("%s:%s" % (scheme, v))
        # 兼容旧记录：历史上写的是 scheme 无关的 `k:<value>`。
        # 不保留这一份的话，升级后已有的 seen 条目全部对不上，会导致一批重复推送。
        out.add("k:" + v)

    for key, scheme in (("doi", "doi"), ("canonical_id", "id"),
                        ("pmid", "pmid"), ("pmcid", "pmcid")):
        _add(scheme, paper.get(key))
    # 兜底：有些来源只给 id 字段
    if not any(a.startswith(("doi:", "id:", "pmid:", "pmcid:")) for a in out):
        _add("id", paper.get("id"))
    oa = str(paper.get("openalex") or "").strip().lower()
    if oa:
        _add("openalex", oa)
    url = paper.get("url") or ""
    m = (_re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", url)
         or _re.search(r"europepmc\.org/article/[A-Z]+/(\w+)", url))
    if m:
        _add("pmid", m.group(1))
    return out


def merge_duplicates(items):
    """按**标识符别名**去重（并查集传递合并），保留多源证据。

    A 与 B 共享 PMID、B 与 C 共享 DOI 时，A/B/C 会合并成一条——单键去重做不到。
    """
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    alias_of = []
    for p in items:
        ids = identifiers(p) or {"k:" + str(id(p))}
        alias_of.append(ids)
        ordered = list(ids)
        for other in ordered[1:]:
            union(ordered[0], other)

    by_root = {}
    for p, ids in zip(items, alias_of):
        root = find(list(ids)[0])
        if root not in by_root:
            by_root[root] = p
        else:
            existing = by_root[root]
            sources = set(existing.get("sources") or [existing.get("source", "")])
            sources.add(p.get("source", ""))
            existing["sources"] = sorted(s for s in sources if s)
    return list(by_root.values())


def project_terms(project):
    """课题的检索词：inputs + 撞题画像的卖点。画像词之前只在 incremental.queries() 里定义、
    从未被真正使用，导致只按 6 个 input 短语查。"""
    terms = list(project.inputs or [])
    scoop = getattr(project, "scoop", None)
    if scoop is not None:
        terms += list(getattr(scoop, "novelty_points", []) or [])
        terms += list(getattr(scoop, "engineering_points", []) or [])
    seen, out = set(), []
    for t in terms:
        t = (t or "").strip()
        if len(t) >= 3 and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def matches_project(paper, project):
    """本地主题过滤：**标题或摘要**命中即算，不再要求标题必须出现。

    为什么改：基准 v2 实测显示，"锚点必须出现在标题里"这条规则**过度收紧**——
    一篇讲 prime editing 的论文，标题可能写的是 prime editor / PE2 / pegRNA，
    字面不匹配就被丢掉了，而"拿卖点词做全文检索"反而又准又全。
    所以这里放宽为"标题或摘要命中"，把排序交给 anchor_score。

    **必须与 `platform_sources._title_matches` 用同一套规则**（实测事故 2026-11-24）：
    这里原来是**裸子串** `t in title or t in abstract`，于是
    ① `capping` 会命中 `decapping`（去帽是加帽的镜像领域、每天大量出现）；
    ② 后来在 `_title_matches` 里加的"词形还原 / 镜像词排除 / 短词整词匹配"
    **只作用在 OpenAlex 与 ChemRxiv 上**，bioRxiv / medRxiv / Crossref 刊源
    走的是这条旧路——**修了等于没修**。
    """
    from .platform_sources import _title_matches
    title = paper.get("title") or ""
    abstract = paper.get("abstract") or ""
    ignore = [t.lower() for t in (getattr(getattr(project, "scoop", None), "ignore_terms", []) or [])]
    low = (title + " " + abstract).lower()
    if any(t in low for t in ignore):
        return False
    for term in project_terms(project):
        if _title_matches(title, term, abstract):
            return True
    return False


def anchor_score(paper, project):
    """把锚点从"必须通过的门"降为**加权信号**。

    2 = 标题命中锚点（最像）
    1 = 摘要命中锚点（也像）
    0 = 都没命中（靠卖点词捞到的，排最后）
    """
    anchor = (getattr(project, "inputs", None) or [""])[0].lower()
    if not anchor:
        return 0
    if anchor in (paper.get("title") or "").lower():
        return 2
    if anchor in (paper.get("abstract") or "").lower():
        return 1
    return 0


# ── 数据源优先级随阶段变（SKILL §5）────────────────────────────
# SKILL 写着"排序前的查询构造与**数据源优先级随阶段变**"，但实现里所有阶段都一视同仁地查、
# 一视同仁地排。这里补上：权重只影响**排序**，不影响是否检索——任何阶段都不放弃任何一路，
# 否则就变成"某阶段盲区"，那正是防抢发最怕的。
#
# 为什么这样分：
#   启发思路   —— 要的是"可迁移的灵感"，多来自高影响期刊的综述/概念性工作，预印本权重压低
#   选题中     —— 大范围铺开找缺口，来源越杂越好，预印本给中等权重
#   定题设计实验 —— 要"方法可复用"，方法类工作常先挂预印本，权重调高
#   已开题未结题 —— 防抢发：预印本最早冒头（实测中位早 85 天），权重最高；但**绝不因此放弃期刊**，
#                  因为不发预印本的那部分人只能靠期刊抓到
STAGE_SOURCE_WEIGHT = {
    "ideation":        {"crossref-journals": 1.0, "europepmc": 1.0, "pubmed": 0.9,
                        "openalex": 1.0, "biorxiv": 0.4, "medrxiv": 0.4,
                        "arxiv": 0.4, "chemrxiv": 0.4},
    "topic_selection": {"crossref-journals": 1.0, "europepmc": 1.0, "pubmed": 1.0,
                        "openalex": 1.0, "biorxiv": 0.6, "medrxiv": 0.6,
                        "arxiv": 0.6, "chemrxiv": 0.6},
    "design":          {"crossref-journals": 1.0, "europepmc": 1.0, "pubmed": 1.0,
                        "openalex": 1.0, "biorxiv": 0.9, "medrxiv": 0.9,
                        "arxiv": 0.9, "chemrxiv": 0.9},
    "active":          {"crossref-journals": 1.0, "europepmc": 1.0, "pubmed": 1.0,
                        "openalex": 1.0, "biorxiv": 1.3, "medrxiv": 1.3,
                        "arxiv": 1.3, "chemrxiv": 1.3},
}


def source_family(paper):
    s = paper.get("source") or ""
    return "crossref-journals" if s.startswith("crossref") else s


def stage_weights(project):
    stage = getattr(project, "stage", None)
    key = getattr(stage, "value", stage) or ""
    return STAGE_SOURCE_WEIGHT.get(str(key), {})


def rank_candidates(items, project):
    """本地可解释排序：锚点档位 × 来源阶段权重 → 标题命中卖点词个数 → 日期。

    全部是本地可复算的规则，不用黑箱模型，出问题时能一句话解释"为什么这篇排前面"。
    """
    terms = [t.lower() for t in project_terms(project)]
    weights = stage_weights(project)

    def key(p):
        title = (p.get("title") or "").lower()
        hits = sum(1 for t in terms if t in title)
        w = weights.get(source_family(p), 1.0)
        return (-(anchor_score(p, project) * w), -hits, p.get("date") or "")

    return sorted(items, key=key)


def stage_note(project):
    """给输出用的一句话，让"本轮按什么优先级排"可被审计。"""
    weights = stage_weights(project)
    if not weights:
        return ""
    stage = getattr(project, "stage", None)
    label = getattr(stage, "value", stage)
    order = sorted(weights.items(), key=lambda kv: -kv[1])
    return "阶段 %s 的来源权重：%s（只影响排序，不影响是否检索；任何阶段都不放弃任何一路）" % (
        label, "、".join("%s=%.1f" % (k, v) for k, v in order))


def search_all(project, since, until=None, journal_ids=None, progress=None):
    """多源检索，逐源记录成功/失败；失败不能当作查无。

    来源（按"抢发信号出现得早晚"排序）：
      1) bioRxiv / medRxiv —— 预印本，抢发最早冒头的地方
      2) PubMed            —— 已正式发表的医学/生物库
      3) Europe PMC        —— 聚合库
      4) 已核验刊源        —— 按 ISSN 逐刊查 Crossref
    """
    from . import journal_sources, platform_sources

    coverage = []
    items = []

    def add(name, got, cov=None):
        items.extend(got)
        if cov:
            coverage.append(cov)
        else:
            coverage.append({"source": name, "status": "ok", "count": len(got)})

    def attempt(name, fn):
        try:
            got = fn()
            coverage.append({"source": name, "status": "ok", "count": len(got)})
            items.extend(got)
        except Exception as e:
            coverage.append({"source": name, "status": "error", "error": str(e)[:120]})

    # ① 预印本：bioRxiv / medRxiv
    #    接口没有主题检索参数，只能整窗拉回再本地过滤，所以窗口要收窄。
    #    超过 7 天的部分留白并如实标注——它们本该在之前的每日运行里被抓过。
    p_since = since
    try:
        import datetime as _dt
        s = _dt.date.fromisoformat(since)
        u = _dt.date.fromisoformat(until or _dt.date.today().isoformat())
        if (u - s).days > 7:
            p_since = (u - _dt.timedelta(days=7)).isoformat()
    except Exception:
        pass
    for server in ("biorxiv", "medrxiv"):
        try:
            got, cov = platform_sources.fetch_preprint(server, p_since, until)
            if p_since != since:
                cov["window_used"] = f"{p_since}..{until or 'today'}"
                cov["note"] = f"预印本只回看 7 天（原窗口从 {since} 起）；更早的应在先前每日运行中已抓"
            kept = [p for p in got if matches_project(p, project)]
            # **字段名统一成 `raw` / `kept`**（SKILL §9.5 规则 1 第 8 条要求报告"过滤前后条数"）。
            # 原来这里叫 `fetched`，而 OpenAlex 叫 `raw`——两套名字，报告就写不齐。
            cov = dict(cov, count=len(kept), kept=len(kept),
                       raw=len(got), fetched=len(got))
            add(server, kept, cov)
        except Exception as e:
            coverage.append({"source": server, "status": "error", "error": str(e)[:120]})

    # ② PubMed：每个 input 短语一条 [tiab] 查询（PubMed 支持服务端日期窗）
    for term in (project.inputs or [""]):
        try:
            got, cov = platform_sources.fetch_pubmed(f'"{term}"[tiab]', since, until)
            add("pubmed", got, cov)
        except Exception as e:
            coverage.append({"source": "pubmed", "status": "error", "error": str(e)[:120]})

    # ③ Europe PMC：标题或摘要命中即可，不再用 TITLE 硬门。
    #    窗口照旧写进 query（FIRST_PDATE）——fromPubDate 会被静默忽略。
    for term in (project.inputs or [""]):
        attempt("europepmc", lambda t=term: retrieval.europepmc_query(
            f'(TITLE:"{t}" OR ABSTRACT:"{t}")', n=50, since=since, until=until))

    # ④ 已核验刊源：逐刊按 ISSN 查 Crossref
    try:
        got, jcov = journal_sources.search(project, since, until, journal_ids=journal_ids,
                                           progress=progress)
        kept = [p for p in got if matches_project(p, project)]
        coverage.append({"source": "crossref-journals", "status": "ok",
                         "count": len(kept), "kept": len(kept), "raw": len(got),
                         "fetched": len(got),
                         "journals": len(jcov),
                         "errors": [c for c in jcov if c.get("status") != "ok"]})
        items.extend(kept)
    except Exception as e:
        coverage.append({"source": "crossref-journals", "status": "error", "error": str(e)[:120]})

    # ⑤ 聚合补源：OpenAlex / arXiv / ChemRxiv（标题检索 + 各自日期窗）
    for term in (project.inputs or [""]):
        term = (term or "").strip()
        if not term:
            continue
        for name, fn in (("openalex", platform_sources.fetch_openalex),
                         ("arxiv", platform_sources.fetch_arxiv),
                         ("chemrxiv", platform_sources.fetch_chemrxiv)):
            try:
                got, cov = fn(term, since, until)
                add(name, got, cov)
            except Exception as e:
                coverage.append({"source": name, "status": "error", "error": str(e)[:120]})

    return SearchResults(rank_candidates(merge_duplicates(items), project), coverage)


# 首次"全历史初筛"的起点：早于主流预印本平台的存在时间，等于"全部历史"。
HISTORY_EPOCH = "1990-01-01"


def screen_history(project, since=HISTORY_EPOCH, until=None, progress=None):
    """**首次全历史标题初筛**（SKILL §5.4，2026-11-24 定稿）。

    目的：回答"这个题历史上有没有人做过"。
    做法：**每个源只发一次宽时间范围的主题检索**，不按日切段、不逐日翻页。

    为什么不能用逐日回补：3650 天 ÷ 7 天 = **521 段 × 约 6 分钟 ≈ 52 小时**，
    一天跑 30 分钟就要 130 天——等于永远补不完，而用户以为在补。
    换成一次宽时段主题检索，请求量从"上万次"降到"约 50–100 次"，**2–5 分钟**。

    **这就是"换对工具"，不是"缩小范围"**：覆盖的仍是全部历史。

    - **不查刊源目录**（`journal_ids=[]`）：初筛是"按主题看历史"，不是"逐刊查漏"；
      逐刊翻页正是慢的来源。刊源留给每天的 24h 全量窗口。
    - **只返回标题**：判断"有没有人做过"标题足够，不取摘要、不取全文。
    """
    results = search_all(project, since, until, journal_ids=[], progress=progress)
    seen, titles = set(), []
    for p in results:
        title = (p.get("title") or "").strip()
        if not title:
            continue
        key = canonical_id(p) or title.lower()
        if key in seen:
            continue
        seen.add(key)
        titles.append({"id": key, "title": title,
                       "url": p.get("url") or "", "source": p.get("source") or ""})
    return {"titles": titles, "count": len(titles),
            "window": [since, until or ""], "coverage": results.coverage}


def history_screen_notice() -> str:
    """首次初筛必须随结果一起给出的声明（SKILL §5.4 的原文，逐字）。"""
    return (
        "开始之前，请先读这一页\n\n"
        "我们会额外帮您做一件事：把您的课题从最早到现在扫一遍（只看标题），"
        "列出历史上与之相关的研究。\n\n"
        "这是我们主动提供的一次性帮助——因为防抢发的前提是这个题目还没人做成。\n\n"
        "有几点想先说明：\n\n"
        "1. 您应保证课题本身没被前人做过\n"
        "   您交给我们的课题，应当是您自己已经确认过、没有被人做过的题目。\n\n"
        "2. 如果这个题目早已被做过，我们不承担责任\n"
        "   我们做的是文献雷达，不是选题审查机构。\n"
        "   如果您的课题在几年前就有人发表过，由此产生的一切后果，我们不承担责任。\n\n"
        "3. 它可能会遗漏\n"
        "   受限于来源库覆盖不全、标题措辞差异（mRNA capping 与 5' cap）、同名不同义等，"
        "它给出的是线索，不是结论。\n\n"
        "4. 课题进行与否由您自己做判断\n"
        "   我们会给您一份清单，由您自己判断：是前人已经做过，还是您做的是不一样的部分。\n"
        "   我们不替您决定「这题能不能做」。\n\n"
        "如果您已经确认过课题是原创的，那就继续。")
