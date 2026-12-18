## 3. 课题档案（project）数据结构

**本节描述实际在用的结构，不是设想。** 早期版本这里写过一套与实现不符的字段名
（`inputs` 写成对象、`stage` 写成中文、撞题画像叫 `scoop_profile`、`schedule` 用 `freq`），
照那套实现会得到一份本产品读不了的主档。现按真实结构改写。

### 3.1 主档位置与顶层结构

**本产品的全部课题存放在同一份主档里**；本 Skill 的实现只读写这一份，不各自维护副本。

- 默认位置：`~/.dsh/storages/stage-radar/project-registry.json`（可用环境变量覆盖）
- 顶层字段：

```json
{
  "schema_version": 1,
  "source_of_truth": "DSH / stage-radar",
  "consistency_rule": "本产品只读写本 registry；不得各自维护阶段/画像/推送卡",
  "projects": []
}
```

### 3.2 课题字段（真实结构）

```json
{
  "project_id": "capping-ivt",
  "name": "改造类人源加帽酶给 IVT mRNA 加帽",
  "stage": "active",
  "stage_evidence": {
    "session_id": "session-…",
    "seq": 506,
    "text": "用户原话片段（阶段判定的依据）"
  },
  "previously_confirmed_profile": {
    "novelty_points": ["cap1 methyltransferase", "m6A"],
    "engineering_points": ["IVT", "high efficiency capping"],
    "ignore_terms": ["vaccine", "viral", "antiviral"]
  },
  "inputs": ["mRNA capping", "capping enzyme", "cap1", "Cap-1"],
  "tracking_enabled": true,
  "schedule": { "frequency": "daily", "time": "09:00", "tz": "Asia/Shanghai" },
  "channels": ["feishu", "email"],
  "sources": ["Europe PMC（期刊+预印本）", "PubMed", "bioRxiv", "medRxiv"]
}
```

| 字段 | 类型 | 说明 |
|:---|:---|:---|
| `project_id` | 字符串 | 唯一标识，同时用作状态文件名与 outbox 目录名 |
| `stage` | **英文枚举** | `ideation` / `topic_selection` / `design` / `active`，对照见 3.3 |
| `stage_evidence` | 对象 | **阶段判定依据**（会话 id、消息序号、用户原话）。阶段**只由用户显式给出**，这里存依据，不存推断结果 |
| `previously_confirmed_profile` | 对象 | **撞题画像**：`novelty_points`（卖点子）/ `engineering_points`（卖实现）/ `ignore_terms`（无关圈）。**缺它不得启动防抢发** |
| `inputs` | **字符串数组** | 检索种子短语（不是对象，不分 keywords / seeds） |
| `tracking_enabled` | 布尔 | **是否已获用户明确授权每日推送**。未获授权的课题**不得投递** |
| `schedule` | 对象 | `frequency` / `time` / `tz`（是 `frequency`，不是 `freq`） |
| `channels` | 字符串数组 | `feishu` / `email` / `local`（本地推送，默认不外发；**不是** `feishu_webhook`） |
| `sources` | 字符串数组 | 本课题订阅的源。**期刊一律写成 `"<人可读名> <ISSN>"`**（如 `"Nature 0028-0836"`），**ISSN 必须出现**——它才是权威键（§14.11A）；平台源直接写 id（`europepmc` 等）。**不得**只写名字（跨实现就没法对上刊） |
| `negative_terms` | 对象（可选） | **歧义短词的负词表**：`{ "cap1": ["cyclase-associated", "cap1 gene", …] }`。§14.11E 要求"必须在主档里声明"，原文却没给字段——就是这里 |

可选字段：`scope_evolution`（方向演进说明）、`needs_dsh_review`（待用户在 DSH 里确认的事项）、
`negative_terms`（见上，有歧义短词时**必须**给）。

> **已推集合与打分历史不放在主档**，它们在状态文件与反馈记录里（见 3.4）。

