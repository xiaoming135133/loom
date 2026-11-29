"""跑评测：把带标准答案（gold）的题批量分类，算命中率。

在 server/ 目录下：
    python -m loom.eval --items samples/gaoshu50.jsonl --out out/eval50.csv

这里用 `seeds/tree-gaoshu.json` 这棵固定树，是因为评测必须有标准答案可对；
真实使用时树是空的、从内容里长出来的，没有 gold 可比。

一条内容可以挂多处，所以命中分两种：
  包含命中 —— gold 在挂载集合里（多挂一处也算对）
  严格命中 —— 挂载集合恰好只有 gold 一个

注意：gold 是单人标注，不是 docs/06 §4.2 要求的双人独立标注，
所以这些数字只能当参考，不能直接填进 docs/06 的「当前值」。
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from .classify import Classifier
from .tree import Tree

FIELDS = [
    "id",
    "content",
    "gold",
    "gold_title",
    "pred",
    "pred_title",
    "links",
    "relation",
    "confidence",
    "action",
    "hit",
    "exact",
    "chapter_hit",
]


def load_labelled_items(path: Path) -> list[dict]:
    items: list[dict] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        raw = json.loads(line)
        if not raw.get("gold"):
            raise SystemExit(f"第 {lineno} 行缺 gold 字段，没法算命中率")
        items.append(
            {
                "id": str(raw.get("id") or f"p{lineno:03d}"),
                "content": str(raw["content"]),
                "gold": str(raw["gold"]),
            }
        )
    return items


def evaluate(tree: Tree, items: list[dict], out_path: Path) -> dict:
    classifier = Classifier(tree)
    rows: list[dict] = []

    for index, item in enumerate(items, 1):
        result = classifier.classify(item["content"], item["id"])
        gold = item["gold"]
        placements = result["placements"]
        preds = [p["section_id"] for p in placements if p["section_id"]]
        titles = [p["section_title"] for p in placements]

        gold_chapter = tree.chapter_of(gold)
        pred_chapter_ids = {
            tree.chapter_of(node_id).id for node_id in preds if tree.chapter_of(node_id)
        }

        rows.append(
            {
                "id": result["id"],
                "content": result["content"],
                "gold": gold,
                "gold_title": tree.nodes[gold].title,
                "pred": "|".join(preds),
                "pred_title": "|".join(titles),
                "links": len(placements),
                "relation": result["relation"],
                "confidence": result["confidence"],
                "action": result["action"],
                "hit": gold in preds,
                "exact": preds == [gold],
                "chapter_hit": bool(gold_chapter and gold_chapter.id in pred_chapter_ids),
            }
        )
        if index % 10 == 0 or index == len(items):
            print(f"  已跑 {index}/{len(items)}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return {"rows": rows, "out": out_path}


def report(rows: list[dict]) -> str:
    total = len(rows)
    hits = sum(1 for row in rows if row["hit"])
    exacts = sum(1 for row in rows if row["exact"])
    chapter_hits = sum(1 for row in rows if row["chapter_hit"])
    multi = [row for row in rows if row["links"] > 1]
    filed = [row for row in rows if row["action"] != "inbox"]
    filed_hits = sum(1 for row in filed if row["hit"])
    auto = [row for row in rows if row["action"] == "auto"]
    auto_hits = sum(1 for row in auto if row["hit"])
    confirm = sum(1 for row in rows if row["action"] == "confirm")
    inbox = sum(1 for row in rows if row["action"] == "inbox")
    pending = sum(1 for row in rows if row["relation"] == "待定")
    avg_links = sum(row["links"] for row in rows) / total if total else 0

    def pct(part: int, whole: int) -> str:
        return f"{part / whole * 100:.1f}%" if whole else "—"

    lines = [
        f"共 {total} 条",
        f"  包含命中（gold 在挂载集合里）  {hits}/{total} = {pct(hits, total)}",
        f"  严格命中（只挂了 gold 一个）    {exacts}/{total} = {pct(exacts, total)}",
        f"  章节命中（同章即可）            {chapter_hits}/{total} = {pct(chapter_hits, total)}",
        f"  平均挂载数                      {avg_links:.2f} 处（多挂的 {len(multi)} 条）",
        f"  分流：自动归入 {len(auto)}／待确认 {confirm}／未归类箱 {inbox}（其中待定 {pending}）",
        f"  真正归入的那批的包含命中率      {filed_hits}/{len(filed)} = {pct(filed_hits, len(filed))}",
        f"  自动归入那批的包含命中率        {auto_hits}/{len(auto)} = {pct(auto_hits, len(auto))}",
    ]

    misses = [row for row in rows if not row["hit"]]
    if misses:
        lines.append("")
        lines.append("完全没挂上 gold（章节对也列出来，方便判断是不是近义节点）：")
        for row in misses:
            pred = row["pred_title"] or f'（{row["relation"]}）'
            flag = "章节对" if row["chapter_hit"] else "章节错"
            lines.append(
                f'  {row["id"]} 标准={row["gold_title"]} → 挂了 {pred}'
                f'  [{flag} {row["confidence"]:.2f} {row["action"]}]'
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m loom.eval", description="带标准答案的分类评测")
    parser.add_argument("--items", required=True, help="带 gold 字段的 JSONL")
    parser.add_argument("--tree", default="seeds/tree-gaoshu.json", help="固定的对照树 JSON")
    parser.add_argument("--out", default="out/eval.csv", help="逐条明细 CSV")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条")
    args = parser.parse_args(argv)

    tree = Tree.load(args.tree)
    items = load_labelled_items(Path(args.items))
    if args.limit > 0:
        items = items[: args.limit]

    print(f"对照树 {len(tree.nodes)} 个节点（{len(tree.chapters())} 章），待测 {len(items)} 条")
    outcome = evaluate(tree, items, Path(args.out))
    print()
    print(report(outcome["rows"]))
    print(f"\n明细已写到 {outcome['out']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
