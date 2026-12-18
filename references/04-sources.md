## 9. 数据源：分层矩阵 + 可核验刊源目录

### 9.0 一条总原则：家族 ≠ 一次查询

**"Nature 及所有子刊"不等于"查一次 Nature"。** 每个刊物是一个独立可查询单元，各自有 ISSN。
一次查询只能覆盖一个 ISSN；某个出版社主页能打开，也不代表该系列全部子刊都已接入。

因此本文的刊源目录**逐条列出**：刊名 + ISSN + 接入路由 + 核验状态 + 核验证据。
**没有列出的刊，就是没接入的刊**，不得在输出里声称已覆盖。

### 9.1 来源：两类，再按「快慢」分层

来源整体分**两类**：**期刊刊源**（§9.2 的 53 本期刊 + 4 本协议，按 ISSN 查 Crossref）＋
**平台/聚合库**（8 个：Europe PMC、PubMed、OpenAlex、bioRxiv、medRxiv、arXiv、ChemRxiv、ScienceDirect）。

> **"已接线"不等于"默认启用"（写死，第四轮复测点名过这处会被误读）。**
> 上表列的是**接入方式**；一个源**是否参与某课题的检索**由另外两条决定：
> - **arXiv 按领域定**：生物/医学题**默认不查**（`cat:q-bio.BM` 实测约 2 条/天，
>   而全库约 1200 条/天——生物题查它是浪费），CS/ML/物理/数学题才有产出（§9.5 规则 2、规则 5）；
> - **ScienceDirect 已核验但未接线**（需付费凭据），**默认不参与**（§14.11A 的平台 id 表）。
>
> 不要把"表里有 8 个源"读成"每轮查 8 个"。§9.3 规则 1 要求报告里**逐源说明实际查了哪些**，
> 正是为了不让"列了 8 个"被冒充成"覆盖了 8 个"。
下表再按「快慢」分层——层越靠前，抢发信号出现得越早：

| 层 | 源 | 接入方式 | 作用 |
|:---|:---|:---|:---|
| **① 预印本（最快）** | bioRxiv、medRxiv、arXiv（分域）、ChemRxiv | bioRxiv/medRxiv/arXiv 走各自免费 API；**ChemRxiv 走 Crossref 前缀 `10.26434`**（其官方接口 403，见 §9.5 第 6 条） | 抢发信号最先出现的地方 |
| **② 期刊官网/出版社（第二快）** | 见 §9.2 目录中的各刊 | **按 ISSN 查 Crossref**，或期刊 RSS | "最新尤其是新出"的关键 |
| **③ 聚合库（宽覆盖）** | Europe PMC、PubMed(E-utilities)、OpenAlex、Crossref | 免费 API（PubMed 用 MeSH 精确检索） | 全量已发表 + 元数据/引文 |
| **④ 补充（留给用户）** | Google Scholar | **无 API、不硬爬**——问用户有没有 Google Scholar 账号；有就让他自己挂 Alerts，把 Alerts 邮件当一路输入 | 兜底 + 引文追踪 |

> 说明：早前文档写"期刊官网 RSS 是第二快"。实测后修正为——
> **RSS 只有部分刊可用**（如 nature.com 的 `nbt.rss`/`nature.rss`、Cell 的 `cell.com/cell/current.rss` 可用；
> JACS 直连 RSS 返回 403、Angew 直连 RSS 返回 404）。
> 因此**可核验、可翻页、带 DOI 的统一主路由是按 ISSN 查 Crossref**，RSS 作为其上的加速补充。

### 9.2 刊源目录（结构化；配套实现的刊源设置必须与本目录一致）

核验方式：`GET https://api.crossref.org/journals/{ISSN}/works`（真实请求，2026-11-16 执行）。

**核验状态字段**：
- `CROSSREF_OK` —— 已实测该 ISSN 能返回**该刊**文章，且已核对返回的 `container-title`。
- `CROSSREF_ABSENT` —— 已实测 Crossref **未收录**该 ISSN（404），不能按 ISSN 查询。
- `PENDING` —— 尚未实测。**不得显示为可用，不得进入默认订阅。**

