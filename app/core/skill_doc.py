# -*- coding: utf-8 -*-
"""打印机管理器 - 技能包（给智能体用的说明书）

文件放在项目的 skill/printer-remote-print/ 下，打包时一并塞进 exe。
服务端直接从这里读取并可以现场渲染（填入真实地址与密钥）后下发。
"""
from __future__ import annotations

import io
import logging
import zipfile
from pathlib import Path

from ..config import resource_dir

log = logging.getLogger(__name__)

FOLDER = "printer-remote-print"
PH_URL = "{{BASE_URL}}"
PH_KEY = "{{AGENT_KEY}}"

_MIME = {
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".py": "text/x-python; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}


def skill_dir() -> Path:
    """定位技能包目录（源码运行 / 打包后都能找到）"""
    candidates = [
        resource_dir() / "skill" / FOLDER,
        Path(__file__).resolve().parent.parent.parent / "skill" / FOLDER,
        Path(__file__).resolve().parent.parent / "skill" / FOLDER,
    ]
    for cand in candidates:
        if cand.is_dir():
            return cand
    return candidates[0]


def files() -> dict[str, bytes]:
    """相对路径 -> 内容"""
    root = skill_dir()
    out: dict[str, bytes] = {}
    if not root.is_dir():
        log.warning("未找到技能包目录：%s", root)
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            out[str(p.relative_to(root)).replace("\\", "/")] = p.read_bytes()
    return out


def read(rel: str) -> str:
    p = skill_dir() / rel
    try:
        return p.read_text(encoding="utf-8")
    except Exception:
        return ""


def render(text: str, base_url: str, agent_key: str) -> str:
    return (text or "").replace(PH_URL, base_url).replace(PH_KEY, agent_key)


def skill_md(base_url: str = PH_URL, agent_key: str = PH_KEY) -> str:
    return render(read("SKILL.md"), base_url, agent_key)


def reference_md(base_url: str = PH_URL, agent_key: str = PH_KEY) -> str:
    return render(read("reference.md"), base_url, agent_key)


INSTALL_TXT = """SXS 远程打印 · 技能安装说明
====================================================

这份压缩包是给智能体用的「技能」。把它解压后放到智能体的技能目录，
或者直接把 SKILL.md 的内容贴进对话里，它会知道怎么把文件传过来打印。

已经预填好的参数（不用再改）：
  服务地址 BASE_URL = {base_url}
  AI 密钥 AGENT_KEY = {agent_key}

自检（浏览器或 curl 都能试）：
  curl -H "X-Agent-Key: {agent_key}" "{base_url}api/agent/info"

打印一个文件：
  python scripts/sxs_print.py --url "{base_url}" --key "{agent_key}" 报告.docx --wait

在任意聊天窗口里装给智能体：
  把本文件下面那一整段「给智能体的指令」复制给它即可。

------------------------------------------------------------
给智能体的指令（从下一行开始复制）
------------------------------------------------------------
SKILL.md 全文见同目录 SKILL.md；核心就三步：
1. GET {base_url}api/agent/info  自检（带 X-Agent-Key: {agent_key}）
2. POST {base_url}api/agent/print 上传文件
3. 轮询 wait_url 或等我回调，把结果告诉用户

规则：不要泄露密钥；不要自动重试超过一次；失败时把 message 原文转告用户。
"""


def package_zip(base_url: str, agent_key: str) -> bytes:
    """打包整份技能（已填入真实地址与密钥）"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, data in files().items():
            if rel.lower().endswith(".md"):
                text = data.decode("utf-8", "replace")
                data = render(text, base_url, agent_key).encode("utf-8")
            zf.writestr(f"{FOLDER}/{rel}", data)
        zf.writestr(
            f"{FOLDER}/安装说明.txt",
            INSTALL_TXT.format(base_url=base_url, agent_key=agent_key),
        )
    return buf.getvalue()


def get(name: str, base_url: str = PH_URL, agent_key: str = PH_KEY) -> tuple[bytes, str] | None:
    """供 HTTP 接口使用：name 为相对路径，或 package.zip / install.md"""
    name = (name or "").lstrip("/")
    if name in ("", "index", "index.html"):
        name = "SKILL.md"

    if name == "package.zip":
        return package_zip(base_url, agent_key), "application/zip"

    if name == "install.md":
        text = INSTALL_TXT.format(base_url=base_url, agent_key=agent_key)
        text += "\n\n---\n\n" + skill_md(base_url, agent_key)
        return text.encode("utf-8"), "text/markdown; charset=utf-8"

    if name == "SKILL.md":
        return skill_md(base_url, agent_key).encode("utf-8"), _MIME[".md"]
    if name == "reference.md":
        return reference_md(base_url, agent_key).encode("utf-8"), _MIME[".md"]

    data = files().get(name)
    if data is None:
        return None
    mime = _MIME.get(Path(name).suffix.lower(), "application/octet-stream")
    return data, mime
