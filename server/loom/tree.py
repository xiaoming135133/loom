"""知识树：节点只有 id / 标题 / 父节点。

这棵树是从内容里长出来的（§1.5 创新点一），所以不假设固定形态：
**没有课程根**——最顶层的节点就是「章」，它的孩子是「节」。
一开始一个节点都没有，内容来了才往上长。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


class TreeError(ValueError):
    """树数据不合法：父节点不存在、成环、id 重复。"""


@dataclass(frozen=True)
class Node:
    id: str
    title: str
    parent: str | None = None


class Tree:
    def __init__(self, nodes: list[Node], course: str = "") -> None:
        self.course = course
        self.nodes: dict[str, Node] = {}
        for node in nodes:
            if node.id in self.nodes:
                raise TreeError(f"节点 id 重复：{node.id}")
            self.nodes[node.id] = node
        self._validate()

    # ---- 构建 ----

    def _validate(self) -> None:
        for node in self.nodes.values():
            if node.parent is not None and node.parent not in self.nodes:
                raise TreeError(f"节点 {node.id} 的父节点 {node.parent} 不在树里")
        for node in self.nodes.values():
            seen = {node.id}
            current = node
            while current.parent is not None:
                if current.parent in seen:
                    raise TreeError(f"节点 {node.id} 的祖先链成环")
                seen.add(current.parent)
                current = self.nodes[current.parent]

    @classmethod
    def load(cls, path: str | Path) -> "Tree":
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise TreeError(f"找不到知识树文件：{path}") from None
        except json.JSONDecodeError as exc:
            raise TreeError(f"知识树不是合法 JSON：{path}（{exc}）") from None
        nodes = [
            Node(
                id=str(raw["id"]),
                title=str(raw["title"]),
                parent=str(raw["parent"]) if raw.get("parent") else None,
            )
            for raw in data.get("nodes", [])
        ]
        return cls(nodes, course=data.get("course", ""))

    # ---- 形态 ----

    def chapters(self) -> list[Node]:
        """「章」：没有父节点的节点。这棵树没有课程根，顶层就是章。"""
        return [n for n in self.nodes.values() if n.parent is None]

    def sections_of(self, chapter_id: str) -> list[Node]:
        """某章下面的「节」。"""
        return [n for n in self.nodes.values() if n.parent == chapter_id]

    # ---- 查询 ----

    def get(self, node_id: str) -> Node:
        try:
            return self.nodes[node_id]
        except KeyError:
            raise TreeError(f"树里没有节点 {node_id}") from None

    def ancestors(self, node_id: str) -> list[Node]:
        """从最顶层到自身（含两端）。"""
        chain = [self.get(node_id)]
        while chain[-1].parent is not None:
            chain.append(self.get(chain[-1].parent))
        return list(reversed(chain))

    def chapter_of(self, node_id: str) -> Node | None:
        """节点所属的章。章自己返回自己。"""
        chain = self.ancestors(node_id)
        return chain[0] if chain else None

    def path_of(self, node_id: str) -> str:
        """人看的路径：`函数与极限 / 无穷小的比较`。"""
        return " / ".join(node.title for node in self.ancestors(node_id))

    def prompt_lines(self, nodes: list[Node] | None = None) -> str:
        """喂给模型的一行一节点：`id | 标题 | 父节点`。"""
        picked = self.nodes.values() if nodes is None else nodes
        return "\n".join(f"{n.id} | {n.title} | {n.parent or '-'}" for n in picked)

    def to_dict(self) -> dict:
        return {
            "course": self.course,
            "nodes": [
                {"id": n.id, "title": n.title, "parent": n.parent}
                for n in self.nodes.values()
            ],
        }
