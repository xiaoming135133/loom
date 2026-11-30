# LOOM · 脉络

> 笔记不是存下来的，是长出来的。

![后端测试](https://github.com/xiaoming135133/loom/actions/workflows/ci.yml/badge.svg)
![提交规范](https://github.com/xiaoming135133/loom/actions/workflows/commitlint.yml/badge.svg)

把课堂板书**持续**织成一张可维护、可修正的知识网。

| 项目 | 内容 |
| --- | --- |
| 参赛赛题 | 赛题一　AI 赋能学习生产力（面向移动终端） |
| 团队 | 讲解石组 |
| 作品形态 | Android 应用 + 云端结构服务 + 网页整理台 |
| 当前阶段 | W2 / 共 9 周　·　方案定稿，可运行网页 MVP 已落地 |

> **第一次来？** 往下翻到「文档导航 → ⭐ 必读」：四份、18 分钟，读完就能开工。
> 下面这份计划书有 368 行，**不用通读**。

## 这是什么

理工科学生一学期会拍下两三百张板书。拍下来不难，难的在后面：**找不到、连不上、用不上**。
现有工具已经把「拍清楚、认出来、按模块归类」做到了商品级水准，我们不重复这一段，只做认完之后那一步——
把**一次性的整理**，变成**可持续维护的增量结构**。

每张新照片进来，系统只回答一个问题：**它该长在哪？** 有把握就直接挂上去并说明理由；没把握就说「我不知道」，
先放进未归类箱，等攒够几条一次性问你。你改过的每一处，都会改变它下次的判断。

完整方案见 [`docs/01-项目概述.md`](docs/01-项目概述.md) 与 [`docs/02-技术方案.md`](docs/02-技术方案.md)。

## 现在能跑什么

**当前可以跑一个完整的网页演示闭环。** FastAPI + SQLite 服务与网页整理台已经落地，默认使用离线样张和确定性规则；真实 OCR / 大模型尚未接入，因此不能把演示结果当成真实识别准确率。

| 模块 | 首版范围 | 状态 |
| --- | --- | --- |
| 方案 / 计划书 | v1.0 | ✅ 定稿（W1） |
| 拍摄与版面分区 | 裁边、去阴影、文字/公式/图形分区 | ⬜ W2–W3（仍待真实模型） |
| 公式识别 | LaTeX + 保留原图 | 🟡 样张固定结果 / 上传人工确认 |
| 教材扉页登记 | 拍扉页留档 + 书名 / 版次 / ISBN + 章节挂教材 | 🟢 离线登记（OCR 待接） |
| 增量结构对齐 | 四种关系 + 置信度 + 未归类箱 | 🟢 离线规则原型 |
| 知识树与拖拽改挂 | 树视图、批量归类 | 🟢 网页 MVP |
| 三层检索 | 语义 / 符号 / 结构 | 🟡 离线启发式原型 |
| 错题本与复习闭环 | 五槽位、薄弱点优先 | ⬜ W8 |
| 网页整理台 | 手机 + 网页，平板复用网页 | 🟢 桌面/平板/手机响应式 MVP |

每周进度与验收状态见 [`docs/05-进度与里程碑.md`](docs/05-进度与里程碑.md)。

### 本地运行

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r server\requirements.txt
.\scripts\run-web.ps1
```

打开 <http://127.0.0.1:8765>。API 文档在 <http://127.0.0.1:8765/docs>。

测试与浏览器验收：

```powershell
pip install -r server\requirements-dev.txt
python -m pytest -c server\pytest.ini
# 服务启动后，用本机 Edge 做无头验收
python scripts\ui_smoke.py
```

## 文档导航

### ⭐ 必读（第一次来，约 18 分钟，按顺序）

1. **本页** —— 5 分钟：产品是什么、现在到哪。读完就够了，不用再往下翻计划书。
2. [`CONTRIBUTING.md`](CONTRIBUTING.md) —— 6 分钟：分支怎么开、提交信息怎么写、PR 谁合。第一周读一次，后面八周都不用再问。
3. [`docs/05-进度与里程碑.md`](docs/05-进度与里程碑.md) —— 6 分钟：现在第几周、本周交付什么、什么情况该砍范围。
4. [`docs/git-常用命令.md`](docs/git-常用命令.md) —— 4 分钟：`clone → 分支 → commit → push` 六条命令 + 三条红线。**第一次用 git 的人必读**，已经会的可以跳过。

> 只读这四份就够开工了。其余文档都是"用到才翻"的，见下表。

### 其余文档（查阅型，用到再翻）

| 文件 | 什么时候读 |
| --- | --- |
| [`docs/01-项目概述.md`](docs/01-项目概述.md) | 想懂产品思路、或要跟评委/队友讲清"为什么不是又一个扫描工具"时 |
| [`docs/02-技术方案.md`](docs/02-技术方案.md) | 动手写对齐/识别/检索之前，按节查 |
| [`docs/03-项目计划.md`](docs/03-项目计划.md) | 排期要调整、或被问"风险怎么应对"时 |
| [`docs/04-附录-演示与评分对照.md`](docs/04-附录-演示与评分对照.md) | 录演示视频时（附录 A）、提交前逐条对照评分标准时（附录 B） |
| [`docs/06-评测集与指标.md`](docs/06-评测集与指标.md) | **每周五**：把跑出来的数字填进「当前值」 |
| [`docs/07-整改清单.md`](docs/07-整改清单.md) | 改仓库名、提交前匿名自查时 |
| [`AGENTS.md`](AGENTS.md) | 不用人读——它是给 AI 编码助手的说明 |

## 目录结构

```
.
├── README.md               门面：是什么、现在能跑什么、文档在哪
├── CONTRIBUTING.md         分支、提交、PR、文件与密钥规则
├── .editorconfig           统一换行 LF 与编码，避免 Windows 混用撑爆 diff
├── .gitignore              Android / Python / 数据 / 密钥
├── docs/                   全部文字资产（Markdown 优先）
│   ├── 01-项目概述.md … 07-整改清单.md
│   ├── git-常用命令.md
│   └── assets/             图片与截图
├── app/                    Android 客户端（Kotlin + Compose），W2 起
├── server/                 云端结构服务（Python + FastAPI），W2 起
├── web/                    可运行网页整理台（无前端构建依赖）
├── datasets/               可提交的标注与清单，照片不进仓库
├── scripts/                建 Issue、生成样张、启动与无头验收脚本
└── .github/                PR 模板、Issue 表单、CI
```

## 参与开发

```bash
git clone https://github.com/xiaoming135133/jiangjieshicangku.git   # 改名后地址会变成 .../loom，旧地址自动跳转
cd jiangjieshicangku
git switch -c feat/<模块>-<短描述>     # 不要直接改 main
# 改完：一次提交只做一件事，信息写清做了什么
git add -A && git commit -m "feat(align): 加入符号路候选召回"
git push -u origin HEAD                # 到网页开 PR，自己先看一遍 diff
```

- 分支、提交信息、PR 规则：[`CONTRIBUTING.md`](CONTRIBUTING.md)
- 本周要做什么：[`docs/05-进度与里程碑.md`](docs/05-进度与里程碑.md) 与仓库 Issues
- 第一次用 git：先读 [`docs/git-常用命令.md`](docs/git-常用命令.md)
- 用 AI 写代码（Cursor / Copilot / Codex / Claude Code 等）：让它先读 [`AGENTS.md`](AGENTS.md)，红线、目录地图、验证方式都在里面，换个工具也不用重讲一遍

## 一点说明

- 按大赛匿名评审要求，仓库内文档不含院校名称与成员姓名；提交前请对照 [`docs/07-整改清单.md`](docs/07-整改清单.md) 做一次自查。
- 比赛期间保留所有权利（暂未选择开源许可证），赛后视情况放开。
