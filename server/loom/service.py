"""业务层：所有读写仓库的逻辑都在这儿，跟 HTTP 无关。

这样做的目的有两个：
  1. 能脱离网络单测（改名、改挂、删、修订记录都能直接测）；
  2. 以后换成 FastAPI，只需要换个壳，这里一行不用动。

错误统一抛 ServiceError，由外壳翻译成 HTTP 状态码 + {ok:false, error:{...}}。
"""

from __future__ import annotations

import secrets
import time
from pathlib import Path

from .classify import Classifier
from .llm import LLMClient
from .store import Repo
from .tree import TreeError
from .vision import describe


class ServiceError(Exception):
    """业务错误。code 给前端判分支，message 给人看。"""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class LoomService:
    def __init__(self, repo: Repo, uploads: Path, client: LLMClient | None = None) -> None:
        self.repo = repo
        self.uploads = Path(uploads)
        self.client = client or LLMClient()

    # ---- 读 ----

    def tree_view(self) -> dict:
        """整棵树 + 每个节下的内容 + 未归类箱。前端主视图就吃这一个接口。"""
        tree = self.repo.tree()
        groups: dict[str, list[dict]] = {}
        for item in self.repo.data["items"]:
            for link in item.get("links", []):
                groups.setdefault(link["section_id"], []).append(item)

        chapters = []
        section_total = 0
        for chapter in tree.chapters():
            sections = []
            for section in tree.sections_of(chapter.id):
                section_total += 1
                sections.append(
                    {
                        "id": section.id,
                        "title": section.title,
                        "items": [self.item_view(item) for item in groups.get(section.id, [])],
                    }
                )
            chapters.append({"id": chapter.id, "title": chapter.title, "sections": sections})

        return {
            "course": tree.course,
            "counts": {
                "items": len(self.repo.data["items"]),
                "links": sum(len(i.get("links", [])) for i in self.repo.data["items"]),
                "inbox": len(self.repo.data["inbox"]),
                "chapters": len(tree.chapters()),
                "sections": section_total,
            },
            "chapters": chapters,
            "inbox": [self.item_view(item) for item in self.repo.data["inbox"]],
        }

    def item_view(self, item: dict) -> dict:
        image = item.get("image") or ""
        return {
            "id": item["id"],
            "content": item.get("content", ""),
            "latex": item.get("latex", ""),
            "image": f"/uploads/{image}" if image else "",
            "relation": item.get("relation", ""),
            "confidence": item.get("confidence", 0),
            "action": item.get("action", ""),
            "reason": item.get("reason", ""),
            "links": item.get("links", []),
            "created_at": item.get("created_at", ""),
        }

    def find_item(self, item_id: str) -> tuple[dict, str]:
        for bucket in ("items", "inbox"):
            for item in self.repo.data[bucket]:
                if item["id"] == item_id:
                    return item, bucket
        raise ServiceError("not_found", f"没有这条内容：{item_id}", 404)

    def revisions(self, item_id: str = "") -> list[dict]:
        records = self.repo.data.get("revisions", [])
        if item_id:
            records = [r for r in records if r.get("target_id") == item_id]
        return records

    # ---- 写：内容 ----

    def add_content(
        self,
        *,
        text: str = "",
        image_bytes: bytes = b"",
        filename: str = "photo.png",
        time_to_decide_ms: int | None = None,
    ) -> dict:
        text = (text or "").strip()
        latex = ""
        if text:
            content, source = text, "text"
        elif image_bytes:
            described = describe(self.client, image_bytes, filename)
            content, latex = described["content"], described["latex"]
            source = "image"
            if not content or content.startswith("看不清"):
                raise ServiceError(
                    "unreadable_image",
                    "这张图看不清，识别不出内容。换一张，或者在 text 里写一句这页讲什么。",
                    422,
                )
        else:
            raise ServiceError("empty_request", "既没有图片也没有文字，没什么可归的")

        saved = ""
        if image_bytes:
            self.uploads.mkdir(parents=True, exist_ok=True)
            suffix = Path(filename).suffix.lower() or ".png"
            saved = f"{int(time.time())}-{secrets.token_hex(4)}{suffix}"
            (self.uploads / saved).write_bytes(image_bytes)

        tree = self.repo.tree()
        result = Classifier(tree, client=self.client).classify(content)

        links: list[dict] = []
        created: list[dict] = []
        if result["action"] != "inbox":
            for placement in result["placements"]:
                chapter_id = placement["chapter_id"] or ""
                if placement["is_new_chapter"]:
                    chapter_id = self.repo.add_node(placement["chapter_title"], None)
                    created.append({"kind": "chapter", "id": chapter_id, "title": placement["chapter_title"]})
                section_id = placement["section_id"] or ""
                if placement["is_new_section"]:
                    section_id = self.repo.add_node(placement["section_title"], chapter_id)
                    created.append({"kind": "section", "id": section_id, "title": placement["section_title"]})
                links.append(
                    {
                        "chapter_id": chapter_id,
                        "chapter_title": placement["chapter_title"],
                        "section_id": section_id,
                        "section_title": placement["section_title"],
                    }
                )

        entry = self.repo.add(
            content=content,
            relation=result["relation"],
            confidence=result["confidence"],
            action=result["action"],
            reason=result["reason"],
            links=links,
            image=saved,
            latex=latex,
            proposal={} if links else {"chapter": "", "section": ""},
        )
        return {
            "source": source,
            "item": self.item_view(entry),
            "created": created,
            "classification": {
                "relation": result["relation"],
                "confidence": result["confidence"],
                "action": result["action"],
                "reason": result["reason"],
                "multi": result["multi"],
            },
            "tree": self.tree_view(),
        }

    def relink_item(
        self, item_id: str, section_ids: list[str], time_to_decide_ms: int | None = None
    ) -> dict:
        """改挂：把一条内容重新挂到指定的节上。这是「修正即反馈」的入口。"""
        item, _bucket = self.find_item(item_id)
        tree = self.repo.tree()

        links: list[dict] = []
        for section_id in section_ids:
            section = tree.nodes.get(section_id)
            if section is None:
                raise ServiceError("unknown_section", f"没有这个节：{section_id}", 422)
            chapter = tree.chapter_of(section_id)
            if chapter is None or chapter.id == section_id:
                raise ServiceError("not_a_section", f"{section_id} 是章，不是节", 422)
            links.append(
                {
                    "chapter_id": chapter.id,
                    "chapter_title": chapter.title,
                    "section_id": section.id,
                    "section_title": section.title,
                }
            )

        suggested = {
            "relation": item.get("relation", ""),
            "confidence": item.get("confidence", 0),
            "links": item.get("links", []),
        }
        item["links"] = links
        item["action"] = "auto"  # 人工确认过的，不再标黄
        self.repo.save()
        self._record("item_relink", item_id, suggested, {"links": links}, time_to_decide_ms)
        return self.item_view(item)

    def delete_item(self, item_id: str) -> dict:
        item, bucket = self.find_item(item_id)
        self.repo.data[bucket] = [x for x in self.repo.data[bucket] if x["id"] != item_id]
        self.repo.save()
        self._record(
            "item_delete",
            item_id,
            {"links": item.get("links", [])},
            {"links": []},
            None,
        )
        return {"deleted": item_id}

    # ---- 写：节点 ----

    def rename_node(self, node_id: str, title: str) -> dict:
        title = (title or "").strip()
        if not title:
            raise ServiceError("empty_title", "标题不能为空")
        if len(title) > 40:
            raise ServiceError("title_too_long", "标题最多 40 个字")
        node = self._node(node_id)
        old = node["title"]
        node["title"] = title
        self.repo.save()
        self._record("node_rename", node_id, {"title": old}, {"title": title}, None)
        return {"id": node_id, "title": title, "previous": old}

    def delete_node(self, node_id: str) -> dict:
        tree = self.repo.tree()
        if node_id not in tree.nodes:
            raise ServiceError("not_found", f"没有这个节点：{node_id}", 404)
        descendants = {node_id}
        changed = True
        while changed:
            changed = False
            for node in tree.nodes.values():
                if node.parent in descendants and node.id not in descendants:
                    descendants.add(node.id)
                    changed = True
        used = {
            link["section_id"]
            for item in self.repo.data["items"]
            for link in item.get("links", [])
        }
        if used & descendants:
            raise ServiceError("node_not_empty", "这个节点下面还有内容，先把内容移走或删掉", 409)
        self.repo.data["nodes"] = [n for n in self.repo.data["nodes"] if n["id"] not in descendants]
        self.repo.save()
        self._record("node_delete", node_id, {"title": tree.nodes[node_id].title}, {}, None)
        return {"deleted": sorted(descendants)}

    # ---- 未归类箱 ----

    def confirm_inbox(self, item_id: str, section_ids: list[str]) -> dict:
        """把箱子里的一条挂到指定节，挂完就不再是「待定」。"""
        item, bucket = self.find_item(item_id)
        if bucket != "inbox":
            raise ServiceError("not_in_inbox", "这条已经归好了，不用再确认", 409)
        tree = self.repo.tree()
        links = []
        for section_id in section_ids:
            section = tree.nodes.get(section_id)
            chapter = tree.chapter_of(section_id) if section else None
            if section is None or chapter is None or chapter.id == section_id:
                raise ServiceError("unknown_section", f"没有这个节：{section_id}", 422)
            links.append(
                {
                    "chapter_id": chapter.id,
                    "chapter_title": chapter.title,
                    "section_id": section.id,
                    "section_title": section.title,
                }
            )
        item["links"] = links
        item["relation"] = "挂载"
        item["action"] = "auto"
        self.repo.data["inbox"] = [x for x in self.repo.data["inbox"] if x["id"] != item_id]
        self.repo.data["items"].append(item)
        self.repo.save()
        self._record("inbox_confirm", item_id, {"links": []}, {"links": links}, None)
        return self.item_view(item)

    # ---- 演示 ----

    def reset(self) -> dict:
        self.repo.data = {
            "course": self.repo.data.get("course", "我的高数"),
            "node_seq": 0,
            "item_seq": 0,
            "revision_seq": 0,
            "nodes": [],
            "items": [],
            "inbox": [],
            "revisions": [],
        }
        self.repo.save()
        return self.tree_view()

    # ---- 内部 ----

    def _node(self, node_id: str) -> dict:
        for node in self.repo.data["nodes"]:
            if node["id"] == node_id:
                return node
        raise ServiceError("not_found", f"没有这个节点：{node_id}", 404)

    def _record(
        self,
        kind: str,
        target_id: str,
        suggested: dict,
        chosen: dict,
        time_to_decide_ms: int | None,
    ) -> None:
        """一条修订：系统原来的建议、用户最终的选择。§2.3.4 的落点。"""
        revisions = self.repo.data.setdefault("revisions", [])
        seq = self.repo.data.get("revision_seq", 0) + 1
        self.repo.data["revision_seq"] = seq
        revisions.append(
            {
                "id": f"rv{seq:04d}",
                "kind": kind,
                "target_id": target_id,
                "suggested": suggested,
                "chosen": chosen,
                "time_to_decide_ms": time_to_decide_ms,
                "created_at": _now(),
            }
        )
        self.repo.save()
