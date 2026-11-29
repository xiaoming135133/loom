"""两段式判定 + 多处挂载的回归测试。纯逻辑，不联外网也不需要密钥。

在 server/ 目录下：
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loom.classify import (  # noqa: E402
    MULTI_FLOOR,
    Classifier,
    decide_action,
    parse_stage,
)
from loom.tree import Node, Tree, TreeError  # noqa: E402


def make_tree() -> Tree:
    return Tree(
        [
            Node("ch1", "函数与极限", None),
            Node("ch1.1", "数列的极限", "ch1"),
            Node("ch1.2", "无穷小的比较", "ch1"),
        ],
        course="高数（上册）",
    )


def two_chapter_tree() -> Tree:
    return Tree(
        [
            Node("ch1", "函数与极限", None),
            Node("ch1.1", "数列的极限", "ch1"),
            Node("ch1.2", "无穷小的比较", "ch1"),
            Node("ch2", "导数与微分", None),
            Node("ch2.1", "导数的定义", "ch2"),
        ]
    )


class FakeClient:
    """假的 LLM：按顺序吐出预设回复。"""

    def __init__(self, replies: list[str]) -> None:
        self.replies = replies
        self.calls = 0

    def chat(self, system: str, user: str, json_mode: bool = True) -> str:
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        return reply

    def chat_messages(self, messages: list[dict], json_mode: bool = True) -> str:
        return self.chat("", "")


class TreeShapeTest(unittest.TestCase):
    def test_empty_tree_has_nothing(self):
        tree = Tree([], course="我的高数")
        self.assertEqual(tree.chapters(), [])
        self.assertEqual(tree.nodes, {})

    def test_top_level_is_chapter(self):
        tree = Tree([Node("a", "函数与极限"), Node("a1", "数列的极限", "a")])
        self.assertEqual([n.id for n in tree.chapters()], ["a"])
        self.assertEqual([n.id for n in tree.sections_of("a")], ["a1"])
        self.assertEqual(tree.chapter_of("a1").id, "a")

    def test_chapter_of_itself(self):
        tree = make_tree()
        self.assertEqual(tree.chapter_of("ch1").id, "ch1")
        self.assertEqual(tree.chapter_of("ch1.2").id, "ch1")

    def test_missing_parent_rejected(self):
        with self.assertRaises(TreeError):
            Tree([Node("a", "孤儿", "不存在")])

    def test_cycle_rejected(self):
        with self.assertRaises(TreeError):
            Tree([Node("a", "A", "b"), Node("b", "B", "a")])


class ParseStageTest(unittest.TestCase):
    def test_existing_keeps_sorted_scores(self):
        stage = parse_stage(
            '{"decision": "existing", "scores": [{"id": "ch1.2", "score": 0.93},'
            ' {"id": "ch1.1", "score": 0.2}], "reason": "等价无穷小"}',
            {"ch1.1", "ch1.2"},
            "section_title",
        )
        self.assertEqual(stage["decision"], "existing")
        self.assertEqual(stage["scores"][0], ("ch1.2", 0.93))
        self.assertEqual(stage["scores"][1], ("ch1.1", 0.2))
        self.assertAlmostEqual(stage["confidence"], 0.93)

    def test_existing_without_scores_degrades(self):
        stage = parse_stage('{"decision": "existing", "chapter_id": "ch1"}', {"ch1"}, "chapter_title")
        self.assertEqual(stage["decision"], "pending")

    def test_unknown_score_ids_filtered(self):
        stage = parse_stage(
            '{"decision": "existing", "scores": [{"id": "ch99", "score": 0.9},'
            ' {"id": "ch1", "score": 0.6}]}',
            {"ch1"},
            "chapter_title",
        )
        self.assertEqual(stage["scores"], [("ch1", 0.6)])

    def test_new_keeps_title(self):
        stage = parse_stage(
            '{"decision": "new", "chapter_title": "导数与微分", "confidence": 0.8,'
            ' "scores": [{"id": "ch1", "score": 0.4}]}',
            {"ch1"},
            "chapter_title",
        )
        self.assertEqual(stage["decision"], "new")
        self.assertEqual(stage["title"], "导数与微分")
        self.assertAlmostEqual(stage["confidence"], 0.8)

    def test_new_without_title_degrades(self):
        stage = parse_stage('{"decision": "new", "confidence": 0.9}', set(), "chapter_title")
        self.assertEqual(stage["decision"], "pending")

    def test_garbage_degrades(self):
        stage = parse_stage("我觉得应该放在第一章", {"ch1"}, "chapter_title")
        self.assertEqual(stage["decision"], "pending")

    def test_scores_clamped(self):
        stage = parse_stage(
            '{"decision": "existing", "scores": [{"id": "ch1", "score": 5}]}',
            {"ch1"},
            "chapter_title",
        )
        self.assertEqual(stage["confidence"], 1.0)


class ThresholdTest(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(decide_action("挂载", 0.80), "auto")
        self.assertEqual(decide_action("挂载", 0.79), "confirm")
        self.assertEqual(decide_action("挂载", 0.55), "confirm")
        self.assertEqual(decide_action("挂载", 0.54), "inbox")

    def test_pending_always_inbox(self):
        self.assertEqual(decide_action("待定", 0.99), "inbox")


class ClassifierTest(unittest.TestCase):
    def test_single_section(self):
        client = FakeClient(
            [
                '{"decision": "existing", "scores": [{"id": "ch1", "score": 0.92},'
                ' {"id": "ch2", "score": 0.2}], "reason": "极限题"}',
                '{"decision": "existing", "scores": [{"id": "ch1.2", "score": 0.88},'
                ' {"id": "ch1.1", "score": 0.2}], "reason": "等价无穷小"}',
            ]
        )
        result = Classifier(two_chapter_tree(), client=client).classify("求 lim sin3x/tan5x", "k1")

        self.assertEqual(result["relation"], "挂载")
        self.assertFalse(result["multi"])
        self.assertEqual(len(result["placements"]), 1)
        self.assertEqual(result["placements"][0]["section_id"], "ch1.2")
        self.assertEqual(result["action"], "auto")

    def test_two_sections_in_one_chapter_both_attached(self):
        client = FakeClient(
            [
                '{"decision": "existing", "scores": [{"id": "ch1", "score": 0.9}]}',
                '{"decision": "existing", "scores": [{"id": "ch1.2", "score": 0.85},'
                ' {"id": "ch1.1", "score": 0.70}]}',
            ]
        )
        result = Classifier(make_tree(), client=client).classify("两种方法都能做", "k2")

        self.assertEqual(result["relation"], "挂载")
        self.assertTrue(result["multi"])
        ids = [p["section_id"] for p in result["placements"]]
        self.assertEqual(ids, ["ch1.2", "ch1.1"])
        self.assertAlmostEqual(result["confidence"], 0.70)  # 取最低的那处

    def test_low_scores_not_attached(self):
        client = FakeClient(
            [
                '{"decision": "existing", "scores": [{"id": "ch1", "score": 0.9}]}',
                '{"decision": "existing", "scores": [{"id": "ch1.2", "score": 0.85},'
                ' {"id": "ch1.1", "score": 0.30}]}',
            ]
        )
        result = Classifier(make_tree(), client=client).classify("只有一个节合适", "k3")
        ids = [p["section_id"] for p in result["placements"]]
        self.assertEqual(ids, ["ch1.2"])

    def test_two_chapters_both_attached(self):
        client = FakeClient(
            [
                '{"decision": "existing", "scores": [{"id": "ch1", "score": 0.90},'
                ' {"id": "ch2", "score": 0.80}]}',
                '{"decision": "existing", "scores": [{"id": "ch1.2", "score": 0.88}]}',
                '{"decision": "existing", "scores": [{"id": "ch2.1", "score": 0.82}]}',
            ]
        )
        result = Classifier(two_chapter_tree(), client=client).classify("跨章的一道题", "k4")

        self.assertTrue(result["multi"])
        chapters = [p["chapter_id"] for p in result["placements"]]
        self.assertEqual(chapters, ["ch1", "ch2"])
        self.assertEqual(client.calls, 3)  # 1 次定章 + 每章各 1 次定节

    def test_third_chapter_ignored(self):
        tree = Tree(
            [
                Node("ch1", "甲", None),
                Node("ch1.1", "甲一", "ch1"),
                Node("ch2", "乙", None),
                Node("ch2.1", "乙一", "ch2"),
                Node("ch3", "丙", None),
                Node("ch3.1", "丙一", "ch3"),
            ]
        )
        client = FakeClient(
            [
                '{"decision": "existing", "scores": [{"id": "ch1", "score": 0.9},'
                ' {"id": "ch2", "score": 0.8}, {"id": "ch3", "score": 0.7}]}',
                '{"decision": "existing", "scores": [{"id": "ch1.1", "score": 0.9}]}',
                '{"decision": "existing", "scores": [{"id": "ch2.1", "score": 0.9}]}',
            ]
        )
        result = Classifier(tree, client=client).classify("三章都沾边", "k5")
        self.assertEqual(len(result["placements"]), 2)  # 最多挂 2 章
        self.assertEqual(client.calls, 3)

    def test_new_chapter(self):
        client = FakeClient(
            [
                '{"decision": "new", "chapter_title": "导数与微分", "confidence": 0.9,'
                ' "scores": [{"id": "ch1", "score": 0.2}]}',
                '{"decision": "new", "section_title": "导数的定义", "confidence": 0.85}',
            ]
        )
        result = Classifier(make_tree(), client=client).classify("用定义求 f'(1)", "k6")
        self.assertEqual(result["relation"], "新建")
        self.assertEqual(len(result["placements"]), 1)
        self.assertTrue(result["placements"][0]["is_new_chapter"])
        self.assertEqual(result["placements"][0]["chapter_title"], "导数与微分")

    def test_empty_tree_grows_everything(self):
        client = FakeClient(
            [
                '{"decision": "new", "chapter_title": "函数与极限", "confidence": 0.88}',
                '{"decision": "new", "section_title": "数列的极限", "confidence": 0.86}',
            ]
        )
        result = Classifier(Tree([], course="我的高数"), client=client).classify("求 lim n²/n²", "k7")
        self.assertEqual(result["relation"], "新建")
        self.assertEqual(result["action"], "auto")

    def test_model_says_pending(self):
        client = FakeClient(['{"decision": "pending", "reason": "信息不足"}'])
        result = Classifier(make_tree(), client=client).classify("课件里一个关于 e 的不等式", "k8")
        self.assertEqual(result["relation"], "待定")
        self.assertEqual(result["placements"], [])
        self.assertEqual(result["action"], "inbox")
        self.assertEqual(client.calls, 1)

    def test_all_scores_below_floor(self):
        client = FakeClient(
            ['{"decision": "existing", "scores": [{"id": "ch1", "score": 0.4}], "reason": "都不太像"}']
        )
        result = Classifier(make_tree(), client=client).classify("说不清的东西", "k9")
        self.assertEqual(result["relation"], "待定")
        self.assertEqual(client.calls, 1)
        self.assertLess(0.4, MULTI_FLOOR)

    def test_empty_content_rejected(self):
        with self.assertRaises(ValueError):
            Classifier(make_tree(), client=FakeClient(["{}"])).classify("   ")


if __name__ == "__main__":
    unittest.main()
