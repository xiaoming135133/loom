"""业务层测试：改名、改挂、删除、未归类箱确认、修订记录。

不联外网：分类器用假的 LLM 客户端。
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import shutil
import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loom.service import LoomService, ServiceError  # noqa: E402
from loom.store import Repo  # noqa: E402

# 系统临时目录和仓库根 tmp/ 在某些沙箱里都不让写，用 server/var/（已被 gitignore）
TEST_ROOT = Path(__file__).resolve().parent.parent / "var" / "tests"


class FakeClient:
    def __init__(self, replies: list[str]) -> None:
        self.replies = replies
        self.calls = 0

    def chat(self, system: str, user: str, json_mode: bool = True) -> str:
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        return reply

    def chat_messages(self, messages: list[dict], json_mode: bool = True) -> str:
        return self.chat("", "")


NEW_EVERYTHING = [
    '{"decision": "new", "chapter_title": "函数与极限", "confidence": 0.9}',
    '{"decision": "new", "section_title": "数列的极限", "confidence": 0.9}',
]


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.dir = TEST_ROOT / f"svc-{uuid.uuid4().hex[:8]}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.repo = Repo(self.dir / "repo.json")
        self.service = LoomService(self.repo, self.dir / "uploads", client=FakeClient(list(NEW_EVERYTHING)))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _seed(self) -> tuple[str, str]:
        """先塞一条内容，让树长出章和节。"""
        out = self.service.add_content(text="求 lim(n→∞) (1+1/n)^n")
        chapter = out["created"][0]["id"]
        section = out["created"][1]["id"]
        return out["item"]["id"], section

    # ---- 读 ----

    def test_empty_tree_view(self):
        view = self.service.tree_view()
        self.assertEqual(view["counts"], {"items": 0, "links": 0, "inbox": 0, "chapters": 0, "sections": 0})
        self.assertEqual(view["chapters"], [])

    def test_add_content_grows_tree(self):
        out = self.service.add_content(text="求 lim(n→∞) (1+1/n)^n")
        self.assertEqual(len(out["created"]), 2)  # 一章一节
        self.assertEqual(len(out["item"]["links"]), 1)
        view = self.service.tree_view()
        self.assertEqual(view["counts"]["items"], 1)
        self.assertEqual(view["counts"]["links"], 1)
        self.assertEqual(view["chapters"][0]["sections"][0]["items"][0]["id"], out["item"]["id"])

    def test_empty_request_rejected(self):
        with self.assertRaises(ServiceError) as ctx:
            self.service.add_content(text="   ")
        self.assertEqual(ctx.exception.code, "empty_request")

    # ---- 改挂 ----

    def test_relink_moves_item_and_records_revision(self):
        item_id, section = self._seed()
        chapter = self.repo.data["nodes"][0]["id"]
        other = self.repo.add_node("两个重要极限", chapter)

        moved = self.service.relink_item(item_id, [other])
        self.assertEqual(moved["links"][0]["section_id"], other)

        revisions = self.service.revisions(item_id)
        self.assertEqual(len(revisions), 1)
        self.assertEqual(revisions[0]["kind"], "item_relink")
        self.assertEqual(revisions[0]["suggested"]["links"][0]["section_id"], section)
        self.assertEqual(revisions[0]["chosen"]["links"][0]["section_id"], other)

    def test_relink_to_chapter_rejected(self):
        item_id, _ = self._seed()
        chapter = self.repo.data["nodes"][0]["id"]
        with self.assertRaises(ServiceError) as ctx:
            self.service.relink_item(item_id, [chapter])
        self.assertEqual(ctx.exception.code, "not_a_section")

    def test_relink_unknown_section(self):
        item_id, _ = self._seed()
        with self.assertRaises(ServiceError) as ctx:
            self.service.relink_item(item_id, ["nope"])
        self.assertEqual(ctx.exception.code, "unknown_section")

    def test_relink_can_attach_to_two(self):
        item_id, section = self._seed()
        chapter = self.repo.data["nodes"][0]["id"]
        other = self.repo.add_node("两个重要极限", chapter)
        moved = self.service.relink_item(item_id, [section, other])
        self.assertEqual(len(moved["links"]), 2)

    # ---- 节点 ----

    def test_rename_node(self):
        self._seed()
        chapter = self.repo.data["nodes"][0]["id"]
        out = self.service.rename_node(chapter, "极限")
        self.assertEqual(out["title"], "极限")
        self.assertEqual(out["previous"], "函数与极限")
        self.assertEqual(self.service.revisions()[0]["kind"], "node_rename")

    def test_rename_rejects_empty(self):
        self._seed()
        chapter = self.repo.data["nodes"][0]["id"]
        with self.assertRaises(ServiceError) as ctx:
            self.service.rename_node(chapter, "  ")
        self.assertEqual(ctx.exception.code, "empty_title")

    def test_delete_node_with_content_refused(self):
        self._seed()
        chapter = self.repo.data["nodes"][0]["id"]
        with self.assertRaises(ServiceError) as ctx:
            self.service.delete_node(chapter)
        self.assertEqual(ctx.exception.code, "node_not_empty")

    def test_delete_empty_node(self):
        self._seed()
        chapter = self.repo.data["nodes"][0]["id"]
        empty = self.repo.add_node("空节", chapter)
        out = self.service.delete_node(empty)
        self.assertEqual(out["deleted"], [empty])

    def test_delete_leaf_after_removing_item(self):
        item_id, section = self._seed()
        self.service.delete_item(item_id)
        out = self.service.delete_node(section)
        self.assertEqual(out["deleted"], [section])

    # ---- 删除 ----

    def test_delete_item(self):
        item_id, _ = self._seed()
        self.service.delete_item(item_id)
        self.assertEqual(self.service.tree_view()["counts"]["items"], 0)
        self.assertEqual(self.service.revisions(item_id)[0]["kind"], "item_delete")

    def test_delete_missing_item(self):
        with self.assertRaises(ServiceError) as ctx:
            self.service.delete_item("nope")
        self.assertEqual(ctx.exception.status, 404)

    # ---- 未归类箱 ----

    def test_confirm_inbox_moves_to_items(self):
        _item_id, section = self._seed()
        self.repo.data["inbox"].append(
            {
                "id": "it9001",
                "content": "看不清的一段",
                "latex": "",
                "image": "",
                "relation": "待定",
                "links": [],
                "confidence": 0.0,
                "action": "inbox",
                "reason": "",
                "proposal": {},
                "created_at": "",
            }
        )
        self.repo.save()

        out = self.service.confirm_inbox("it9001", [section])
        self.assertEqual(out["action"], "auto")
        view = self.service.tree_view()
        self.assertEqual(view["counts"]["inbox"], 0)
        self.assertEqual(view["counts"]["items"], 2)
        self.assertEqual(self.service.revisions("it9001")[0]["kind"], "inbox_confirm")

    def test_confirm_inbox_on_filed_item_refused(self):
        item_id, section = self._seed()
        with self.assertRaises(ServiceError) as ctx:
            self.service.confirm_inbox(item_id, [section])
        self.assertEqual(ctx.exception.code, "not_in_inbox")

    # ---- 重置 ----

    def test_reset(self):
        self._seed()
        view = self.service.reset()
        self.assertEqual(view["counts"]["items"], 0)
        self.assertEqual(view["chapters"], [])


if __name__ == "__main__":
    unittest.main()
