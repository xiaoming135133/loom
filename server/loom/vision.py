"""看图：把一张照片读成文字，供后面的分类用。

这是 docs/02 §2.3.3「版面分区 → 文字/公式识别」最省事的替代：
不接独立 OCR，直接把图交给多模态模型。

注意：实测 `deepseek-flash` 能读图，`deepseek-v4-pro` 不能。
换模型时先拿一张图试，别想当然。
"""

from __future__ import annotations

import base64
from pathlib import Path

from .jsonx import loads_lenient
from .llm import LLMClient

MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

SYSTEM_PROMPT = "你在帮学生把课堂照片整理成可检索的笔记。只输出 JSON，不要任何解释文字。"

USER_PROMPT = (
    "把这张图里的内容转成文字，供后续归类使用。\n"
    "要求：\n"
    "- content：这页讲的内容，一两句话，保留关键的定理名、定义名、公式名。\n"
    "- latex：图里的主要公式，用 LaTeX 写；图里没有公式就留空字符串。\n"
    "- 如果图太糊、看不清、或者根本不是学习内容，content 就写「看不清」，latex 留空。\n"
    '输出格式：{"content": "...", "latex": "..."}'
)


def describe(client: LLMClient, image_bytes: bytes, filename: str = "image.png") -> dict:
    """图 → {"content": 文字描述, "latex": 公式}。解析不了就退回空结果。"""
    mime = MIME.get(Path(filename).suffix.lower(), "image/png")
    payload = base64.b64encode(image_bytes).decode()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": USER_PROMPT},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{payload}"}},
            ],
        },
    ]
    data = loads_lenient(client.chat_messages(messages))
    return {
        "content": str(data.get("content") or "").strip(),
        "latex": str(data.get("latex") or "").strip(),
    }