```yaml
# ── Nature 系（Springer Nature）────────────────────────────
nature-family:
  - { id: nature,           zh: Nature,           issn: 0028-0836, alt: 1476-4687, audit: CROSSREF_OK, dois: 448010 }
  - { id: natmethods,       zh: Nature Methods,   issn: 1548-7091, alt: 1548-7105, audit: CROSSREF_OK, dois: 8480,
      note: "Crossref 的【期刊元数据】把该 ISSN 并入了 Nature Chemical Biology 记录；但 /works 实际返回 container-title=Nature Methods。必须按 works 路由查询，不要被期刊元数据标题误导。" }
  - { id: nbt,              zh: Nature Biotechnology,            issn: 1087-0156, alt: 1546-1696, audit: CROSSREF_OK, dois: 19515 }
  - { id: natbiomedeng,     zh: Nature Biomedical Engineering,    issn: 2157-846X, audit: CROSSREF_OK, dois: 1782 }
  - { id: natcommun,        zh: Nature Communications,            issn: 2041-1723, audit: CROSSREF_OK, dois: 92921 }
  - { id: natgenet,         zh: Nature Genetics,                  issn: 1061-4036, alt: 1546-1718, audit: CROSSREF_OK, dois: 11809 }
  - { id: natchembiol,      zh: Nature Chemical Biology,          issn: 1552-4450, alt: 1552-4469, audit: CROSSREF_OK, dois: 13902 }
  - { id: natcatal,         zh: Nature Catalysis,                 issn: 2520-1158, audit: CROSSREF_OK, dois: 1611 }
  - { id: natmedicine,      zh: Nature Medicine,                  issn: 1078-8956, alt: 1546-170X, audit: CROSSREF_OK, dois: 16647 }
  - { id: natcellbiol,      zh: Nature Cell Biology,              issn: 1465-7392, alt: 1476-4679, audit: CROSSREF_OK, dois: 6812 }
  - { id: natmaterials,     zh: Nature Materials,                 issn: 1476-1122, alt: 1476-4660, audit: CROSSREF_OK, dois: 7003 }
  - { id: natphysics,       zh: Nature Physics,                   issn: 1745-2473, alt: 1745-2481, audit: CROSSREF_OK, dois: 7510 }
  - { id: natnano,          zh: Nature Nanotechnology,            issn: 1748-3387, alt: 1748-3395, audit: CROSSREF_OK, dois: 6010 }
  - { id: natmicrobiol,     zh: Nature Microbiology,              issn: 2058-5276, audit: CROSSREF_OK, dois: 2287 }
  - { id: natecoevo,        zh: Nature Ecology & Evolution,       issn: 2397-334X, audit: CROSSREF_OK, dois: 3157 }
  - { id: natmetab,         zh: Nature Metabolism,                issn: 2522-5812, audit: CROSSREF_OK, dois: 1629 }
  - { id: nataging,         zh: Nature Aging,                     issn: 2662-8465, audit: CROSSREF_OK, dois: 1226 }
  - { id: natsynth,         zh: Nature Synthesis,                 issn: 2731-0582, audit: CROSSREF_OK, dois: 1169 }
  coverage_note: "以上为【已逐条核验】的 Nature 系刊物。Nature 系新刊持续增加，本清单不声称等于全部子刊；新增刊须先核验再写入。"

# ── Cell Press 系（Elsevier）──────────────────────────────
cell-family:
  - { id: cell,               zh: Cell,                            issn: 0092-8674, audit: CROSSREF_OK, dois: 26852 }
  - { id: molcell,            zh: Molecular Cell,                  issn: 1097-2765, audit: CROSSREF_OK, dois: 10595 }
  - { id: cellreports,        zh: Cell Reports,                    issn: 2211-1247, audit: CROSSREF_OK, dois: 17233 }
  - { id: cellstemcell,       zh: Cell Stem Cell,                  issn: 1934-5909, audit: CROSSREF_OK, dois: 3858 }
  - { id: cellmetab,          zh: Cell Metabolism,                 issn: 1550-4131, audit: CROSSREF_OK, dois: 4320 }
  - { id: immunity,           zh: Immunity,                        issn: 1074-7613, audit: CROSSREF_OK, dois: 6794 }
  - { id: neuron,             zh: Neuron,                          issn: 0896-6273, audit: CROSSREF_OK, dois: 14403 }
  - { id: cancercell,         zh: Cancer Cell,                     issn: 1535-6108, audit: CROSSREF_OK, dois: 4268 }
  - { id: cellhostmicrobe,    zh: Cell Host & Microbe,             issn: 1931-3128, audit: CROSSREF_OK, dois: 3639 }
  - { id: cellchembiol,       zh: Cell Chemical Biology,           issn: 2451-9456, audit: CROSSREF_OK, dois: 1851 }
  - { id: cellgenomics,       zh: Cell Genomics,                   issn: 2666-979X, audit: CROSSREF_OK, dois: 710 }
  - { id: cellreportsphysci,  zh: Cell Reports Physical Science,   issn: 2666-3864, audit: CROSSREF_OK, dois: 2738 }
  - { id: cellreportsmethods, zh: Cell Reports Methods,            issn: 2667-2375, audit: CROSSREF_OK, dois: 986 }
  - { id: oneearth,           zh: One Earth,                       issn: 2590-3322, audit: CROSSREF_OK, dois: 1482 }

# ── Science (AAAS) 系 ────────────────────────────────────
aaas-family:
  - { id: science,       zh: Science,                          issn: 0036-8075, alt: 1095-9203, audit: CROSSREF_OK, dois: 384317 }
  - { id: sciadvances,   zh: Science Advances,                 issn: 2375-2548, audit: CROSSREF_OK, dois: 20493 }
  - { id: scisignaling,  zh: Science Signaling,                issn: 1937-9145, alt: 1945-0877, audit: CROSSREF_OK, dois: 9322 }
  - { id: scitranslmed,  zh: Science Translational Medicine,   issn: 1946-6234, alt: 1946-6242, audit: CROSSREF_OK, dois: 7339 }
  - { id: scirobotics,   zh: Science Robotics,                 issn: 2470-9476, audit: CROSSREF_OK, dois: 973 }
  coverage_note: "AAAS 目前对外发行的主要研究刊已在此。若 AAAS 新增刊，须先核验再写入。"

# ── ACS 系 ──────────────────────────────────────────────
acs-family:
  - { id: jacs,             zh: JACS,                                  issn: 0002-7863, alt: 1520-5126, audit: CROSSREF_OK, dois: 221821 }
  - { id: acscatal,         zh: ACS Catalysis,                         issn: 2155-5435, audit: CROSSREF_OK, dois: 17851 }
  - { id: acsnano,          zh: ACS Nano,                              issn: 1936-0851, alt: 1936-086X, audit: CROSSREF_OK, dois: 29477 }
  - { id: accountscr,       zh: Accounts of Chemical Research,         issn: 1520-4898, alt: 0001-4842, audit: CROSSREF_OK, dois: 9292 }
  - { id: chemrev,          zh: Chemical Reviews,                      issn: 0009-2665, alt: 1520-6890, audit: CROSSREF_OK, dois: 10739 }
  - { id: acscentralscience,zh: ACS Central Science,                   issn: 2374-7943, alt: 2374-7951, audit: CROSSREF_OK, dois: 2867 }
  - { id: acsami,           zh: ACS Applied Materials & Interfaces,    issn: 1944-8244, alt: 1944-8252, audit: CROSSREF_OK, dois: 70513 }
  - { id: orglett,          zh: Organic Letters,                       issn: 1523-7060, alt: 1523-7052, audit: CROSSREF_OK, dois: 46166 }
  - { id: inorgchem,        zh: Inorganic Chemistry,                   issn: 0020-1669, alt: 1520-510X, audit: CROSSREF_OK, dois: 78051 }
  - { id: biochemistry,     zh: Biochemistry,                          issn: 0006-2960, alt: 1520-4995, audit: CROSSREF_OK, dois: 71404 }
  - { id: jctc,             zh: Journal of Chemical Theory and Computation, issn: 1549-9618, alt: 1549-9626, audit: CROSSREF_OK, dois: 12115 }
  coverage_note: "ACS 刊物数量远超此表。本表是【化学与化学生物学主力刊】，不是'所有 ACS 系列'。用户要别的 ACS 刊时，必须逐刊核验后加入，不得由 JACS 推断整族已覆盖。"

# ── Wiley / Angew ───────────────────────────────────────
wiley-family:
  - { id: angew,   zh: "Angew（国际版）", issn: 1433-7851, alt: 1521-3773, audit: CROSSREF_OK, dois: 82499, default: on,
      note: "默认启用。与德文版 DOI 可能重叠，须按 DOI 去重。" }
  - { id: angewde, zh: "Angew（德文版）", issn: 0044-8249, alt: 1521-3757, audit: CROSSREF_OK, dois: 226503, default: off,
      note: "德文原版，与英文版存在大量同文 DOI。默认关闭以免重复推送。" }

# ── PNAS ────────────────────────────────────────────────
pnas-family:
  - { id: pnas, zh: PNAS, issn: 1091-6490, alt: 0027-8424, audit: CROSSREF_OK, dois: 172573,
      note: "印刷版与电子版 ISSN 指向同一 Crossref 记录，只登记一次，不能当成两个源查两遍。" }

# ── Vita（高等教育出版社 / 玛格泰克平台）──────────────────
vita-family:
  publisher: Higher Education Press
  platform: 北京玛格泰克（Beijing Magtech）
  official_sites:
    vita: "https://www.vita-journal.com/vita/EN/home"
    vita_microbiology: "https://www.vita-journal.com/microbiology/"
  journals:
    - { id: vita, zh: Vita, issn: 2097-7468, audit: CROSSREF_OK, dois: 76,
        note: "Crossref 已注册（76 条 DOI，全部 2026 年）。但该刊在 Crossref【没有摘要、没有 license、没有机构字段】，因此只能给标题/作者/日期，绝不能声称拿到了摘要。" }
    - { id: vitamicrobiology, zh: Vita Microbiology, issn: 2097-8324, audit: CROSSREF_ABSENT, dois: 0, default: off,
        route: PUBLISHER_PAGE,
        note: "已实测：Crossref 未注册该 ISSN（404），官网当前期页面显示待更新。因此暂时不能作为可查询源接入，只能说【已登记、待该刊开放元数据】。" }
  coverage_note: "Vita 系列【不能由主刊推断子刊】。Vita Microbiology 就是反例：主刊已进 Crossref，子刊还没有。"

# ── 协议 / 方法 ─────────────────────────────────────────
protocols-family:
  - { id: natprotocols,  zh: Nature Protocols,        issn: 1750-2799, audit: CROSSREF_OK, dois: 4023,  default: off,
      note: "协议/方法源，服务于定题设计实验的实验技术方法。部分全文订阅墙，元数据可达。" }
  - { id: starprotocols, zh: STAR Protocols,           issn: 2666-1667, audit: CROSSREF_OK, dois: 4849,  default: off,
      note: "Cell Press 协议刊（OA），服务于定题设计实验的实验技术方法。" }
  - { id: cshprotocols,  zh: CSH Protocols（冷泉港）,   issn: 1559-6095, audit: CROSSREF_OK, dois: 10649, default: off,
      note: "官网被 Cloudflare 403，但 Crossref 元数据可达；全文订阅墙，拿不到方法正文。" }
  - { id: bioprotocol,   zh: Bio-protocol,             issn: 2331-8325, audit: CROSSREF_OK, dois: 6818,  default: off,
      note: "OA 协议刊，服务于定题设计实验的实验技术方法。" }
  coverage_note: "协议/方法源是给【定题设计实验】阶段的实验技术方法复用，默认全局关闭、仅该阶段开启；不属于研究文献推送的常驻源。"
```

