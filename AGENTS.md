# AGENTS.md

> 给 AI 编码助手的仓库说明。人类请从 [`README.md`](README.md) 开始。
> 维护原则：**只写能验证的事实与命令**。仓库结构一变就改这里；宁可短，不可空。

## 一句话

LOOM（脉络）：把课堂板书持续织成一张可维护、可修正的知识网。
三端结构：Android 采集端 + Python 云端结构服务 + 网页整理台。

## 开工前读这三份

1. [`docs/01-项目概述.md`](docs/01-项目概述.md) —— 做什么，以及为什么不是又一个扫描工具
2. [`docs/02-技术方案.md`](docs/02-技术方案.md) —— 三段管道、四选一关系判定（挂载/扩展/新建/待定）、置信度如何分流
3. [`docs/05-进度与里程碑.md`](docs/05-进度与里程碑.md) —— 现在第几周、本周要交付什么

## 目录地图

| 路径 | 放什么 | 注意 |
| --- | --- | --- |
| `docs/01–04` | 比赛计划书正文，按章节拆分 | 内容与原稿一致，改动需人确认 |
| `docs/05` | 进度勾选表 | 每周五更新 |
| `docs/06` | 数据集、指标看板、标注规范 | 有实测数字就往「当前值」里填 |
| `docs/07` | 仓库本身的待办与匿名自查 | — |
| `app/` | Android 客户端（Kotlin + Compose） | W2 起才有代码 |
| `server/` | 云端结构服务：看图、两段式判定、树从内容长出来 | 已能跑，见 `server/README.md` |
| `datasets/` | 可提交的标注 CSV 与清单 | 照片不进仓库 |
| `scripts/` | 一次性脚本 | 默认要能"预览"，别一运行就产生副作用 |

## 命令（当前现状）

**server 的分类器已经能跑**（W2，只用标准库，离线也能跑测试）。在 `server/` 目录下：

```powershell
python -m loom.web                                                      # 网页演示，打开 http://127.0.0.1:8000
python -m loom.cli --items samples/items.jsonl --dry-run               # 只看提示词，不花钱
python -m unittest discover -s tests                                   # 不需要密钥
python -m loom.cli --items samples/items.jsonl --out out/result.csv    # 需要 LLM_API_KEY，见 server/.env.example
python -m loom.eval --items samples/gaoshu50.jsonl --out out/eval50.csv # 50 题评测
```

`python -m loom.web` 起来的就是完整接口服务（`/api/v1/*`，零依赖，带 CORS）。契约见 `server/API.md`。

建 Issue：`pwsh -File scripts/create-issues.ps1`（加 `-Apply` 才真建）。

以下命令**还不存在**，是后续要达到的形态，不要为了"让命令能跑"而凭空搭一套目录结构：

```bash
# app（W2 起）
./gradlew assembleDebug
```

## 硬规则

1. **不提交二进制与大文件**：`data/`、`photos/`、`*.apk`、`*.docx`、`*.jks`、`.env`、`local.properties`、模型权重。
2. **不碰历史**：不直接改 `main`；除非人明确要求，不执行 `git push`、`git reset --hard`、`git rebase`。
3. **不改提交物的事实**：`docs/01–04` 里的数字、指标、竞品结论是比赛材料，不要"顺手优化"，要改先问。
4. **不加依赖、不换服务商**：新增第三方库、更换识别服务或大模型供应商，先说清理由与成本。
5. **文档规范**：中文 + 全角标点；文件名不带空格和全角符号；Markdown 表格列数一致；行内代码用反引号。
6. **提交信息**：`类型(范围): 做了什么`，类型定义见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。
7. **产品红线**：不实现「拍题出答案」「一键总结」这类代做功能。只做知识点定位、卡点提示、原文回溯。
8. **匿名**：不写入成员姓名、院校、学号、邮箱；示例数据用「张三」「高数」「第三章 3.2」。

## 完成定义

| 你改了什么 | 算完成的标志 |
| --- | --- |
| 代码 | 能跑通 + 至少一条可复现的验证（命令或截图）+ 勾掉 `docs/05` 对应任务 |
| 评测/实验 | 数字回填到 [`docs/06-评测集与指标.md`](docs/06-评测集与指标.md) 的「当前值」 |
| 文档 | 链接能跳转（相对路径）、表格能渲染 |

不确定时：**先读 docs，再问人，不要猜着实现**——尤其不要猜数据模型（四张表：素材 / 节点 / 边 / 修订）。

## 刻意没写进来的

- 代码风格细则（ktlint / ruff 配置未定，定了再补）
- 部署与 CI（W7 之后再谈）
- 任何"要追求卓越""保证高质量"之类的口号——它们不可验证，对模型没有约束力
