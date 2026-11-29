"""命令行：把一个 JSONL 里的内容批量归到知识树上。

在 server/ 目录下：
    python -m loom.cli --items samples/items.jsonl --out out/result.csv
    python -m loom.cli --items samples/items.jsonl --dry-run     # 只看提示词，不调接口、不花钱

条目格式：一行一条，`{"id": "k001", "content": "…"}`；直接写纯文本也行，自动编号。
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from .classify import Classifier, build_stage1_prompt
from .tree import Tree

ACTION_LABEL = {"auto": "自动归入", "confirm": "待确认", "inbox": "未归类箱"}
NEW_LABEL = {"auto": "自动新建", "confirm": "待确认", "inbox": "未归类箱"}

FIELDS = ["id", "content", "relation", "placements", "links", "confidence", "action", "reason"]


def _force_utf8_stdout() -> None:
    """Windows 控制台默认 GBK，中文会乱码或直接抛 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def load_items(path: Path) -> list[dict]:
    items: list[dict] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if line.startswith("{"):
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"第 {lineno} 行不是合法 JSON：{exc}") from None
            content = str(raw.get("content") or "").strip()
            if not content:
                raise SystemExit(f"第 {lineno} 行缺 content 字段")
            items.append({"id": str(raw.get("id") or f"k{lineno:03d}"), "content": content})
        else:
            items.append({"id": f"k{lineno:03d}", "content": line})
    if not items:
        raise SystemExit(f"{path} 里没有可分类的条目")
    return items


def action_label(result: dict) -> str:
    if result["relation"] == "新建":
        return NEW_LABEL[result["action"]]
    return ACTION_LABEL[result["action"]]


def where_of(result: dict) -> str:
    places = result["placements"]
    if not places:
        return result["relation"]
    return " ＋ ".join(p["section_title"] for p in places)


def render_summary(results: list[dict], tree: Tree) -> str:
    counts = Counter(result["action"] for result in results)
    multi = sum(1 for item in results if item["multi"])
    lines = [
        "共 {} 条：{}，其中多处挂载 {} 条".format(
            len(results),
            "，".join(
                f"{ACTION_LABEL[action]} {counts.get(action, 0)}"
                for action in ("auto", "confirm", "inbox")
            ),
            multi,
        )
    ]

    groups: dict[str, list[dict]] = {}
    for result in results:
        key = result["chapter_title"] or "未归类箱 / 待定"
        groups.setdefault(key, []).append(result)

    for key in groups:
        lines.append("")
        lines.append(f"{key}（{len(groups[key])}）")
        for result in groups[key]:
            text = result["content"]
            if len(text) > 34:
                text = text[:34] + "…"
            lines.append(
                f"  · [{action_label(result)}] {where_of(result)}"
                f"（{result['confidence']:.2f}） {text}"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdout()
    parser = argparse.ArgumentParser(
        prog="python -m loom.cli",
        description="先选章、再选节；够格的候选都挂上，都不够格就进未归类箱。",
    )
    parser.add_argument("--items", required=True, help="待分类的 JSONL 文件")
    parser.add_argument(
        "--tree",
        default="seeds/tree-gaoshu.json",
        help="作为起点的知识树 JSON；给个空树就是全凭内容长",
    )
    parser.add_argument("--out", default="out/classify-result.csv", help="结果 CSV")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条，调试用")
    parser.add_argument("--dry-run", action="store_true", help="只打印第一段的提示词，不调用接口")
    args = parser.parse_args(argv)

    tree = Tree.load(args.tree)
    items = load_items(Path(args.items))
    if args.limit > 0:
        items = items[: args.limit]

    if args.dry_run:
        print(build_stage1_prompt(tree, items[0]["content"]))
        print(f"\n（dry-run：共 {len(items)} 条待分类，没有调用接口）")
        return 0

    classifier = Classifier(tree)
    results: list[dict] = []
    for index, item in enumerate(items, 1):
        result = classifier.classify(item["content"], item["id"])
        results.append(result)
        flag = "＋多挂" if result["multi"] else ""
        print(
            f"[{index}/{len(items)}] {action_label(result)} · {where_of(result)}"
            f"（{result['confidence']:.2f}）{flag}"
        )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for result in results:
            writer.writerow(
                {
                    **result,
                    "placements": "；".join(
                        f'{p["chapter_title"]} / {p["section_title"]}' for p in result["placements"]
                    ),
                    "links": len(result["placements"]),
                }
            )

    print()
    print(render_summary(results, tree))
    print(f"\n明细已写到 {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