**核验执行记录（2026-11-16）**：以上 `CROSSREF_OK` 条目逐条执行了真实请求；
`vitamicrobiology` 返回 HTTP 404；`natmethods` 的期刊元数据标题与 `/works` 返回的 `container-title` 不一致，已在 note 中写明。

### 9.3 覆盖诚实边界（写死）

1. **不得把"订阅了"说成"覆盖了"**：本轮实际查询了哪些源、哪些源返回 0 篇、哪些源失败，必须逐源如实列出。
2. **某源 0 篇 ≠ 该源失效，也 ≠ 该源已覆盖**：0 篇只说明"这个窗口内这个源没有匹配"，不得据此推断别处也没有。
3. **翻页失败不得静默**：有窗口检索必须翻完整段；游标缺失/重复/某页失败 → 记入错误，
   **不得声称"已完整覆盖"**。**游标是否推进见下一条 3b 的三类裁决**（本条不再单方面规定"一律不推进"）。
3b. **【必须写死的优先级】"某源触顶（partial）"与"不推进游标"这两条会互锁，第四轮独立复测实测撞到。**

   原样照写会形成**第三扇静默冻结的门**：§14.7⑦ 要求 bioRxiv **必须**设页数/时长上限、触顶标 `partial`；
   而本条又要求"有源 partial 就不推进 `cursor_fetch`"。bioRxiv 在 30 天窗口**必然触顶**，
   于是每轮都是 `partial`、`cursor_fetch` **永远是 `null`**——和 §13.4 要根治的病一模一样。
   **实测证据（旧逐日回补方案下）**：30 天窗口只扫完 8 天就用光 60 页上限，剩 22 天一字未取，
   输出 `"status":"partial"` → `cursor_fetch_after: null`、`advance_fetch: false`。

   **裁决（写死）**：

   - **区分两类"没查全"**：
     - **A 类·上限触顶**：源按规格设的上限主动停下（页数/时长/分页上限）。**这是可预期的**。
    **A 类必须再分两型，否则会与 §14.7 的 Crossref 规则正面冲突（第十三轮点名 C-5）**：
    - **A1·有时间前缀**（例：bioRxiv 按天切段、某天翻不完）→ **按「连续已扫完前缀」推进游标**
      （推进到最后一个被完整扫完的时间点；中间有缺口就停在最早缺口）。
    - **A2·无时间前缀**（例：Crossref 按 ISSN 的 offset 翻页触顶）→ **不得按前缀推进 `cursor_fetch`**
      （offset 不对应任何时间点，推进 = 静默丢剩余条目）；**该源 coverage 必须带
      `no_time_prefix: true`、不参与前缀计算、不推进 `cursor_fetch`，下一轮切小窗口重查**
      （详见 §14.7 的收敛下限）。
    - **判据**：**"这条截断能否对应到一个具体时间点？"** 能 → A1；不能 → A2。答不上来按 A2。
     - **B 类·失败**：报错、超时、限流、非 JSON、翻页中断。**这是不可预期的**。
   - **A 类不得让游标原地不动**，正确做法是**按"连续已扫完前缀"推进**：
     游标只推进到**最后一个被完整扫完的时间点**；中间若有缺口，**停在最早的那个缺口**。
     这与 §13.4 的 `cursor_delivered`「连续已结清前缀」是同一条思路——**两边必须对称**。
    **（仅适用于 A1；A2 不推进 `cursor_fetch`，见上。）**
   - **B 类仍然不推进 `cursor_fetch`**（本条原文继续有效）。
   - **被截断的窗口必须记入待补清单**（`backlog_windows` 之类），下轮**优先补扫**，
      > **注意（2026-11-24）**：`backlog_windows` 这套"待补队列"**只用于每日 24h 窗口**；
      > **首次全历史初筛不用它**（初筛是一次性主题检索，见 §5.4）。
      > 初筛若触顶，靠 §5.4 的"切窗重查 + 覆盖账"处理，**不进这个队列**。
     且**不得**因为"游标已推进"就把它忘掉。
   - **不得**用"A 类触顶"当借口长期不推进：单日 bioRxiv 实测约 30–50 秒就能扫完
     （7–13 页），因此**每轮至少能推进一天**。若某轮连一天都没扫完，那是 B 类，按 B 类处理。
   **但这条保证只有在「单日页数上限 > 实测峰值」时才成立**——上限设成 10 页而某天需要 13 页时，
   那天永远扫不完、前缀永远凑不出来、游标永远不动（第五轮复测实测撞到）。
   - 一旦实际窗口比请求窗口短，**必须在报告里写明**"本轮只覆盖到 X，Y 之后待补"，
     **不得**让读者以为整段都查过了。

   **失败安全（写死，第六轮复测暴露）**：判定"这轮能不能推进游标 / 能不能说'今日暂未发现'"时，
   **只放行"确认为好"（`ok`）与"确认可以不管"（`unavailable`、以及无时间前缀的 `partial`）三类**；
   **其余一切状态（含拼错的、旧代码留下的 `"failed"`、将来新增的）一律当作"未完成"处理**。
   **原因**：老写法是 `status == "error"` 才算失败，于是任何别的写法都会落进"没问题"那一支 →
   **游标照样推进、甚至报出"今日暂未发现"**（实测：某测试用 `status:"failed"`，
   在新分类下被静默当成没问题，直接说出了"暂无新文章"）。
   **判据：宁可多阻塞一轮，也不能把没查全说成没有。**
