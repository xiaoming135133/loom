"""LLMJudge 的回归测试：只测映射与兜底，不发真实请求。

用 unittest 写的（不依赖 pytest），但 pytest 也能收集——两条命令都能跑：

    python server/tests/test_llm_judge.py
    python -m pytest -c server/pytest.ini
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import server.llm_judge as llm_judge  # noqa: E402
from server.llm_judge import LLMJudge  # noqa: E402


NODES = [
    {"id": "course-1", "parent_id": None, "title": "高等数学", "summary": "", "content": "",
     "latex": "", "node_type": "course"},
    {"id": "ch-1", "parent_id": "course-1", "title": "函数与极限", "summary": "", "content": "",
     "latex": "", "node_type": "chapter"},
    {"id": "k-1", "parent_id": "ch-1", "title": "无穷小的比较", "summary": "", "content": "",
     "latex": "", "node_type": "knowledge"},
    {"id": "k-2", "parent_id": "ch-1", "title": "洛必达法则", "summary": "", "content": "",
     "latex": "", "node_type": "knowledge"},
]

CANDIDATES = [
    {"id": "k-1", "title": "无穷小的比较", "summary": "", "path": "高等数学 / 函数与极限 / 无穷小的比较",
     "score": 0.80, "routes": {}, "routeRanks": {}, "reasons": []},
    {"id": "k-2", "title": "洛必达法则", "summary": "", "path": "高等数学 / 函数与极限 / 洛必达法则",
     "score": 0.42, "routes": {}, "routeRanks": {}, "reasons": []},
]

CONTENT = {"title": "", "summary": "", "recognized_text": "求 lim(x→0) sin3x/tan5x", "latex": ""}


def reply(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


class FakeJudge(LLMJudge):
    """把网络调用换成预设回复。"""

    def __init__(self, payload: dict | str, **kwargs) -> None:
        super().__init__(api_key=kwargs.pop("api_key", "sk-test"), model="fake-model", **kwargs)
        self.payload = payload

    def _complete(self, messages):  # noqa: ANN001
        if isinstance(self.payload, str):
            return self.payload
        return reply(self.payload)


class MappingTest(unittest.TestCase):
    def setUp(self):
        self._original = llm_judge.suggest_candidates
        llm_judge.suggest_candidates = lambda content, nodes: list(CANDIDATES)

    def tearDown(self):
        llm_judge.suggest_candidates = self._original

    def test_attach_with_clear_margin(self):
        judge = FakeJudge({
            "decision": "attach", "target_id": "k-1",
            "scores": [{"id": "k-1", "score": 0.90}, {"id": "k-2", "score": 0.20}],
            "reason": "就是等价无穷小", "confidence": 0.9,
        })
        result = judge.judge(CONTENT, NODES)
        self.assertEqual(result["relation"], "挂载")
        self.assertEqual(result["targetId"], "k-1")
        self.assertEqual(result["thresholdBand"], "auto")
        self.assertEqual(result["provider"], "llm")
        self.assertAlmostEqual(result["confidence"], 0.90, places=3)

    def test_extend(self):
        judge = FakeJudge({
            "decision": "extend", "target_id": "k-1",
            "scores": [{"id": "k-1", "score": 0.88}, {"id": "k-2", "score": 0.30}],
            "reason": "更细的一层", "confidence": 0.88,
        })
        result = judge.judge(CONTENT, NODES)
        self.assertEqual(result["relation"], "扩展")
        self.assertEqual(result["targetId"], "k-1")

    def test_close_scores_become_pending(self):
        judge = FakeJudge({
            "decision": "attach", "target_id": "k-1",
            "scores": [{"id": "k-1", "score": 0.82}, {"id": "k-2", "score": 0.75}],
            "reason": "两种都能做", "confidence": 0.82,
        })
        result = judge.judge(CONTENT, NODES)
        self.assertEqual(result["relation"], "待定")
        self.assertIsNone(result["targetId"])
        self.assertEqual(result["thresholdBand"], "pending")
        self.assertIn("太接近", result["reason"])

    def test_create_attaches_under_course(self):
        judge = FakeJudge({
            "decision": "create", "target_id": "",
            "scores": [], "reason": "树里没有", "confidence": 0.80,
        })
        result = judge.judge(CONTENT, NODES)
        self.assertEqual(result["relation"], "新建")
        self.assertEqual(result["targetId"], "course-1")

    def test_unknown_target_degrades_to_pending(self):
        judge = FakeJudge({
            "decision": "attach", "target_id": "k-999",
            "scores": [{"id": "k-1", "score": 0.9}], "reason": "瞎指", "confidence": 0.9,
        })
        result = judge.judge(CONTENT, NODES)
        self.assertEqual(result["relation"], "待定")
        self.assertIsNone(result["targetId"])

    def test_missing_scores_uses_confidence(self):
        judge = FakeJudge({
            "decision": "attach", "target_id": "k-1",
            "scores": [], "reason": "没给分", "confidence": 0.61,
        })
        result = judge.judge(CONTENT, NODES)
        self.assertEqual(result["relation"], "挂载")
        self.assertEqual(result["thresholdBand"], "review")

    def test_empty_candidate_list_forces_create(self):
        llm_judge.suggest_candidates = lambda content, nodes: []
        judge = FakeJudge({"decision": "pending", "reason": "", "confidence": 0.7})
        result = judge.judge(CONTENT, NODES)
        self.assertEqual(result["relation"], "新建")
        self.assertEqual(result["targetId"], "course-1")


class FallbackTest(unittest.TestCase):
    def test_without_key_uses_offline(self):
        judge = LLMJudge(api_key="", model="fake-model")
        self.assertFalse(judge.available)
        result = judge.judge(CONTENT, NODES)
        self.assertEqual(result["provider"], "offline")
        self.assertIn(result["relation"], {"挂载", "扩展", "新建", "待定"})
        self.assertIn("LLM_API_KEY", result["fallbackReason"])

    def test_network_error_uses_offline(self):
        class Broken(LLMJudge):
            def _complete(self, messages):  # noqa: ANN001
                raise llm_judge.LLMError("连不上")

        judge = Broken(api_key="sk-test", model="fake-model")
        result = judge.judge(CONTENT, NODES)
        self.assertEqual(result["provider"], "offline")
        self.assertIn("连不上", result["fallbackReason"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
