"""两段式判定：先选章，再选节。一条内容可以同时挂到多个节。

为什么不一次判完：把整棵树塞进一个提示词，节点一多就既慢又不准。分两段后，
第一段只看十几个章，第二段只看某一章下面的十几个节，提示词永远很短。

树是长出来的：仓库一开始是空的，只有内容被接受时才会新增节点（§1.5 创新点一）。

**多挂载（一处内容挂到多个知识点）**：一道题同时用得上洛必达和等价无穷小，
这不是「判不准」，而是它本来就属于两处。硬拍一个反而是错的。
数据模型里的「边」本来就是多对多：一条素材到多个节点，就是多条边——单一父节点才是把它塞回树。
所以分数同时高过 MULTI_FLOOR 的候选，全都挂上。

剩下的「真不知道」才进未归类箱：模型自己说 pending，或者所有候选分数都低过线。

四种关系（保持 docs/02 §2.3.1 的说法）：
  落到已有的节       → 挂载
  在已有章下新开一节 → 扩展
  新开一章           → 新建
  都不够格 / 模型说不知道 → 待定（不进树）

打分是逼出来的，不是问出来的：让模型「如果有别的候选也列出来」时，它只愿列明显更差的选项，
「待定」会直接归零。改成给每一个候选打分，用它自己的分数分布判断才算数。
"""

from __future__ import annotations

from .jsonx import loads_lenient
from .llm import LLMClient
from .tree import Node, Tree

RELATIONS = ("挂载", "扩展", "新建", "待定")
AUTO_THRESHOLD = 0.80
CONFIRM_THRESHOLD = 0.55

# 分数到这条线以上，就算「也说得通」，一起挂上；低于它就不挂。
MULTI_FLOOR = 0.55
# 最多挂几章、每章最多挂几节——控住调用次数和噪音。
MAX_CHAPTERS = 2
MAX_SECTIONS = 2

STAGE1_SYSTEM = """你在帮学生把课堂内容整理成一棵「章 → 节」的知识树。
这棵树是从内容里长出来的，所以在还没有任何章节时，你需要判断该新开哪一章。

规则：
- 优先归到已有的章。只是措辞不同、角度不同，不算新章。
- 只有现有章节确实装不下，才新开一章。
- 章名不超过 10 个字，不要带「第X章」这种编号。
- 判断不了就给 pending，不要硬凑。

打分要求（这一项最重要）：
- 给列出的**每一个**章打一个 0 到 1 的分，表示「这条内容属于它的可能性」。
- 分数是**相对**的：如果有两个章都说得通（比如一道题既考极限又考导数），
  它们的分就该都高，不要为了显得确定而把其中一个压下去。
- 只有一个明显合适，才允许把其他章压到 0.3 以下。

只输出 JSON，不要解释。"""

STAGE2_SYSTEM = """你在帮学生把一条内容归到某一章下的具体「节」。

规则：
- 优先归到已有的节。同义表述、同一知识点的不同讲法，都算同一节。
- 只有这一章里确实没有对应的节，才新开一节。
- 节名不超过 12 个字，不要带「1.1」这种编号。
- 判断不了就给 pending。

打分要求（这一项最重要）：
- 给列出的**每一个**节打一个 0 到 1 的分，表示「这条内容属于它的可能性」。
- 分数是**相对**的：一道题如果同时用得上这一章里的两个知识点，
  这两个节的分就该都高，因为系统会把它们都挂上。
- 都不合适才新开一节。

只输出 JSON，不要解释。"""


def build_stage1_prompt(tree: Tree, content: str) -> str:
    chapters = tree.chapters()
    listing = "\n".join(f"{n.id} | {n.title}" for n in chapters) or "（还没有任何章节）"
    return (
        f"已有章节（id | 标题）：\n{listing}\n\n"
        f"新内容：\n{content.strip()}\n\n"
        "这条内容属于哪些已有章节，还是需要新开一章？\n"
        '输出：{"decision": "existing|new|pending", '
        '"scores": [{"id": "章节 id", "score": 0.0}], '
        '"chapter_title": "新建时的章名或空", '
        '"reason": "一句话依据", "confidence": 0.0}\n'
        "（confidence 只在 decision 为 new 时有用，表示「确实需要新开」的把握）"
    )