4. **不得用同族刊代替**：不能用 Nature 主刊结果代表 Nature 子刊，不能用 JACS 代表 ACS 全族，不能用 Vita 代表 Vita 子刊。
5. **未核验的源不得进入默认订阅**：`PENDING` 状态的源在界面上必须显示"待核验"，且不参与检索。
6. **期刊元数据标题可能骗人**：接入前必须核对 `/works` 返回的 `container-title`（Nature Methods 就是活例）。

### 9.4 对话式增删源（写死）

用户可以在对话里说"把《XX》加进来""Angew 德文版不要了"。规则：

1. **模型只能提议，不能直接写库。** 模型在回复末尾输出机器块（不显示给用户）：
   ```source-proposal
   {"action":"add","name":"Nature Methods","issn":"1548-7091"}
   {"action":"remove","id":"angewde"}
   ```
2. **必须先真实核验**：拿 ISSN 查 Crossref `/journals/{ISSN}/works`。
   - 核验通过 → 回报"Crossref 实际返回《××》，N 条记录"，**用户点确认**后才写入。
   - 核验不通过（404/网络失败）→ 明确告知不能接入，**不写入**。
3. **刊名与返回值不一致时必须提示**——但要注意**以 `/works` 的返回为准**：

   | 端点 | 返回的刊名 | 可信度 |
   |:---|:---|:---|
   | `/journals/{ISSN}` | 可能**张冠李戴** | ❌ 不可单独采信 |
   | `/journals/{ISSN}/works` | `container-title` | ✅ **以此为准** |

   **实测反例（两个，都真实踩过）**：
   - **`1548-7091`（Nature Methods）**：`/journals/1548-7091` 返回的刊名是
     **Nature Chemical Biology**（Crossref 把两个 ISSN 并进了同一条记录），
     而 `/works` 实际返回 `container-title = Nature Methods`（8480 条）。
     **若只信 `/journals` 的标题，会把 Nature Methods 错认成 Nature Chemical Biology。**
   - **Vita 系列不能由主刊推断子刊**：主刊 Vita 已进 Crossref（76 条 DOI），
     但 Vita Microbiology `2097-8324` 返回 **404**。**母刊在 ≠ 子刊在**，必须逐本核验。
