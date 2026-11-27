# AI新视野 · 研会 AI 资讯采编

面向研究生的 AI 选题工具。编辑可以从每条候选回到论文、项目说明或研究机构原文，看到它解决了什么问题、同学能试什么，以及哪些说法还需要核对。

**[先读三条样稿](examples/2026-11-27/本周试读.md)**　·　**[看现成日报经过筛选的效果](docs/现成日报实测.md)**　·　**[看带原文和热度的五条选题](examples/2026-11-27/编辑选题单.md)**

## 两种采集方式

- **直接读一手来源。** 22 路配置覆盖高校、科研机构、arXiv 三个分类、项目官方博客、魔搭六个发布者和四个 PyPI 软件包。能核对到对应条目时，附上论文或博文点赞、模型仓库下载与点赞、软件包近七天下载。每项保留指标对象和观测时间。软件包下载包含不同版本和自动安装。[来源清单](sources.json)
- **接入已有 AI 日报。** 直接消费 AI News Tracker 已经整理好的 Markdown 归档，常规采集查找最近一期。程序逐条核对发布者、原文域名、日期和正文，按原文地址合并重复线索。编辑可单独重跑指定一期，也可读上游脚本在本机刚生成的一期。[上游项目](https://github.com/aredwan-xyz/ai-news-tracker)

## 怎么选

校内 MaaS 复用 bit-student-feed 的调用客户端。程序先暂缓明显偏题或超出栏目范围的内容，再让模型按标题和短摘要提名，接着读取原文摘录，给出事实摘要、读者可以尝试的问题、核稿边界和原文引句。程序逐条校验材料编号、引句和输出格式。热度单列供编辑参考。研究严谨、贴近同学、说明局限的题目即使缺少热度读数也可以入选。[客户端版本](https://github.com/lankerr/bit-student-feed/tree/585b497f4dbc6825ed248e6f2c9af30f58a0f22f) · [其他研会的做法](docs/高校研会案例.md)

11 月 27 日的七天联合采集实跑获得 528 条独立材料，其中 32 条有可核热度。另一次为制作样刊而进行的 30 天试采得到 616 条独立材料，MaaS 初筛 579 条、精审核验通过 45 条，编辑校订 5 条，另编 3 条读者试稿。30 天指允许纳入的日期范围，各站 RSS 和网页列表能回看的长度不同。[样刊运行记录](examples/2026-11-27/运行记录.json) · [五条入选数据](examples/2026-11-27/入选条目.csv)

## 运行

需要 Python 3.11 或更高版本和 Git。以下命令适用于 PowerShell。

```powershell
git clone https://github.com/lankerr/ai-horizons-feed.git
cd ai-horizons-feed
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python editor.py --days 7 --review 0
```

macOS 或 Linux 将命令中的 `.\.venv\Scripts\python` 换成 `./.venv/bin/python`。公开采集可直接运行。输出在 `样刊/YYYY-MM-DD/`，包含全量候选 CSV、Markdown 选题单和分来源运行记录。首次只采集时，合格线索显示为“待精审”。

### 使用 MaaS 整理候选

配置校内 MaaS 凭据的环境变量 `BIT_AGENT_API_KEY`，或用 `BIT_MAAS_ENV` 指向自己保存于仓库外的配置文件。校内服务需要相应的账户和网络权限。在同一工作目录运行可以复用已完成的审核和调用计数。

```powershell
.\.venv\Scripts\python editor.py --days 7 --review 48
# 用已采集的本地快照继续审下一批，日期替换为自己的采集日
.\.venv\Scripts\python editor.py --resume 2026-11-27 --review 24
```

`--review` 控制本次新精读的条数。每日请求上限由 `BIT_AGENT_DAILY_REQUEST_LIMIT` 控制，默认 20 次。程序按本地账本计数。采集源失败或模型调用中断时，可从运行记录定位原因，已完成的有效审核保存在本地。

### 复跑上游对照

这条命令固定上游日报版本，重新打开当时链接的一手网页。网页内容、可访问性和点赞数可能随时间变化。

```powershell
.\.venv\Scripts\python editor.py --tracker-date 2026-11-26 --tracker-ref 7d567243be15a2003e23c58e43965efb889e42fc --days 7 --review 0
```

结果在 `样刊/上游对照/2026-11-26/`。GitHub 的 **Actions → 复跑公开日报对照 → Run workflow** 可运行同一实验，流程摘要展示各类分流数量，附件保存运行记录。运行测试用 `python -m unittest discover -s tests`。
