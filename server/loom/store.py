"""仓库：知识树 + 已归档内容 + 未归类箱。

树是长出来的——不是预先定义好章节再往里填，而是内容来了、被接受了，
才多一个节点（§1.5 创新点一）。

一条内容可以挂到多个节（一道题同时考两个知识点），所以条目上存的是 `links`：
一条内容对多个节点，就是多条边——这正是四张表里「边」的形态。

存成一个 JSON 快照，不是数据库：四张表的字段还没评审，不猜。
等评审过了把这里换成 SQLite 即可，外面调用方式不用动。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .tree import Node, Tree


class Repo:
    def __init__(self, path: str | Path, course: str = "我的高数") -> None:
        self.path = Path(path)
        self.data: dict = {"course": course, "node_seq": 0, "nodes": [], "items": [], "inbox": []}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
        self.data.setdefault("course", course)
        self.data.setdefault("node_seq", 0)
        self.data.setdefault("nodes", [])
        self.data.setdefault("items", [])
        self.data.setdefault("inbox", [])
        self.data.setdefault("item_seq", len(self.data["items"]) + len(self.data["inbox"]))
        self.data.setdefault("revisions", [])
        self.data.setdefault("revision_seq", 0)

    # ---- 树 ----

    def tree(self) -> Tree:
        nodes = [
            Node(id=str(n["id"]), title=str(n["title"]), parent=n.get("parent"))
            for n in self.data["nodes"]
        ]
        return Tree(nodes, course=self.data.get("course", ""))

    def add_node(self, title: str, parent: str | None = None) -> str:
        self.data["node_seq"] += 1
        node_id = f"n{self.data['node_seq']:03d}"
        self.data["nodes"].append({"id": node_id, "title": title, "parent": parent})
        self.save()
        return node_id

    # ---- 内容 ----

    def add(
        self,
        *,
        content: str,
        relation: str,
        confidence: float,
        action: str,
        reason: str,
        links: list[dict] | None = None,
        image: str = "",
        latex: str = "",
        proposal: dict | None = None,
    ) -> dict:
        """links 每项：{chapter_id, chapter_title, section_id, section_title}"""
        self.data["item_seq"] += 1
        entry = {
            "id": f"it{self.data['item_seq']:04d}",
            "content": content,
            "latex": latex,
            "image": image,
            "relation": relation,
            "links": links or [],
            "confidence": confidence,
            "action": action,
            "reason": reason,
            "proposal": proposal or {},
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        if action == "inbox":
            self.data["inbox"].append(entry)
        else:
            self.data["items"].append(entry)
        self.save()
        return entry

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def count(self) -> int:
        return len(self.data["items"]) + len(self.data["inbox"])