4. **只有刊名、没有 ISSN 时**，不得凭名字猜刊，应请用户补 ISSN，或引导用户到本产品的刊源设置里按刊名检索真实候选后选择。
5. 写入范围要讲清楚：新课题对话 = 全局刊源；已有课题对话 = 只给该课题增减。
6. 用户手动配置同样有效；两条路径写的是同一份本地清单。

### 9.5 检索硬规则（实测教训，写死）

1. **只用标题/摘要检索，禁用全文检索**：OpenAlex 全文检索（`search=`）噪音极大，会把只在正文提一次关键词的无关论文捞进来。必须用标题检索（OpenAlex `title.search` / PubMed `[tiab]`）。
   **"摘要"在任何阶段都允许参与匹配**（原写"只有启发思路阶段允许放宽到摘要"，与 §14.1 的
   Europe PMC 模板 `(TITLE:"…" OR ABSTRACT:"…")`、以及本节下方的本地过滤规则直接冲突，
   以本条为准）：禁的是**全文（正文）**检索，不是摘要。
   理由：预印本与不少期刊记录常常只有摘要、标题写得很泛；只认标题会漏掉真论文——
   防抢发宁可多留噪音交给中文审核按篇丢弃。

   **但"用了 `title.search`"并不等于"结果就是按标题过滤的"（第四轮独立复测实测，此处原文自相矛盾）。**
   OpenAlex 的 `title.search` 与 Crossref 的 `query.title` **一样只影响排序、不做过滤**，
   必须在本地按标题/摘要做二次过滤。同一窗口实测（2026-10-01…11-23）：

   ```
   filter=title.search:cap1          → 2 条：「CAP1 mediates chronic inflammatory pain…」
                                              「Cap. 1. Teoría del Campo Unificado」  ← 西班牙语"第一章"
   filter=title.search:mRNA capping  → 4 条，其中 3 条标题里根本没有 "capping"
   filter=title.search:"mRNA capping"→ 2 条，仍有 1 条（越南语 mRNA 疫苗）不含 capping
   ```

   **加英文引号也拦不住。** 因此：**凡是标题检索的源（Crossref / OpenAlex / PubMed），
   一律必须本地二次过滤**——这一条对三者同等适用，不得只对 Crossref 提。
   否则照本节写出来的系统会推出一篇叫《第一章》的西班牙语统一场论。

   **但 Crossref 的 `query.title` 不是标题检索，它只做相关性排序、不做过滤。**
   实测（30 天窗口、`type:journal-article`）：
   - `query.title="mRNA capping"` → `total-results=413`，取回 20 条里**含 capping 的 0 条**（只命中 mRNA）；
   - 加英文引号 `"mRNA capping"` **完全无效**，仍是 413；
   - 只有单词 `query.title="capping"` 才会条条命中（44 条），但全是牙科 `pulp capping`、钙钛矿 `capping`。

   **所以：Crossref 这条路必须本地二次过滤，且过滤规则在此写死**（原文只喊"要写死"却从没写死——
   这是全文唯一"自己点名必须裁决、却直到最后都没裁决"的空白。第五轮复测实测：同一窗口下
   严格短语给 0 条、不滤给 1034 条，**同一课题同一窗口，三种实现会给出三种产品**）。

   **写死「三层过滤」架构**（2026-11-24 定稿：前两版都在"字符串松紧"这一根旋钮上来回拧，
   实测反复被推翻——**方向本身就是错的**）：

   | 层 | 干什么 | 靠什么 | 失败后果 |
   |:---|:---|:---|:---|
   | **第 1 层 召回** | **别漏** | 字符串词元（下面 1–9 条） | 放宽会带来噪音，但**不致命** |
   | **第 2 层 语义排序** | **别淹** | **本地 embedding 余弦相似度** | 只在本地算，不外传任何数据 |
   | **第 3 层 逐篇判定** | **别乱推** | 中文审核（§9.5 后续规则） | 说不出具体关系就按篇丢弃 |

