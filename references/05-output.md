## 10. 输出格式（结构化 schema）

每日对每个课题产出一份；附人类可读 Markdown 版。

```json
{
  "project_id": "...",
  "stage": "启发思路 | 选题中 | 定题设计实验 | 已开题未结题",
  "date": "运行日期",
  "query_summary": "本地提炼后实际外发的聚合查询文本",
  "map": { "kind": "transfer | coverage | proximity | competition", "clusters": [{"label":"...","papers":["..."]}] },
  "candidates": [
    {
      "rank": 1,
      "title": "...",
      "source": ["europepmc", "pubmed"],
      "id": "openalex_id / arxiv_id / doi",
      "aliases": ["doi:...", "pmid:...", "pmcid:...", "openalex:..."],
      "url": "原文链接",
      "tl_dr": "一句话学术概述：这篇自己做了什么（对象/方法/结果），不含与你的关系",
      "reason": "为什么推给你（阶段对应：启发:可迁移 / 选题中:方向 / 定题:前人·类似思路·方法可复用 / 已开题:竞争解释）",
      "threat": "高|中|低（仅已开题未结题）",
      "hit_circle": "fatal|degrade|ignore（仅已开题未结题，按用户撞题画像判定）",
      "is_competitor": true,
      "dates": {
        "submission": "投稿/收稿日（received）；取不到写「未取得」",
        "online": "在线公开日（first/electronic publication）；这张卡的新鲜度以此为准",
        "issue": "见刊日（print/issue）；取不到写「未取得」"
      }
    }
  ]
}
```

> **这一段是唯一正式 schema，其余各处若与之冲突，以本段为准**（原文这几处曾经三种答案，
> 导致实现必须违反 §10 才能通过校验——第五轮复测点名）：
> - **`is_competitor`**（布尔）必须存在：§12 要求"非竞争"可被机器读到、并要求拒收
>   "威胁档高却 `is_competitor=false`"的矛盾组合；原 schema 里没有这个字段。
> - **日期必须是三栏**（`dates.submission` / `dates.online` / `dates.issue`），
>   不是单个 `date`：§13.2 明令"投稿日 / 在线公开日 / 见刊日"各占一栏、取不到写「未取得」，
>   且禁止拿投稿日或索引日冒充首次公开。原有的单 `date` 字段**删除**。
> - **`aliases`** 必须带：投递成功要把 `paper_id` 与**全部别名**写入 `seen`（§13.4 / §14.11B），
>   没有别名就只能记一个 id，换个来源会重复推送。
> - **`source` 必须是数组，且取值只能是 §14.11A 的 8 个平台 id 或 `crossref:<刊id>`**
>   （`europepmc` / `pubmed` / `openalex` / `biorxiv` / `medrxiv` / `arxiv` /
>   `chemrxiv` / `sciencedirect`）。
>   **原文这里写的是 `"openalex | arxiv | biorxiv | medrxiv | journal"`——错的**：
>   它缺 `europepmc`、`pubmed`、`chemrxiv`，而 §14.10B **明令**主题查全必须走 Europe PMC，
>   照原文实现**写不出一张合法卡片**（第六轮复测实测撞到）；
>   而 `journal` 不是任何 id。**同一篇常被多个源命中，§13.2 又要求"列全"，单值字段根本装不下。**

- 推送形态字段（`rank` 编号 + `title` + `tl_dr`(文章学术概述) + `reason`(为什么推你) + `source` + **三栏日期**（投稿 / 在线公开 / 见刊，取不到写「未取得」，见 §10 与 §13.2）+ `url`）即投递层卡片内容，**推摘要+理由+链接，不推全文**（见 README §推送形态）。**不放逐篇打分按钮**（IM 单向收不到），改为推送末尾一句固定引导。
- **三条铁律**：①每篇候选按 `rank` 顺序编号（#1、#2…）；②`tl_dr` 只概述文章本身（学术化，讲它自己做了什么），`reason` 才讲“与你课题的关系”，两者不得重叠；③推送末尾统一附一句固定引导：“给文章打分（附编号）”那句（见 §8）。飞书只发已定稿的文章推送；方向确认等对话性步骤只在产品 AI 里做（见 §0 铁律 4）。

## 11. 依赖

