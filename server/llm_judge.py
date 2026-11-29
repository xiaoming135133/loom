"""用真实大模型实现 providers.RelationJudge。

分工（对应 docs/02 §2.3.1 的三步）：

    ① 候选生成 —— 沿用 engine 的三路召回（语义 / 字面 / 符号）
    ② 关系判定 —— 本模块，交给大模型
    ③ 阈值分流 —— 沿用 0.80 / 0.55 三档

**为什么强制打分**：让模型自己报一个 confidence，它几乎不会掉到阈值以下；
让它「如果有别的候选也列出来」，它只愿列明显更差的选项（实测 50 条里没有一条分差小于 0.15）。
只有逼它给**每一个**候选项打分、再由本模块自己算第一名与第二名的分差，才拿得到真实的犹豫信号。

**为什么不加依赖**：只用标准库 urllib，不引 requests / openai SDK（AGENTS 硬规则 4）。

**没密钥也能跑**：没配 `LLM_API_KEY`、或调用失败时，自动退回 `engine.judge_alignment()`。
离线规则是演示兜底，永远不会因为网络问题让网页打不开。
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

try:
    from .engine import RELATIONS, judge_alignment, suggest_candidates
except ImportError:  # 支持在 server/ 目录直接运行
    from engine import RELATIONS, judge_alignment, suggest_candidates


DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"

AUTO_THRESHOLD = 0.80
REVIEW_THRESHOLD = 0.55
# 首选与次选的分差小于它，就认为「拿不准」，交给未归类箱而不是硬猜。
CLOSE_MARGIN = 0.15

ENV_FILE = Path(__file__).resolve().parent / ".env"

SYSTEM_PROMPT = """你在帮学生把课堂内容挂到知识树上。这棵树有三层：课程 / 章 / 知识点。

判定口径（严格四选一，不要自创）：
- 挂载：内容就是某个已有知识点本身，同义表述也算；一道题、一个例子、一次课堂应用，都属于挂载。
- 扩展：内容是某个节点**更细的一层**——新的推论、特例、更细的条件，或者明确是一个新的子知识点。
- 新建：候选里没有任何节点能容纳它，需要新开一支。
- 待定：信息不足，或者作为人也判断不了。宁可给待定，不要硬凑。

特别注意：系统会在「扩展」时**新建一个子节点**，所以不要滥用——把一道题判成扩展，
树上就会多一个只用一次的节点。只有内容本身是一个新的概念时才用扩展。

打分要求（这一项最重要）：
- 给列出的**每一个**候选打一个 0 到 1 的分，表示「这条内容属于它的可能性」。
- 分数是相对的，不是各自独立评的：如果两个候选都说得通，它们的分就该接近；
  只有一个明显合适，才允许把其他的压到 0.3 以下。
- 你最终选哪个，就把它的 id 填进 target_id，并让它的分数最高。