**推送内容必须简洁（写死）**：推送里只放**卡片正文**（标题 / TL;DR / 为什么推你 /
候选圈与威胁 / 三栏日期 / 来源 / 链接）、**覆盖账**、**打分行**三部分。
**不得**把审核过程、配置疑点、内部状态、建议调整项写进推送。

**疑点在会话里说，不进推送（写死）**：审核过程中发现下列情况时，
**必须在与用户的 AI 会话里明确报告**，由用户决定是否调整；**不得**写进推送正文，
也**不得**因为"说了会引起注意"而静默不报：

1. **被无关圈挡下、但内容与课题方向确有重叠**的候选——报告标题、挡下原因、
   重叠之处，并说明"把对应无关圈词去掉就能收进来"；
2. **无关圈词过宽**（挡下的篇数明显多于保留篇数，且被挡的看起来对口）；
3. **查询词过泛**（如只用 `mRNA`、`high` 这类词，导致命中量异常大）；
4. **某来源连续多轮不可用**；
5. **同形异义造成的误判**（如 `Cap` 既是帽子又是衣壳蛋白基因，`cap1` 既是帽结构又是 CAP1 蛋白）。

   **第 1 层规则 · 词元召回（写死，全链路只用这一套）**

   1. **匹配范围 = 标题**。检索模板可用 `ABSTRACT`（见本节第 1 条），
      但**第 1 层本地过滤只看标题**（摘要仍可用于第 3 层的中文审核判断）。
      实测：含摘要时 19 条候选里 18 条噪音来自摘要偶然命中；
      只看标题后噪音 19→0，唯一相关的那条仍在。
   2. **切词**：空白、连字符、斜杠都切开（`PET-RAFT` → `pet` + `raft`）；
      去停用词（必须有 `of/in/on/to/by/at/as/is/are/the/and/for/with/from/…`
      这些功能词——缺了它们，标题里随便一个 `of` 就能让无关论文通过）；
      保留长度 ≥2 的词元（**不得**砍掉 `PE`、`SPR` 这类 2 字母词）。
   3. **词元命中判定**（对标题）：
      - 长词（≥5 字母）：标题中出现该词元子串即命中。**包含前缀变体**——
        `decapping` 含 `capping`、`demethylation` 含 `methylation`、
        `depolymerization` 含 `polymerization`，这些**算命中**（见第 4 条）；
      - 短词（≤4 字母）：必须**整词**命中（`cap` 不得命中 `capacity`/`capital`/`capture`）；
      - **词干补充**：词元去掉 `ation/ition/ing/ed/ion/es/s` 并还原重叠辅音得到词干
        （`capping` → `cap`）；词干与词元不同且长度 ≥3 时，**词干整词命中亦算命中**。
        这条是必需的：课题正主标题常写 `5' cap`、不写 `capping`。
   4. **不排除镜像词**（写死）：`decapping` 命中 `capping` 是**期望行为**。
      去帽与加帽、去甲基化与甲基化、解聚与聚合，属同一研究方向、共享同一竞争面；
      **词元层不判语义亲疏**，是否值得推送由第 3 层判定（说不出具体关系就按篇丢弃）。
   5. **保留条件**：
      - **单词查询**（查询只有 1 个词元）：该词元长度 ≥4 且是强词才留，
        否则判为不可用（返回 0）。实测 `cap` 单查会命中 "Sub-5% Cap Rate"、棒球帽、《Cap. 5》。
      - **多词查询**：命中 **≥1 个强词**即留。
      - **命中全部是弱词** → 挡；**命中 0 个** → 挡。
      - **强词** = 长度 >2 且不在弱词表内。
        **弱词表**（可参与命中，但不能单独代表一个多词主题）：
        泛词（`enzyme` `gene` `protein` `cell` `study` `effect` `role` `analysis`
        `method` `system` `mechanism` `structure` `function` `activity` `expression`
        `regulation` `pathway` `model` `design` `application` `novel` `human` `mouse` …）
        ∪ 短歧义词（`pe` `pet` `spr` `gel` `cap` `array` `assay`）
        ∪ **通用形容词**（`high` `low` `efficient` `efficiency` `enhanced` `improved`
        `rapid` `simple` `direct` `facile` `versatile` `robust` `scalable` `advanced`
        `sensitive` `selective` `stable` `optimal` `engineered` …）
        ∪ **结构性泛词**（`assembly` `assemblies` `self` `induced` `sequence` `sequences`
        `defined` `conjugate` `conjugates` `guided` `editing` `determinants`
        `alternative` `mediated` `dependent` …）。
        依据：实测查询 `capping enzyme` 若允许只靠 `enzyme` 命中，
        bioRxiv 单日 24 条候选 **24/24 全中**，最终 34 张卡 0 相关。
        **通用形容词同理且更危险**：工程卖点"high efficiency capping"生成的查询里，
        `high` 单独命中 bioRxiv 当日 413 条中的脑成像、服装热调节、城市排名等无关论文——
        一批 20 条候选里 19 条是噪音。弱词表必须覆盖形容词，不能只覆盖名词；
        复合查询拆出来的 `assembly` / `self` / `induced` / `sequence` / `defined` 同理——
        实测它们会放行基因组组装、衣壳组装、P-body 组装、核苷酸序列等无关论文。
   6. **词元总数为 0**（查询全由停用词或长度 <2 的词组成）→ **挡**，返回 0。
   7. **必须把「过滤前 / 过滤后条数」写进报告与日志**：某源若 `raw>0` 而过滤后 =0，
      报告必须显式列出，**不得**让它看起来像"这个源本来就没东西"。
   8. **全链路只允许一套过滤规则**（写死）。实测事故（2026-11-24）：实现里存在两套本地过滤，
      一套用于 OpenAlex/ChemRxiv，另一套裸子串用于 bioRxiv/medRxiv/Europe PMC/Crossref；
      结果在上面规则里加的修正只作用在两条源上，**修了等于没修**。

   **第 2 层 · 语义排序（本地 embedding，写死）**

   **为什么必须有这一层**：用户写 `mRNA capping`，论文写 `5' cap` / `m7G Cap`——
   **字面不匹配，语义几乎相同**。字符串规则**在原理上治不了这个**
   （放宽则淹、收紧则漏，只有一根旋钮）。第六轮实测丢掉的正是这类课题正主。

   - **时机**：第 1 层通过之后、送第 3 层中文审核之前。
   - **向量怎么来**：课题侧 = `embedding(课题描述 + 种子论文标题与摘要 + 检索词)`；
     候选侧 = `embedding(标题 + 摘要)`；相似度 = **余弦**。
   - **保留条件**：相似度 ≥ 阈值，或**每源各取 top-N**（两者取宽）。
     **阈值与 N 必须由实现跑一次校准得出**（用该课题已知的正/负样本），
     并把校准结果写进报告；**不得拍一个数字了事**。
   - **必须本地跑**：用 `sentence-transformers` 之类的**本地模型**，模型下载后可离线。
     **标题与摘要不得发给任何远端服务**——那会直接违反隐私边界。
   - **本层不可用时**（模型缺失、首次下载失败、算力不足）：
     **退化为"只做第 3 层"**，并在报告里**显式写明「语义排序层未启用」**。
     **不得静默跳过**——静默跳过会让用户以为精度是正常水平。
   - **不得用远端 embedding API 替代**（隐私），也**不得因为"跑不动"而取消这一层**
     （与"不许用预算换覆盖"同理：**慢不能换掉精度**）。

   **第 3 层 · 逐篇判定**：即后续的中文审核规则——**每篇必须写出与本课题的具体关系**，
   写不出来的**按篇丢弃并留痕**（不得整批拒收、也不得留着当噪音）。

   **三层各自的条数必须写进报告与日志**（`raw` → `召回后` → `排序后` → `推送`），
   否则"哪一层过严/过松"永远无法被发现——这正是前两版反复改坏却查不出的原因。
      **写死**：**所有**做本地过滤的来源（含整窗扫描的 bioRxiv / medRxiv、
      按 ISSN 拉回的 Crossref 刊源）必须调用**同一个**判定函数，不得各写一份。