> **产品的两端各自独立，主档不是"共享数据库"（写死，避免误解）：**
> - **电脑端** = 本 Skill（DSH 侧）：配置在**主档** `project-registry.json`，
>   刊源写 `sources`（`"<名> <ISSN>"` 或平台 id）。
> - **手机端** = 独立原生 App：配置在**本机**（`SourcePrefs`，按目录 id 存），
>   **不读也不写主档**。
> - **两端不互通、不同步**。手机上加/减的刊，电脑端不会跟着变，反之亦然。
> - 因此**不得**在任一端宣称"你订阅的 N 个源"时让对方听起来像同一份清单；
>   要说明"这是本端配置"。
> 这不是缺陷，是"本地优先、各自持有一份"的产品分工——但**必须说清楚**，
> 否则用户会以为在手机上改了、电脑端的推送也跟着改了。

### 3.3 阶段枚举对照（写死）

| 主档里的值 | 用户界面 / 文档里的名称 |
|:---|:---|
| `ideation` | 启发思路 |
| `topic_selection` | 选题中 |
| `design` | 定题设计实验 |
| `active` | 已开题未结题 |

**阶段由用户显式给出，绝不后台推断。** 用户说中文阶段名，写入主档时转成上表左列的值。

### 3.4 运行状态与 outbox（实现必需）

主档只存**课题事实**；**增量状态**另存，避免主档被频繁重写。

**状态文件**：`data/<project_id>.state.json`

```json
{
  "lookback_days": 3650,
  "cursor_fetch": "2026-11-24T09:00:10+08:00",
  "cursor_delivered": "2026-11-23T09:12:44+08:00",
  "cursor": "2026-11-24T09:00:10+08:00",
  "seen": ["pmid:42965021", "doi:10.1039/d6ob01411a"],
  "delivered": { "feishu": ["<paper_id>", "..."], "email": ["<paper_id>", "..."] },
  "delivered_note": "按 (课题, 论文, 通道) 记账；旧实现是单哈希，见 §13.1 的说明",
  "pending": null,
  "dropped_history": [ { "paper_id": "doi:…", "title": "…", "aliases": ["doi:…"],
                         "why": "与本课题无具体关系（须写具体）", "dropped_at": "…" } ],
  "dropped_total": 1,
  "uncoverable_days": [],
  "consecutive_fetch_failures": 0,
  "history_screen": {"completed_at": "2026-11-20T20:00:00+08:00",
                     "screened_sources": ["europepmc", "openalex", "pubmed"],
                     "total_titles": 486},
  "last_success": "…", "last_count": 0, "last_coverage": []
}
```

> **`first_pending_at` 不在 state 顶层（2026-11-24 更正，第十三轮点名为 C-2）**：
> 上一版本的状态示例把它列在顶层，而 §13.4 写死"**放在 `pending` 内层，不是 state 顶层**"，
> 且明确"停滞计时只认 `first_pending_at`"。
> **照顶层示例实现 → 计时读到 `null` → 12h/48h 告警永不触发**，正是 §5 要防的静默冻结。
> **现在本示例只有 `pending: null`；有积压时 `pending` 是 §13.4 那个规范形状，
> `first_pending_at` 在它里面。**

> **四个字段整体作废；`backlog_windows` 保留但只服务每日 24h 窗口
> （2026-11-24；第十二轮指出"一刀切禁写"与 §9.3 3b 正面互斥）**：
>
> | 字段 | 现在 |
> |:---|:---|
> | `backfill_windows` | **作废**（逐日翻页补历史已删除） |
> | `coverage_target_days` | **作废**（不再有"目标天数"这个概念） |
> | `current_window_days` | **作废**（不再按天记账） |
> | `backfill_done_days` | **作废**（不再有"已补天数"） |
> | **`backlog_windows`** | **保留**：只记**每日 24h 窗口**里"被截断、下轮优先补扫"的段（§9.3 规则 3b）。**初筛不用它**。 |
>
> 全历史由 §5.4 的**一次性全历史标题初筛**完成。
> **实现不得写入上面标"作废"的四个字段，也不得据它们计算任何账**；
> 读到旧状态里的这四个字段时忽略即可。
> **`backlog_windows` 仍要写**（否则每日窗口被截断后会静默丢段）。
> **取代它的是 `history_screen`**（初筛完成时刻 + 参与源 + 清单条数），
> 以及 §5.4 的**每源覆盖账**（`requests / server_hits / fetched / truncated / notes`）。

