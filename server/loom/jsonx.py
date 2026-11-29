"""把模型吐出来的 JSON 宽容地解析出来。

模型偶尔会包一层 ```json 或者多说一句废话，直接 json.loads 会炸。
"""

from __future__ import annotations

import json


def loads_lenient(text: str) -> dict:
    """解析成 dict；实在解析不出来返回空 dict，绝不抛异常。"""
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
