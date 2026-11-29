#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验提交信息 / PR 标题是否符合「类型(范围): 做了什么」。

本地用法（PowerShell，在仓库根目录执行）：
    python scripts/check_commit.py --title "feat(align): 加入符号路候选召回"
    python scripts/check_commit.py --range main..HEAD

不传任何参数时，只检查最近一条提交（git log -1）。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

TYPES = ("feat", "fix", "docs", "refactor", "test", "chore", "ci")
_PATTERN = re.compile(rf"^(?:{'|'.join(TYPES)})(?:\([^()\s]+\))?: .+$")

_EXAMPLES = (
    "feat(align): 加入符号路候选召回",
    "fix(align): 修正置信度越界时的分流",
    "docs: 拆分计划书为 docs/01–04",
)


def problem_of(subject: str) -> str | None:
    """返回这条提交的问题描述；没问题返回 None。"""
    subject = (subject or "").strip()
    if not subject:
        return "提交信息为空。"
    if subject.startswith(("Merge ", "Revert ")):
        return None  # 合并 / 回滚提交不检查

    first_line = subject.splitlines()[0].strip()
    if _PATTERN.match(first_line):
        if first_line.rstrip().endswith((".", "。", "!", "！")):
            return "结尾不要加句号或感叹号。"
        return None

    if ":" not in first_line:
        return "缺「: 」分隔。格式：类型(范围): 做了什么"
    head = first_line.split(":", 1)[0].strip()
    typ = head.split("(", 1)[0].strip()
    if typ not in TYPES:
        return f"类型「{typ or '空'}」不认识，可用：{' / '.join(TYPES)}"
    if not re.fullmatch(rf"{re.escape(typ)}\([^()\s]+\)", head):
        return "范围要用半角括号、不能带空格，例如 feat(align)；也可以不要范围。"
    if not first_line.split(":", 1)[1].strip():
        return "「: 」后面要有内容，写清楚做了什么。"
    return "格式不对，请参照：类型(范围): 做了什么"


def _print_help() -> None:
    print("规范：类型(范围): 做了什么")
    print(f"类型可选：{' / '.join(TYPES)}")
    print("示例：")
    for example in _EXAMPLES:
        print(f"  {example}")


def check_title(title: str) -> int:
    reason = problem_of(title)
    if reason:
        print(f"[X] PR 标题不合规：{title or '（空）'}")
        print(f"  原因：{reason}")
        _print_help()
        return 1
    print(f"[OK] 标题合规：{title}")
    return 0


def check_messages(log_args: list[str]) -> int:
    """按 git log 参数取提交并逐条校验，返回退出码。"""
    try:
        out = subprocess.check_output(
            ["git", "log", "--format=%H%x09%s", *log_args],
            text=True,
            encoding="utf-8",
        )
    except subprocess.CalledProcessError as exc:
        print(f"git log 执行失败：{exc.stderr or exc}")
        return 1

    problems: list[tuple[str, str, str]] = []
    total = 0
    for line in out.splitlines():
        if "\t" not in line:
            continue
        total += 1
        sha, subject = line.split("\t", 1)
        reason = problem_of(subject)
        if reason:
            problems.append((sha[:8], subject, reason))

    if not total:
        print("这个范围内没有提交可查。")
        return 0

    if problems:
        print(f"共检查 {total} 条提交，{len(problems)} 条不合规：\n")
        for sha, subject, reason in problems:
            print(f"[X] {sha}  {subject}")
            print(f"    → {reason}\n")
        _print_help()
        return 1

    print(f"[OK] {total} 条提交全部合规。")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="校验提交信息 / PR 标题")
    parser.add_argument("--title", help="校验一个 PR 标题")
    parser.add_argument("--range", help="校验一段提交范围，如 main..HEAD")
    args = parser.parse_args()

    if args.title is not None:
        return check_title(args.title)
    if args.range is not None:
        return check_messages([args.range])
    return check_messages(["-1"])


if __name__ == "__main__":
    sys.exit(main())
