"""OpenAI 兼容的聊天客户端，只用标准库——不装 requests 也能跑。

默认打 DeepSeek；换服务商只改 LLM_BASE_URL / LLM_MODEL，见 config.py。
支持文本和图片两种输入（图片走 chat_messages 的 content 数组）。
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from .config import Config


class LLMError(RuntimeError):
    """调用失败：密钥、网络、或接口返回了无法解析的东西。"""


class LLMClient:
    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config()

    def chat_messages(self, messages: list[dict], json_mode: bool = True) -> str:
        """发一轮完整的 messages，返回助手文本。失败按 max_retries 重试。"""
        key = self.config.require_key()
        url = f"{self.config.base_url}/chat/completions"
        body: dict = {"model": self.config.model, "messages": messages, "temperature": 0}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        }

        last_error: LLMError | None = None
        for attempt in range(self.config.max_retries + 1):
            request = urllib.request.Request(url, data=payload, method="POST", headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=self.config.timeout) as response:
                    data = json.loads(response.read().decode("utf-8"))
                try:
                    return data["choices"][0]["message"]["content"]
                except (KeyError, IndexError, TypeError):
                    raise LLMError(f"接口返回里没有 choices/message：{str(data)[:300]}") from None
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                if exc.code in (400, 401, 403, 404):
                    hint = "（密钥无效或没有该模型权限）" if exc.code in (401, 403) else ""
                    raise LLMError(f"接口返回 {exc.code}{hint}：{detail}") from None
                last_error = LLMError(f"接口返回 {exc.code}：{detail}")
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = LLMError(f"网络错误：{exc}")

            if attempt < self.config.max_retries:
                time.sleep(1.5 * (attempt + 1))

        raise last_error or LLMError("调用失败，原因未知")

    def chat(self, system: str, user: str, json_mode: bool = True) -> str:
        """纯文本的一轮对话。"""
        return self.chat_messages(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            json_mode=json_mode,
        )
