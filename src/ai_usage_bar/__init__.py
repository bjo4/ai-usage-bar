"""AI Usage Bar：Claude Code / Codex / Antigravity CLI 多帳號切換與用量查詢。"""
import os

try:
    from importlib.metadata import version as _v
    __version__ = _v("ai-usage-bar")
except Exception:   # 從原始碼執行
    try:
        __version__ = open(os.path.join(os.path.dirname(__file__), "..", "..", "VERSION")).read().strip()
    except OSError:
        __version__ = "0"