> **示例就是 schema，不是随手写的**：`cursor` 是**旧格式兼容名**（镜像取数游标），
> 新实现必须同时写 `cursor_fetch` 与 `cursor_delivered`；两者**本来就可以不同**
> （例如"已查到 11-24、已推送到 11-23、待审 3 篇"）。
> `pending` 是**单个对象**或 `null`；**它的形状以 §13.4 的规范形状为准**
> （`{first_pending_at, created_at, text, token, cursor, items, batch_ids}`），
> **不是**这里原先写的 `{text, token, cursor, ids}`——那个旧串**漏掉 `first_pending_at`**，
> 照抄会让停滞计时读到 `null`，**12h/48h 告警永不触发**（第十四轮点名 N-5）。
> 需要同时挂多批时**不要**把它改成数组——用 §13.4 的合并规则并进同一批。
>
> **~~`backfill_windows` 与 `backlog_windows` 是两条不同的队列~~（整段作废，见上）**
> **~~覆盖账本必须加得起来~~（整条作废）**：`coverage_target_days = 已覆盖 + 待补 + 洞`
> 这个等式随回补机制一起作废——**现在没有"待补天数"这个概念了**。
> 取而代之的是**初筛覆盖账**（每源请求数/服务端命中/取回数/是否触顶），
> 它衡量的是"这次初筛查了多少"，而不是"还欠多少天"。

| 字段 | 说明 |
|:---|:---|
| `cursor_fetch` | 检索已经跑到哪一刻。**取数成功即可推进**，不受审核是否完成影响（§13.4） |
| `cursor_delivered` | **推送**已结清到哪一刻。取值是**本轮窗口的末端**，**不是**"结算成功的时刻"——结算发生在检索之后（实测检索 09:02、结算 10:41），按"结算时刻"实现会**永久漏掉** 09:02–10:41 之间新公开的文章（§14.9 第 2 条）。**未结算不得推进**，且**单调不回退** |
| （兼容）`cursor` | 旧实现只用一个游标。**它按「取数游标」解释**——即 `cursor_fetch` 缺失时用它当 T_prev（§14.9 第 19 条）。**投递一律不得改写它**；只有取数推进时才跟随 `cursor_fetch` 一起写 |
| `seen` | **已处理集合**——含**已推送**与**已按篇丢弃**两类，存 ID 与全部别名。格式固定 `<scheme>:<value>`（§14.11B）。别名也要记，否则换个来源会重复推；丢弃项也要记，否则重叠窗口会反复捞回同一批噪音（§13.4） |
| `delivered` | **逐通道**结算记录（内容哈希）。飞书成功不等于邮件成功 |
| `pending` | 尚未结算完的待重试内容；**存在时不得推进 `cursor_delivered`**（取数游标不受影响） |
| `consecutive_fetch_failures` | 连续检索失败次数；达 3 次才通知用户 |
| `lookback_days` | 首次运行的回看天数（无 `cursor` 时使用）；**默认 3650（≈全部历史）**，见 §14.7⑦。**不得因为"跑得慢"而缩小它**——防抢发工具漏掉旧文献同样是失职 |

**outbox**：`data/outbox/<project_id>/latest.json`，供下游（前端 / 调试）读取本轮结果：

