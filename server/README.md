# server　云端结构服务

Python + FastAPI。当前已落地一个离线可演示的结构服务，负责把素材变成树上的一个节点。

## 管道（对应 §2.3.3）

```
图 → 裁边/矫正 → 版面分区 → 文字识别 / 公式识别(LaTeX) → MathML 符号索引
                                                    ↓
                                        候选生成三路 → 关系判定 → 置信度分流
```

## 刻意不做的事

- **不自研模型**：版面检测、公式识别都调现成服务，我们只写对齐逻辑、未归类箱、修订反馈这三块纯软件逻辑（§3.1）。
- **不存原图**：云端只存结构化结果（节点、边、LaTeX），原图 24 小时内清除（§2.3.7）。
- **不生成答案**：赛题要的是助教，不是代做（§1.5 创新点三）。

## 每张图必须留一条 trace

分区耗时、识别耗时、对齐置信度、是否被用户修正。这是定位错误和答辩讲数据的唯一依据。

## 本地跑起来

```bash
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # PowerShell；Git Bash 用 source .venv/Scripts/activate
pip install -r server\requirements.txt
uvicorn server.main:app --reload --host 127.0.0.1 --port 8765
```

密钥一律读环境变量：`OCR_API_KEY` / `LLM_API_KEY` 之类，**不要写进代码，也不要提交 `.env`**。

## 判定器：离线规则 / 真实大模型

`providers.RelationJudge` 是判定接口，现在有两种实现：

| 实现 | 什么时候用 | 50 题命中 | 50 题章节命中 | 平均耗时 |
| --- | --- | --- | --- | --- |
| `OfflineRelationJudge` | 没配密钥、没网、演示兜底 | 38% | 82% | 9 ms |
| `LLMJudge` | 配了 `LLM_API_KEY` 自动启用 | **70%** | **92%** | 3.8 s |

- 用哪个由 `providers.default_relation_judge()` 自动决定，`create_app` 不用传参。
- 大模型调用失败会自动退回离线规则，原因写在返回的 `fallbackReason` 里——网页不会因此打不开。
- 三路候选召回仍由 `engine.suggest_candidates()` 提供，只把「关系判定」这一步交给模型
  （docs/02 §2.3.1 的第 ② 步）。
- 只用标准库 `urllib`，不引 requests / openai SDK。

开启大模型：

```powershell
Copy-Item server\.env.example server\.env
# 填 LLM_API_KEY，然后照常 pwsh -File scripts/run-web.ps1
```

> 判定质量的两个已知问题：`扩展` 会新建子节点，容易被滥用（提示词里已明令只在新概念时使用）；
> 「两个候选分数接近」时会判待定，但在 50 题上几乎不触发。

## 评测（50 题）

```powershell
python -m server.eval                    # 大模型 + 离线规则 各跑一遍，出对比
python -m server.eval --judge llm
python -m server.eval --judge offline     # 不需要密钥
```

固定对照树 `server/eval/tree-gaoshu.json`（5 章 35 个知识点）+ 50 道大一上高数题
（`server/eval/gaoshu50.jsonl`，每条带 `gold`）。

**gold 是单人标注**，不是 docs/06 §4.2 要求的双人独立标注，所以这组数字只能当预检，
不要填进 docs/06 的「当前值」。

对照树里的节点摘要都是空的，候选召回只能靠标题——真实使用时节点带摘要，召回会更强，
所以线上的命中率应当高于这里的 70%。

## 当前实现

- SQLite 五张表：`assets`、`nodes`、`edges`、`revisions`、`books`。
- 上传原图只写本机 `server/data/uploads/`，不上传外部服务。
- 内置高数样张提供固定分区结果；任意上传图片进入 `manual_required`，等待人工补文字。
- 教材扉页：书名 / 作者 / 出版社 / 版次 / ISBN + 扉页照片（离线转人工核对）；章节通过 `book_id` 关联，挂章节时小节一起跟随，检索支持按教材过滤。
- 候选路：字符二元组余弦、字面相似度、LaTeX 符号交集。
- 阈值：`≥0.80` 自动执行，`0.55–0.80` 标黄待确认，`<0.55` 进入未归类箱。
- 单条修正、批量确认、节点改挂和编辑均写入 `revisions`。

运行测试：

```powershell
pip install -r server\requirements-dev.txt
python -m pytest -c server\pytest.ini
```
