"""50 题对齐评测：同一批题，分别用大模型和离线规则判一遍，比命中率。

在仓库根目录：

    python -m server.eval                  # 两种判定器都跑，出对比表
    python -m server.eval --judge llm      # 只跑大模型
    python -m server.eval --judge offline  # 只跑离线规则（不需要密钥）

数据在 `tree-gaoshu.json`（固定的对照树，5 章 35 个知识点）和 `gaoshu50.jsonl`
（50 道大一上高数题，每条带 `gold`）。

**注意**：gold 是单人标注，不是 docs/06 §4.2 要求的双人独立标注，所以这组数字只能当预检，
不能直接填进 docs/06 的「当前值」。
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from server.providers import OfflineRelationJudge
from server.llm_judge import LLMJudge

HERE = Path(__file__).resolve().parent


def load_nodes() -> list[dict[str, Any]]:
    return json.loads((HERE / "tree-gaoshu.json").read_text(encoding="utf-8"))["nodes"]


def load_problems(limit: int = 0) -> list[dict[str, Any]]:
    problems = [
        json.loads(line)
        for line in (HERE / "gaoshu50.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return problems[:limit] if limit > 0 else problems


def chapter_of(nodes: list[dict[str, Any]], node_id: str | None) -> str | None:
    """往上找到「章」这一层。"""
    by_id = {node["id"]: node for node in nodes}
    current = by_id.get(node_id or "")
    seen: set[str] = set()
    last_chapter = None
    while current and current["id"] not in seen:
        seen.add(current["id"])
        if current["node_type"] == "chapter":
            last_chapter = current["id"]
        if current["node_type"] == "course":
            break
        current = by_id.get(current.get("parent_id") or "")
    return last_chapter


def run(judge_name: str, judge: Any, nodes: list[dict[str, Any]], problems: list[dict[str, Any]]) -> dict:
    rows = []
    started = time.perf_counter()
    for index, problem in enumerate(problems, 1):
        content = {"title": "", "summary": "", "recognized_text": problem["content"], "latex": ""}
        begin = time.perf_counter()
        suggestion = judge.judge(content, nodes)
        elapsed = int((time.perf_counter() - begin) * 1000)
        gold = problem["gold"]
        predicted = suggestion.get("targetId")
        rows.append(
            {
                "id": problem["id"],
                "gold": gold,
                "gold_relation": problem.get("gold_relation", ""),
                "predicted": predicted,
                "relation": suggestion.get("relation"),
                "confidence": suggestion.get("confidence"),
                "band": suggestion.get("thresholdBand"),
                "hit": predicted == gold,
                "chapter_hit": chapter_of(nodes, predicted) == chapter_of(nodes, gold),
                "ms": elapsed,
                "reason": suggestion.get("reason", ""),
            }
        )
        if index % 10 == 0 or index == len(problems):
            print(f"  [{judge_name}] {index}/{len(problems)}")
    return {
        "name": judge_name,
        "rows": rows,
        "total_ms": int((time.perf_counter() - started) * 1000),
    }


def summarize(result: dict) -> str:
    rows = result["rows"]
    total = len(rows) or 1
    hits = sum(1 for row in rows if row["hit"])
    chapter_hits = sum(1 for row in rows if row["chapter_hit"])
    bands = Counter(row["band"] for row in rows)
    relations = Counter(row["relation"] for row in rows)
    avg_ms = int(sum(row["ms"] for row in rows) / total)
    return (
        f"{result['name']:<8} 命中 {hits}/{total} = {hits / total * 100:.1f}%"
        f"　章节命中 {chapter_hits}/{total} = {chapter_hits / total * 100:.1f}%"
        f"　平均 {avg_ms} ms/条"
        f"\n         关系分布 {dict(relations)}"
        f"\n         分流分布 {dict(bands)}"
    )


def show_misses(result: dict, nodes: list[dict[str, Any]], limit: int = 8) -> None:
    titles = {node["id"]: node["title"] for node in nodes}
    misses = [row for row in result["rows"] if not row["hit"]]
    if not misses:
        return
    print(f"\n  {result['name']} 没命中的 {len(misses)} 条：")
    for row in misses[:limit]:
        predicted = titles.get(row["predicted"] or "", "（未指定）")
        flag = "章节对" if row["chapter_hit"] else "章节错"
        print(
            f"    {row['id']} 标准={titles.get(row['gold'], row['gold'])} → 预测={predicted}"
            f"  [{row['relation']} {row['band']} {flag}]"
        )
    if len(misses) > limit:
        print(f"    …… 还有 {len(misses) - limit} 条")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m server.eval", description="50 题对齐评测")
    parser.add_argument("--judge", choices=["llm", "offline", "both"], default="both")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条，调试用")
    parser.add_argument("--out", default="", help="把逐条明细写到这个 JSON 文件")
    args = parser.parse_args(argv)

    nodes = load_nodes()
    problems = load_problems(args.limit)
    print(f"对照树 {len(nodes)} 个节点，待测 {len(problems)} 条\n")

    results = []
    if args.judge in ("llm", "both"):
        judge = LLMJudge()
        if not judge.available:
            print("没找到 LLM_API_KEY，跳过 llm（先按 server/.env.example 配一下）\n")
        else:
            print(f"用 {judge.model} 判定中……")
            results.append(run("大模型", judge, nodes, problems))
            print()
    if args.judge in ("offline", "both"):
        print("用离线规则判定中……")
        results.append(run("离线规则", OfflineRelationJudge(), nodes, problems))
        print()

    if not results:
        return 1

    print("=" * 60)
    for result in results:
        print(summarize(result))
        print()
    for result in results:
        show_misses(result, nodes)

    if len(results) == 2:
        best = results[0] if results[0]["rows"] and sum(r["hit"] for r in results[0]["rows"]) >= sum(
            r["hit"] for r in results[1]["rows"]
        ) else results[1]
        print(f"\n命中更多的一方：{best['name']}")

    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n明细已写到 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