> **`window` / `batch_windows` / `coverage[].raw` / `coverage[].kept` 全部必填（写死）**。
> 第九轮实测：实现写出的 `latest.json` 里 `window` 是 `null`（而同一轮的日志里 window 是对的），
> `coverage` 每条只有 `source/status`、`raw` 与 `kept` 都是 `null`。
> 后果：**下游无从知道这批候选属于哪个时间窗**，也无从判断"某源取回很多却一条没留"
> ——而后者正是"过滤太严"的唯一可发现信号（§9.5 规则 8）。
> **`null` 不等于"没数据"，等于"这份产物不可用"**。

```json
{
  "schema_version": 1,
  "run_id": "capping-ivt-20261118T090218",
  "project_identity": "capping-ivt",
  "created_at": "2026-11-18T09:02:18+08:00",
  "window": ["2026-11-17T00:00:00+08:00", "2026-11-24T00:00:00+08:00"],
  "batch_windows": [["2026-11-17T00:00:00+08:00", "2026-11-24T00:00:00+08:00"]],
  "coverage": [ { "source": "pubmed", "status": "ok", "raw": 40, "kept": 12 } ],
  "cards": [],
  "status": "awaiting_ai",
  "reviewed": false
}
```

`status` 与 `reviewed` 的语义见 §13.1。

### 3.5 会话产出必须落盘（写死）

**为什么**：本产品在 skill 形态下**只有一个对话框**，没有 App 那样的课题列表界面。
「选题中」「定题设计实验」是会话式阶段，如果它们的产出只留在聊天记录里，
用户搁置几天再回来就找不到了。所以**产出必须落盘**。

- 这两个阶段每跑完一轮，**必须**把产出写成 `data/sessions/<project_id>/latest.json`：

```json
{
  "project_id": "raft-applications",
  "stage": "topic_selection",
  "created_at": "2026-11-20T22:00:00+08:00",
  "summary": "一句话说明这次聊到哪",
  "items": [{"label": "方向名", "why": "为什么值得做", "evidence": "支撑文献 / 缺口"}],
  "next_actions": ["等你和导师确认后再定题"]
}
```

- **不要停在原地等**：定题要几周（要调研、要和导师师兄师姐商量），
  **任何让 AI "挂在那等用户决定"的设计都是错的**。产出落盘后正常结束本轮。
- **一句话可恢复**：用户说"继续 <课题> 的选题 / 接着上次聊"时，
  **先读主档 + 该落盘文件**再回应；**不得要求用户复述，也不得让用户自己翻历史**。

- **先落盘**：先写交付文件骨架，边查边更新。

### 3.6 课题总览（写死）

用户问"我的课题都怎么样了 / 看下我的课题"时，**必须**输出一张表
（读主档 + 各状态文件 + 落盘产出）：

| 课题 | 阶段 | 每日推 | 上次可靠结算 | 上次产出 | 待办 |
|:---|:---|:---:|:---|:---|:---|

- 「待办」取自 `needs_dsh_review`、未结算的通道、连续检索失败。
- 这是 **skill 版的"课题列表"**：用户不必理解内部结构，一眼看到全部课题状态。
  有了它，"搁置某个课题"才不再等于"把它弄丢"。
- 可直接用 `tools/overview.py` 生成。

**怎么让用户知道有这个用法（写死，不许藏）**：用户不会凭空知道能说什么。
**不要为此单独说教**，而是在下面这些时机**顺带一句**：

- **建完课题时**：'想看所有课题的状态，说一句「我的课题都怎么样了」就行。'
- **会话式阶段产出落盘后**：'这次的我存在本地了，下次说「继续 <课题> 的选题」就能接着聊。'
- **用户表现出"我有几个课题来着 / 接下来该干嘛"时**：**主动给出总览，不等他问**。
- **用户问"你能做什么"时**：把上面这两句常用语列出来。

> 判据：**一个功能如果用户不知道它存在，就等于没有。**
> 但要"顺带说"，不要"专门教"——专门教会让对话变成说明书。