只输出 JSON，不要任何解释文字。"""


class LLMError(RuntimeError):
    """调用失败：没配 key、网络、或接口返回了无法解析的东西。"""


def _load_env_file(path: Path = ENV_FILE) -> None:
    """读 server/.env，补进环境变量（已存在的优先）。

    和 .env.example 对应。不引 python-dotenv：就几行，没必要多一个依赖。
    """
    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _loads_lenient(text: str) -> dict[str, Any]:
    """模型偶尔会包一层 ```json，宽容地解析。"""
    text = (text or "").strip()
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return {}
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _clamp(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return min(1.0, max(0.0, number))


def _band(confidence: float) -> str:
    if confidence >= AUTO_THRESHOLD:
        return "auto"
    if confidence >= REVIEW_THRESHOLD:
        return "review"
    return "pending"


class LLMJudge:
    """RelationJudge 的真实实现：三路召回照旧，判定交给大模型。"""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 60.0,
        retries: int = 1,
        margin: float = CLOSE_MARGIN,
    ) -> None:
        _load_env_file()
        # 显式传空串表示「就是要关掉」，不能被 .env 里的值顶回来（测试用得上）
        self.api_key = (
            api_key if api_key is not None else os.getenv("LLM_API_KEY", "")
        ).strip()
        self.base_url = (base_url or os.getenv("LLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.model = (model or os.getenv("LLM_MODEL") or DEFAULT_MODEL).strip()
        self.timeout = timeout
        self.retries = retries
        self.margin = margin

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    # ---- RelationJudge 接口 ----

    def judge(self, content: dict[str, Any], nodes: list[dict[str, Any]]) -> dict[str, Any]:
        started = time.perf_counter()
        if not self.available:
            return self._fallback(content, nodes, "未配置 LLM_API_KEY，已退回离线规则")

        candidates = suggest_candidates(content, nodes)
        try:
            suggestion = self._ask(content, nodes, candidates)
        except LLMError as exc:
            return self._fallback(content, nodes, f"大模型调用失败（{exc}），已退回离线规则")

        suggestion["candidates"] = candidates
        suggestion["provider"] = "llm"
        suggestion["model"] = self.model
        suggestion["llmMs"] = int((time.perf_counter() - started) * 1000)
        return suggestion

    # ---- 内部 ----

    def _fallback(
        self, content: dict[str, Any], nodes: list[dict[str, Any]], note: str
    ) -> dict[str, Any]:
        result = judge_alignment(content, nodes)
        result["provider"] = "offline"
        result["fallbackReason"] = note
        return result

    def _course_id(self, nodes: list[dict[str, Any]]) -> str | None:
        for node in nodes:
            if node.get("node_type") == "course":
                return str(node["id"])
        return None

    def _ask(
        self,
        content: dict[str, Any],
        nodes: list[dict[str, Any]],
        candidates: list[dict[str, Any]],
    ) -> dict[str, Any]:
        listing = "\n".join(
            "{id} | {kind} | {title} | {path}".format(
                id=candidate["id"],
                kind=self._kind_of(nodes, candidate["id"]),
                title=candidate["title"],
                path=candidate.get("path", ""),
            )
            for candidate in candidates
        ) or "（没有任何候选：知识树还是空的）"

        user = (
            f"候选（id | 类型 | 标题 | 路径）：\n{listing}\n\n"
            f"新内容：\n{self._content_block(content)}\n\n"
            "输出：\n"
            '{"decision": "attach|extend|create|pending", "target_id": "候选 id 或空字符串", '
            '"scores": [{"id": "候选 id", "score": 0.0}], "reason": "一句话依据", "confidence": 0.0}'
        )
        raw = self._complete(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user},
            ]
        )
        return self._interpret(raw, content, nodes, candidates)

    @staticmethod
    def _kind_of(nodes: list[dict[str, Any]], node_id: str) -> str:
        for node in nodes:
            if str(node.get("id")) == str(node_id):
                return str(node.get("node_type") or "knowledge")
        return "knowledge"

    @staticmethod
    def _content_block(content: dict[str, Any]) -> str:
        labels = (
            ("title", "标题"),
            ("summary", "摘要"),
            ("recognized_text", "文字"),
            ("latex", "公式"),
        )
        lines = [f"{label}：{content.get(key) or '（空）'}" for key, label in labels]
        return "\n".join(lines)

    def _complete(self, messages: list[dict[str, Any]]) -> str:
        url = f"{self.base_url}/chat/completions"
        body = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "temperature": 0,
                "response_format": {"type": "json_object"},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        last_error = "原因未知"
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(url, data=body, method="POST", headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                try:
                    return payload["choices"][0]["message"]["content"]
                except (KeyError, IndexError, TypeError):
                    raise LLMError(f"接口返回里没有 choices/message：{str(payload)[:200]}") from None
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:200]
                if exc.code in (400, 401, 403, 404):
                    hint = "（密钥无效或没有该模型权限）" if exc.code in (401, 403) else ""
                    raise LLMError(f"接口返回 {exc.code}{hint}：{detail}") from None
                last_error = f"接口返回 {exc.code}：{detail}"
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = f"网络错误：{exc}"
            if attempt < self.retries:
                time.sleep(1.5 * (attempt + 1))
        raise LLMError(last_error)

    def _interpret(
        self,
        raw: str,
        content: dict[str, Any],
        nodes: list[dict[str, Any]],
        candidates: list[dict[str, Any]],
    ) -> dict[str, Any]:
        data = _loads_lenient(raw)
        valid_ids = {str(candidate["id"]) for candidate in candidates}
        scores = self._scores(data.get("scores"), valid_ids)

        decision = str(data.get("decision") or "").strip().lower()
        reason = str(data.get("reason") or "").strip()[:240]
        confidence_field = _clamp(data.get("confidence"), 0.0)
        target = str(data.get("target_id") or "").strip()

        course_id = self._course_id(nodes)

        if decision == "create" or not candidates:
            parent = course_id or (candidates[0]["id"] if candidates else None)
            confidence = confidence_field or 0.74
            return {
                "relation": "新建",
                "targetId": parent,
                "confidence": round(confidence, 3),
                "reason": reason or "候选里没有能容纳它的节点，建议新开一支。",
                "thresholdBand": _band(confidence),
            }

        if decision not in {"attach", "extend"} or target not in valid_ids:
            return {
                "relation": "待定",
                "targetId": None,
                "confidence": round(min(confidence_field or 0.4, 0.54), 3),
                "reason": reason or "模型没有给出可用的目标节点，按产品规则不猜。",
                "thresholdBand": "pending",
            }

        top = dict(scores).get(target)
        if top is None:
            top = confidence_field or 0.6
        runner = max(
            (score for node_id, score in scores.items() if node_id != target),
            default=0.0,
        )
        if top - runner < self.margin:
            runner_title = self._title_of(nodes, self._best_other(scores, target))
            title = self._title_of(nodes, target)
            return {
                "relation": "待定",
                "targetId": None,
                "confidence": round(min(top, 0.54), 3),
                "reason": (
                    f"「{title}」和「{runner_title}」的分数太接近（{top:.2f} vs {runner:.2f}），"
                    "分不清该挂哪个，先放未归类箱。"
                ),
                "thresholdBand": "pending",
            }

        relation = "挂载" if decision == "attach" else "扩展"
        return {
            "relation": relation,
            "targetId": target,
            "confidence": round(top, 3),
            "reason": reason or ("建议直接挂载" if relation == "挂载" else "建议作为子节点扩展"),
            "thresholdBand": _band(top),
        }

    @staticmethod
    def _scores(raw: Any, valid_ids: set[str]) -> dict[str, float]:
        if not isinstance(raw, list):
            return {}
        picked: dict[str, float] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            node_id = str(item.get("id") or "").strip()
            if node_id not in valid_ids:
                continue
            picked[node_id] = max(picked.get(node_id, 0.0), _clamp(item.get("score"), 0.0))
        return picked

    @staticmethod
    def _best_other(scores: dict[str, float], target: str) -> str:
        others = [(node_id, score) for node_id, score in scores.items() if node_id != target]
        return max(others, key=lambda item: item[1])[0] if others else ""

    @staticmethod
    def _title_of(nodes: list[dict[str, Any]], node_id: str) -> str:
        for node in nodes:
            if str(node.get("id")) == str(node_id):
                return str(node.get("title") or node_id)
        return node_id or "另一个候选"