def build_stage2_prompt(chapter_title: str, sections: list[Node], content: str) -> str:
    listing = "\n".join(f"{n.id} | {n.title}" for n in sections) or "（还没有任何节）"
    return (
        f"所在的章：{chapter_title}\n\n"
        f"这一章已有的节（id | 标题）：\n{listing}\n\n"
        f"新内容：\n{content.strip()}\n\n"
        "它属于这一章里的哪些节，还是需要新开一节？\n"
        '输出：{"decision": "existing|new|pending", '
        '"scores": [{"id": "节 id", "score": 0.0}], '
        '"section_title": "新建时的节名或空", '
        '"reason": "一句话依据", "confidence": 0.0}'
    )


def _parse_scores(raw: object, valid_ids: set[str]) -> list[tuple[str, float]]:
    """把打分整理成 [(id, 分)]，按分降序，只留树里真实存在的。"""
    if not isinstance(raw, list):
        return []
    picked: dict[str, float] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        node_id = str(item.get("id") or "").strip()
        if node_id not in valid_ids:
            continue
        try:
            score = float(item.get("score"))
        except (TypeError, ValueError):
            continue
        picked[node_id] = max(picked.get(node_id, 0.0), min(1.0, max(0.0, score)))
    return sorted(picked.items(), key=lambda kv: -kv[1])


def _blank(reason: str) -> dict:
    return {"decision": "pending", "title": "", "reason": reason, "confidence": 0.0, "scores": []}


def parse_stage(raw: str, valid_ids: set[str], title_field: str) -> dict:
    """把一段模型输出变成判断。分数决定一切；不合规就降级为 pending。"""
    data = loads_lenient(raw)
    decision = str(data.get("decision") or "").strip().lower()
    reason = str(data.get("reason") or "").strip()[:200]

    if decision not in ("existing", "new", "pending"):
        return _blank(reason or "模型没给出可识别的判断")

    try:
        confidence = float(data.get("confidence"))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = min(1.0, max(0.0, confidence))

    scores = _parse_scores(data.get("scores"), valid_ids)
    title = str(data.get(title_field) or "").strip()[:40]

    if decision == "pending":
        return _blank(reason or "模型判不了")
    if decision == "existing":
        if not scores:
            return _blank(reason or "说要归到已有节点，却没给任何分")
        return {
            "decision": "existing",
            "title": "",
            "reason": reason,
            "confidence": scores[0][1],
            "scores": scores,
        }
    if not title:
        return _blank(reason or "说要新建却没给标题")
    return {
        "decision": "new",
        "title": title,
        "reason": reason,
        "confidence": confidence,
        "scores": scores,
    }


def decide_action(relation: str, confidence: float) -> str:
    """置信度分流。待定不进任何分支——它就是「不执行」。"""
    if relation == "待定":
        return "inbox"
    if confidence >= AUTO_THRESHOLD:
        return "auto"
    if confidence >= CONFIRM_THRESHOLD:
        return "confirm"
    return "inbox"