- **运行环境**：Python ≥3.9（`urllib`/`requests`）。
- **检索源**：预印本 API（bioRxiv/medRxiv/arXiv/ChemRxiv）、聚合库 API（Europe PMC / PubMed E-utilities / OpenAlex / Crossref）、**按 ISSN 查 Crossref 的刊源目录（§9.2）**。
  **除 OpenAlex 外均可无 key 使用**；**OpenAlex 已不再是"免费无 key"**——见下方警告。

  > **OpenAlex 必须配 API key，否则会整体消失（第四轮独立复测实测，原文"均免费无 key"已过时）。**
  > 无 key 时它按**共享 IP 的每日预算**（1000 次）计数，耗尽后直接返回：
  >
  > ```json
  > {"error":"Rate limit exceeded",
  >  "message":"...counts against the free daily budget shared by everyone on your
  >             network's IP address, and that budget is used up ($0 remaining;
  >             resets at midnight UTC).",
  >  "reason":"daily_budget","retryAfter":18203,"dailyRemainingUsd":0,"creditsRequired":10}
  > ```
  >
  > `retryAfter ≈ 5 小时`，且**这是共享预算，不是你一个人用超的**。
  > 因此两条既有规则对它**失效**：
  > - §14.7"429 本身不可怕、重试即可"——**对这类 429，退避重试毫无意义**；
  > - §14.5"就地补跑同一窗口直到查全"——**不可能赢**，只会空转到天亮。
  >
  > **必须写死**：实现要么要求用户配 OpenAlex key，
  > 要么在识别到 `reason:"daily_budget"` 时**立刻放弃该源并如实报"未覆盖"**（§9.3 规则 1），
  > **不得**把它当成"暂时性问题"反复重试，**更不得**把它的缺席说成"没有新文章"。
  > **归类写死**：这属于 **§9.3 规则 3b 的 C 类·源不可用**（不是 B 类失败）——
  > **不阻塞 `cursor_fetch`**，但必须计入"本轮未覆盖"。
  > 理由：它是当日额度问题、重试无意义（UTC 午夜才重置）；按 B 类处理会让该课题整天推不动。
  > **注意与"预算"区分**：这里说的是**服务端给的日额度**（我们无法突破），
  > 不是我们自己给自己设的"请求预算"——后者已作废（§14.7⑨）。
- **可选**：`feedparser`（解析仍可用的期刊 RSS，作为加速补充）；`sentence-transformers`（本地 embedding，定题阶段语义重排）；本地 LLM（竞争解释 / TL;DR，可选但推荐）。
- **不需要**：数据库、云端服务。课题档案可用本地 JSON/SQLite 持久化（跨天去重与打分历史需要）。
- **本 Skill 负责推送的定义，不负责闹钟**：`channels`（推到哪）、`schedule`（几点推）、推送形态（§10）、投递适配器规格（§13）都由本 Skill 规定；
  但 **Skill 是被读的文档，自己不会响**——到点触发要靠宿主提供（DSH 定时任务，或系统计划任务跑一个每日入口）。
- **该入口由谁提供**：先找本机是否已有实现；**没有时由 AI 照着 §14 现场写出来**（最小集合见 §14.6），
  再让定时器指向它。**分工是「本 Skill 定方式与时间 → AI 落地实现并建定时器 → 适配器负责发送」。**
  > 早前这里曾写"本 Skill 不知道推送存在，不关心投递通道"，与 §3 / §5 / §13 自相矛盾，已删除。
  > 也不得把"实现侧负责"理解成"与 AI 无关"——若无现成实现，落地实现正是 AI 的责任（§5 规则 2）。

## 12. 失败与诚实边界

- 某课题某阶段检索 0 结果 → 如实报“该阶段无命中”，不硬凑、不编造。
- 种子解析失败 → 请用户补 DOI/ID，不拿模糊标题硬搜。
- 防抢发阶段把“相关性”冒充“竞争性” → 禁止；没有竞争解释的论文**不得进入已开题未结题的候选列表**（可落入“低威胁/仅相关”附注，但必须显式标注“非竞争”）。
  **这句话必须有承载它的字段，否则"显式标注"只存在于正文里、机器读不到**
  （第四轮独立复测实测：只能在 `reason_zh` 正文里写一句"（非竞争）"）：
  **卡片 schema 必须有一个布尔字段 `is_competitor`**
  （`true` = 构成竞争；`false` = 仅相关、非竞争）。
  约束：`hit_circle == "ignore"` 或威胁档为"低"时，**允许** `is_competitor=false`；
  但**不得**出现"威胁档高却 `is_competitor=false`"这种自相矛盾的组合——
  校验器应把这种卡片判为不合法并拒收。
- 无重合核查有重合 → 必须如实列风险，不放行，不替用户做“换题”决定。
- **源相关（见 §9.3）**：
  - 某源本轮 0 篇 → 只说“该源本窗口 0 篇”，**不得说该源失效，也不得说该源已覆盖**。
  - 某源翻页/请求失败 → 必须暴露具体来源与错误（HTTP 码/解析失败/游标异常），并**拒绝推进游标**；不得用“AI 审核失败”之类笼统说法盖住底层错误。
  - 订阅了但当前查不动的源 → 必须显式列出“本轮未覆盖”，不得静默当作已查。
  - 不得用同族主刊代表子刊（Nature ≠ Nature 子刊；JACS ≠ ACS 全族；Vita ≠ Vita 子刊）。
  - 未核验（`PENDING`）的刊源不得进入默认订阅，也不得出现在“本轮已检索”的表述里。
  - 投递凭据（webhook / SMTP 授权码）不得经由对话索取、回显或写入推送内容。