2. **预印本源按领域选，不盲查 arXiv**：生物/医学题查 bioRxiv/medRxiv，CS/ML/物理题才查 arXiv，化学题查 ChemRxiv。实测「prime editing + off-target」在 arXiv 是 0 条——生物题查 arXiv 是浪费。
3. **Crossref 窗口检索**：`filter=from-online-pub-date:FROM,until-online-pub-date:TO,type:journal-article`，
   首屏带 `cursor=*`，`rows=50`，随后跟随 `next-cursor`；`sort=created&order=desc`。
   `created.date-time` 带秒（如 `2026-11-16T09:02:49Z`），可用于精确判断"新出现的记录"。
4. **arXiv 的日期区间只能用空格写 `TO`，写成 `+TO+` 会静默返回错结果**：
   正确写法 `search_query=cat:q-bio.BM AND submittedDate:[202611120000 TO 202611192359]`；
   若照搬 arXiv 文档示例里的 `+` 连接符，查询会被当成普通词法串，**不报错**，
   只是返回 1 条无意义结果。实测（2026-11-19，窗口 11-12～11-19）：

   | 写法 | `totalResults` | 返回条目日期 |
   |:---|:---|:---|
   | 空格 `TO`（无主题） | 8437 | 全在窗口内 |
   | 空格 `TO` + `cat:q-bio.BM` | 14 | 全在窗口内 |
   | `+TO+` | 1 | — |

   **这是"窗口在查询里"的一条真实例外检查点**：拿到异常少的条数，先怀疑连接符，
   而不是先相信"这个源本周就是没有新文章"（§9.3 第 2 条）。