class Classifier:
    """两段式：先定章，再定节；够格的候选全都挂上。树可以为空——那就现长。"""

    def __init__(self, tree: Tree, client: LLMClient | None = None) -> None:
        self.tree = tree
        self.client = client or LLMClient()

    def classify(self, content: str, content_id: str = "") -> dict:
        content = (content or "").strip()
        if not content:
            raise ValueError("内容为空，没什么可归的")

        chapters = self.tree.chapters()
        stage1 = parse_stage(
            self.client.chat(STAGE1_SYSTEM, build_stage1_prompt(self.tree, content)),
            {node.id for node in chapters},
            "chapter_title",
        )
        if stage1["decision"] == "pending":
            return self._pending(content_id, content, stage1["reason"])

        placements: list[dict] = []

        if stage1["decision"] == "new":
            placement = self._grow_new_chapter(content, stage1)
            if placement is None:
                return self._pending(content_id, content, stage1["reason"])
            placements.append(placement)
        else:
            wanted = [(node_id, score) for node_id, score in stage1["scores"] if score >= MULTI_FLOOR]
            if not wanted:
                # 有一个候选但分数都低过线 —— 说明它真的拿不准
                return self._pending(content_id, content, stage1["reason"] or "没有够格的章")
            for chapter_id, _score in wanted[:MAX_CHAPTERS]:
                placements.extend(self._place_in_chapter(content, chapter_id))

        if not placements:
            return self._pending(content_id, content, "这一章里没有够格的节")

        reasons = [item.get("_reason", "") for item in placements]
        for placement in placements:
            placement.pop("_reason", None)

        confidence = min(item["confidence"] for item in placements)
        relation = self._overall_relation(placements)
        return {
            "id": content_id,
            "content": content,
            "relation": relation,
            "placements": placements,
            "multi": len(placements) > 1,
            "confidence": round(confidence, 2),
            "action": decide_action(relation, confidence),
            "reason": next((r for r in reasons if r), stage1["reason"]),
            "chapter_title": placements[0]["chapter_title"],
            "section_title": placements[0]["section_title"],
        }

    # ---- 内部 ----

    def _place_in_chapter(self, content: str, chapter_id: str) -> list[dict]:
        chapter = self.tree.get(chapter_id)
        sections = self.tree.sections_of(chapter_id)
        stage2 = parse_stage(
            self.client.chat(STAGE2_SYSTEM, build_stage2_prompt(chapter.title, sections, content)),
            {node.id for node in sections},
            "section_title",
        )
        if stage2["decision"] == "pending":
            return []

        if stage2["decision"] == "new":
            return [
                {
                    "chapter_id": chapter.id,
                    "chapter_title": chapter.title,
                    "section_id": "",
                    "section_title": stage2["title"],
                    "is_new_chapter": False,
                    "is_new_section": True,
                    "confidence": min(stage2["confidence"], 1.0),
                    "_reason": stage2["reason"],
                }
            ]

        picked = [(sid, score) for sid, score in stage2["scores"] if score >= MULTI_FLOOR]
        return [
            {
                "chapter_id": chapter.id,
                "chapter_title": chapter.title,
                "section_id": section_id,
                "section_title": self.tree.get(section_id).title,
                "is_new_chapter": False,
                "is_new_section": False,
                "confidence": score,
                "_reason": stage2["reason"],
            }
            for section_id, score in picked[:MAX_SECTIONS]
        ]

    def _grow_new_chapter(self, content: str, stage1: dict) -> dict | None:
        stage2 = parse_stage(
            self.client.chat(STAGE2_SYSTEM, build_stage2_prompt(stage1["title"], [], content)),
            set(),
            "section_title",
        )
        if stage2["decision"] == "pending":
            return None
        return {
            "chapter_id": "",
            "chapter_title": stage1["title"],
            "section_id": "",
            "section_title": stage2["title"],
            "is_new_chapter": True,
            "is_new_section": True,
            "confidence": min(stage1["confidence"], stage2["confidence"]),
            "_reason": stage2["reason"] or stage1["reason"],
        }

    @staticmethod
    def _overall_relation(placements: list[dict]) -> str:
        if any(p["is_new_chapter"] for p in placements):
            return "新建"
        if any(p["is_new_section"] for p in placements):
            return "扩展"
        return "挂载"

    def _pending(self, content_id: str, content: str, reason: str) -> dict:
        return {
            "id": content_id,
            "content": content,
            "relation": "待定",
            "placements": [],
            "multi": False,
            "confidence": 0.0,
            "action": "inbox",
            "reason": reason,
            "chapter_title": "",
            "section_title": "",
            "proposal": {"chapter": "", "section": ""},
        }
