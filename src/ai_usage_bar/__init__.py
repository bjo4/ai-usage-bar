"""AI Usage Bar：Claude Code / Codex / Antigravity CLI 多帳號切換與用量查詢。"""
import os, re

try:
    from importlib.metadata import version as _v
    __version__ = _v("ai-usage-bar")
except Exception:   # 從原始碼執行
    _here = os.path.dirname(os.path.realpath(__file__))
    try:
        __version__ = open(os.path.join(_here, "..", "..", "VERSION")).read().strip()
    except OSError:
        # Homebrew 只裝 bin / src / shell，版本號在路徑裡：…/Cellar/ai-usage-bar/1.4.0/libexec/src/ai_usage_bar
        _m = re.search(r"/Cellar/[^/]+/(\d+(?:\.\d+)*)", _here)
        __version__ = _m.group(1) if _m else "0"