5. **arXiv 的价值随领域陡变，生物题不要指望它**：同一窗口内 `cat:q-bio.BM`
   只有 14 条、约 2 条/天，而 arXiv 全库约 1200 条/天。CS/ML/物理/数学题有产出，
   湿实验生物题与化学题标题查询自然返回 0。
   **是否参与检索按领域定**（旧原文这里写"已接线、默认启用……无须再按课题领域手工开关"，
   与 §9.3 平台表的"生物/医学题默认不查"、以及 §14.9 第 10 条**直接冲突**，已作废）：
   **生物/医学题默认不查 arXiv；CS/ML/物理/数学题默认查。不得"全默认开"。**
   "已接线"只说明它**接得上**，不等于**每轮都查**（§9.3 平台表开头那条）。
6. **ChemRxiv 走 Crossref DOI 前缀 `10.26434`，不要打它的官方接口**：
   ChemRxiv / Figshare 的公开接口对非浏览器请求一律返回 **403**（POST、GET 均如此），
   没有可用的无 key 路径。可用路径是 Crossref 按前缀查：
   `GET api.crossref.org/prefixes/10.26434/works?filter=from-created-date:…,until-created-date:…`，
   实测 7 天窗口 `total-results = 454`，能按创建日期过滤。
   **代价要说清**：这条路只给元数据（标题 / DOI / 日期），拿不到摘要全文与 PDF。
   对"防抢发"够用（抢发信号只需标题+日期），对"理解竞争点"则要额外抓页面。
7. **ScienceDirect 不接入（已判定，非待办）**：Elsevier 官方接口无 key 直连返回
   **401 `Invalid API Key`**，免费 key 也不含全文权限。**它不等于 Cell 一家**——
   ScienceDirect 是 Elsevier 全平台（约 2600 本刊），目录只收了其中 Cell Press 14 本
   （Cell / Molecular Cell / Cell Reports / Cell Stem Cell / Cell Metabolism / Immunity /
   Neuron / Cancer Cell / Cell Host & Microbe / Cell Chemical Biology / Cell Genomics /
   Cell Reports Physical Science / Cell Reports Methods / One Earth），其余数千本并未覆盖。
   因此补覆盖的正确方式**不是**去接要付费的 ScienceDirect，而是把更多 Elsevier 刊
   **按 ISSN 加进 §9.2 目录、走 Crossref**——这条路免费、给标题+日期，正合本管线的判据。
8. **检索词与常见英文词 / 他领域缩写撞名时，必须加限定同现词**：
   一个方法名如果恰好也是常用词或别领域的缩写，只拿它去查会把**别的领域**的东西整批捞进来。
   实测（2026-11-21，"RAFT 找应用"首次运行，10 条候选里 3 条假阳性）：

   | 检索词 | 捞进来的东西 | 它其实是 |
   |:---|:---|:---|
   | `RAFT` | IS-RAFT | X 射线散斑追踪的**算法**名 |
   | `RAFT` | floating raft aquaponics | 鱼菜共生的**浮筏** |
   | `RAFT` | piled raft foundations | 土木的**桩筏基础** |

   正确做法：**裸词之外必须再加共现限定**（如 `RAFT polymerization`、`RAFT` + `polymer`），
   或改用该领域的**唯一性表述**。同类高危词还有 `PE`、`cap`、`gel`、`SPR` 等——
   **凡是"短、像普通单词、又像别领域缩写"的，都要加限定。**
   这条对**启发思路**尤其要紧：它的检索词最宽，假阳性也最多。

### 9.6 本地优先（隐私边界，强制执行）

- **默认不外发**：原始课题描述原文、种子全文、用户自己的 paper 全文、笔记、本地文件。
- **只向文献 API 外发"聚合后的查询文本"**：关键词/概念术语/方法名/对象名/课题组名/DOI/arXiv ID。对话原文从不传给 Europe PMC / PubMed / Crossref 等文献源。
- **用户主动选择云模型做理解时，先单独征得授权**：界面明确所选模型、数据用途与范围；允许发送当前对话 / 用户授权的课题描述给该模型用于形成画像。用户可改用本地模型 / DSH 宿主模型；不授权则不提供伪装的离线「AI 理解」。
- LLM 竞争解释默认只发"候选论文标题+摘要+时间+作者机构"（公开元数据）+ 用户确认后的竞争锚点，不额外发送原始全文。
- 凭据（API key / 通道密钥）**不入仓库、不写日志、不放入通知**，一律只存本地。
- **投递凭据（飞书 webhook / 邮箱授权码）只在本地设置里填，不得经由对话索取或回显。**
