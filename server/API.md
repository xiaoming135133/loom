# 接口契约 v1

> 给前端（网页整理台）照着写的那一份。改这里之前先和后端对一句。
> 服务怎么起见 [`README.md`](README.md)：`python -m loom.web` → <http://127.0.0.1:8000>

## 约定

- 前缀统一 `/api/v1`，路径里的 id 一律用字符串。
- 请求体、响应体都是 **UTF-8 JSON**。
- 所有响应都带 `Access-Control-Allow-Origin: *`，前端 dev server（5173 / 3000）可以直接调。
  上线前要收窄成具体域名。
- 时间一律是本地时间字符串 `YYYY-MM-DD HH:MM:SS`。

### 响应信封

成功：

```json
{ "ok": true, "data": { } }
```

失败：

```json
{ "ok": false, "error": { "code": "unknown_section", "message": "没有这个节：n999" } }
```

HTTP 状态码有意义，前端按状态码分大类、按 `code` 分细分：

| 状态 | 什么时候 |
| --- | --- |
| 200 | 成功 |
| 201 | 创建成功（提交内容） |
| 400 | 请求本身有问题（JSON 坏了、参数缺） |
| 404 | id 不存在 |
| 409 | 状态冲突（节点非空、重复确认） |
| 413 | 图片太大（上限 8 MB） |
| 422 | 语义不合法（节 id 指到了章、box 里的内容已归好） |
| 502 | 上游模型调用失败 |

常见 `code`：`not_found` `unknown_section` `not_a_section` `node_not_empty`
`empty_title` `title_too_long` `empty_request` `unreadable_image` `bad_json`
`missing_section_ids` `not_in_inbox` `llm_error`

---

## 数据结构

### 节点（章 / 节）

```json
{ "id": "n001", "title": "函数与极限", "sections": [] }
```

树只有两层：`chapters[].sections[]`，没有更深的层级。

### 条目（一条内容）

```json
{
  "id": "it0001",
  "content": "求 lim(x→0) sin3x/tan5x",
  "latex": "",
  "image": "/uploads/1730000000-a1b2c3d4.png",
  "relation": "挂载",
  "confidence": 0.88,
  "action": "auto",
  "reason": "等价无穷小",
  "links": [
    {
      "chapter_id": "n001",
      "chapter_title": "函数与极限",
      "section_id": "n002",
      "section_title": "无穷小的比较"
    }
  ],
  "created_at": "2026-11-29 21:40:00"
}
```

- `image` 已经是可直接放进 `<img src>` 的路径；没有图片时是空串。
- `links` 是**多对多**：一道题同时考两个知识点就会有两项。前端按它是数组来写。
- `action`：`auto`（≥0.80 直接归入）／`confirm`（0.55–0.80 标黄）／`inbox`（进未归类箱）。
- `relation`：`挂载`／`扩展`／`新建`／`待定`，含义见 [`../docs/02-技术方案.md`](../docs/02-技术方案.md) §2.3.1。

### 修订（修正即反馈的落点）

```json
{
  "id": "rv0001",
  "kind": "item_relink",
  "target_id": "it0001",
  "suggested": { "relation": "挂载", "confidence": 0.88, "links": [ … ] },
  "chosen": { "links": [ … ] },
  "time_to_decide_ms": 4200,
  "created_at": "2026-11-29 21:42:10"
}
```

`kind`：`item_relink`（改挂）／`item_delete`（删内容）／`node_rename`（改名）／
`node_delete`（删节点）／`inbox_confirm`（确认箱里的内容）。

---

## 端点

### GET /api/v1/health

```json
{ "ok": true, "data": { "status": "ok", "version": "1", "model": "deepseek-flash" } }
```

### GET /api/v1/tree

主视图。一次拿全树 + 每个节下的内容 + 未归类箱，前端首屏只调这一个。

```json
{
  "ok": true,
  "data": {
    "course": "我的高数",
    "counts": { "items": 5, "links": 7, "inbox": 1, "chapters": 4, "sections": 9 },
    "chapters": [
      {
        "id": "n001",
        "title": "函数与极限",
        "sections": [
          { "id": "n002", "title": "无穷小的比较", "items": [ { "id": "it0001", "…": "…" } ] }
        ]
      }
    ],
    "inbox": [ { "id": "it0009", "…": "…" } ]
  }
}
```

