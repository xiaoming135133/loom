"""LOOM 云端结构服务：把一条新内容归到知识树上的某个节点。

分层：
  tree.py      知识树（课程 / 章 / 知识点）
  llm.py       OpenAI 兼容的聊天客户端，只用标准库
  classify.py  四选一关系判定 + 阈值分流（§2.3.1）
  cli.py       命令行：批量分类一个 JSONL
"""

__all__ = ["tree", "llm", "classify"]