> 注意：同一条内容如果挂了两个节，会在两个 `sections[].items` 里各出现一次，这是有意的。

### POST /api/v1/items

提交一条内容：**要么给图片，要么给文字**。给了文字就不读图（省钱也快）。

请求：

```json
{ "text": "用拉格朗日中值定理证明 …", "data": "<base64>", "filename": "photo.png" }
```

- `text` 和 `data` 至少给一个；都给了以 `text` 为准。
- `data` 是纯 base64，不带 `data:image/png;base64,` 前缀也行，带了会自动剥掉。
- 支持 png / jpg / webp / gif，上限 8 MB。

响应（201）：

```json
{
  "ok": true,
  "data": {
    "source": "image",
    "item": { "id": "it0001", "…": "…" },
    "created": [ { "kind": "chapter", "id": "n001", "title": "函数与极限" } ],
    "classification": {
      "relation": "扩展",
      "confidence": 0.88,
      "action": "auto",
      "reason": "等价无穷小",
      "multi": false
    },
    "tree": { "…": "同 GET /tree" }
  }
}
```

`created` 是这次**新长出来的节点**（章或节），用来做「树又长大了一点」的动效；
没新建就是空数组。`tree` 直接回传整棵树，前端不用再请求一次。

### PATCH /api/v1/items/{id}

改挂。这是前端「拖一下就能改」对应的接口。

请求：

```json
{ "section_ids": ["n002", "n007"], "time_to_decide_ms": 4200 }
```

- `section_ids` 是**全量覆盖**，不是增量：传空数组等于摘掉所有挂载。
- `time_to_decide_ms` 可选，前端能算出用户犹豫多久就传，答辩要讲这个数。
- 只能挂到「节」上；传了章的 id 会返回 422 `not_a_section`。

响应：修改后的条目（同 `item` 结构）。

### DELETE /api/v1/items/{id}

```json
{ "ok": true, "data": { "deleted": "it0001" } }
```

### PATCH /api/v1/nodes/{id}

改名。目前只支持改标题，不支持移动到别的章（拖动节点是 W5 的事）。

```json
{ "title": "极限与连续" }
```

响应：`{ "id": "n001", "title": "极限与连续", "previous": "函数与极限" }`

### DELETE /api/v1/nodes/{id}

删节点（连同它的子节点）。**节点下还有内容会被拒绝**，返回 409 `node_not_empty`。

```json
{ "ok": true, "data": { "deleted": ["n002"] } }
```

### GET /api/v1/inbox

未归类箱。返回条目数组，结构和 `/tree` 里的 `inbox` 一样。

### POST /api/v1/inbox/{id}/confirm

把箱子里的一条挂到指定节——这就是「批量确认」的基础动作，前端循环调用即可。

```json
{ "section_ids": ["n002"] }
```

成功后被确认的条目从 `inbox` 移到 `items`，`action` 变成 `auto`。

### GET /api/v1/revisions?item_id=it0001

修订记录。不带 `item_id` 就返回全部。这是「修正即反馈」和答辩讲数据的原始材料。

### POST /api/v1/reset

清空仓库（演示用，前端要二次确认）。响应同 `GET /tree`。

---

## 还没做的（前端别指望）

| 缺什么 | 影响 |
| --- | --- |
| 鉴权 | 现在谁都能调，只在本机跑 |
| 分页 | `/tree` 一次返回全部，几百条以内没问题 |
| 并发控制 | 快照是整文件重写，两个人同时上传可能互相覆盖 |
| 节点移动 / 合并 | 只能改名和删，不能把一节挪到另一章 |
| 检索 | 三层检索还没做，没有 `/search` |
| 图片生命周期 | 原图永久留在 `uploads/`，计划是 24 小时清除 |

## 快速自测

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/tree
curl -X POST http://127.0.0.1:8000/api/v1/items \
     -H "Content-Type: application/json" \
     -d '{"text":"求 lim(x→0) sin3x/tan5x"}'
```

PowerShell 用 `Invoke-RestMethod`，注意中文要 `-ContentType 'application/json; charset=utf-8'`。
