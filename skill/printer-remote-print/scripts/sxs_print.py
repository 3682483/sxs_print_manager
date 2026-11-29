#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SXS 远程打印 CLI —— 给智能体或脚本调用，只用标准库。

用法：
    python sxs_print.py --url http://192.168.3.77:8899/ --key sxs_xxx 报告.docx --wait
    python sxs_print.py --url ... --key ... a.pdf b.docx --printer "HP M1136" --copies 2

退出码：0 成功；1 打印失败；2 参数/连接错误
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


def _request(url: str, key: str, data: bytes | None = None, headers: dict | None = None,
             method: str | None = None, timeout: float = 30.0) -> dict:
    hdrs = {"X-Agent-Key": key, "User-Agent": "sxs-print-cli/1.0"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            return json.loads(body)
        except Exception:
            raise SystemExit(f"HTTP {exc.code}: {body[:300]}")
    except (urllib.error.URLError, socket.timeout) as exc:
        raise SystemExit(f"连不上 {url}：{exc}")


def _multipart(fields: dict, filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = "----SXS" + uuid.uuid4().hex
    parts: list[bytes] = []
    for name, value in fields.items():
        if value is None or value == "":
            continue
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8")
        )
    ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    parts.append(
        (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
         f"filename=\"{filename}\"\r\nContent-Type: {ctype}\r\n\r\n").encode("utf-8")
    )
    parts.append(content)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), boundary


def submit(base: str, key: str, path: str, printer: str, copies: int, pages: str,
           notify: str) -> dict:
    with open(path, "rb") as f:
        content = f.read()
    body, boundary = _multipart(
        {"printer": printer, "copies": copies, "pages": pages, "notify_url": notify},
        os.path.basename(path), content,
    )
    return _request(
        urllib.parse.urljoin(base, "api/agent/print"), key, data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        timeout=120,
    )


def wait_done(base: str, key: str, job_id: int, timeout: float = 300.0) -> dict:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        info = _request(urllib.parse.urljoin(base, f"api/agent/job/{job_id}?wait=25"), key,
                        timeout=40)
        job = info.get("job") or {}
        status = job.get("status", "")
        if status != last:
            last = status
            print(f"  …{status} {job.get('message', '')}", file=sys.stderr)
        if status in ("done", "failed", "cancelled"):
            return job
    return {"status": "timeout", "message": "等待超时，任务可能仍在队列里"}


def main() -> int:
    ap = argparse.ArgumentParser(description="SXS 打印机管理器 · 远程打印")
    ap.add_argument("files", nargs="+", help="要打印的文件")
    ap.add_argument("--url", default=os.environ.get("SXS_PRINT_URL", ""), help="服务地址")
    ap.add_argument("--key", default=os.environ.get("SXS_AGENT_KEY", ""), help="AI 密钥")
    ap.add_argument("--printer", default="", help="打印机名称，留空用默认")
    ap.add_argument("--copies", type=int, default=1, help="份数")
    ap.add_argument("--pages", default="", help="页码范围，如 1-3,5")
    ap.add_argument("--notify", default="", help="回调地址")
    ap.add_argument("--wait", action="store_true", help="等待打印完成")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    args = ap.parse_args()

    if not args.url or not args.key:
        print("需要 --url 和 --key（或环境变量 SXS_PRINT_URL / SXS_AGENT_KEY）", file=sys.stderr)
        return 2
    base = args.url if args.url.endswith("/") else args.url + "/"

    results = []
    for path in args.files:
        if not os.path.isfile(path):
            print(f"文件不存在：{path}", file=sys.stderr)
            return 2
        if not args.json:
            print(f"→ 提交 {os.path.basename(path)} …", file=sys.stderr)
        resp = submit(base, args.key, path, args.printer, args.copies, args.pages, args.notify)
        if not resp.get("ok"):
            print(json.dumps(resp, ensure_ascii=False))
            return 1
        job = {"file": os.path.basename(path), "job_id": resp["job_id"], "status": "queued"}
        if args.wait:
            final = wait_done(base, args.key, resp["job_id"])
            job.update({k: final.get(k) for k in ("status", "message", "total_pages")})
        results.append(job)

    print(json.dumps(results if len(results) > 1 else results[0], ensure_ascii=False, indent=2))
    ok = all(r.get("status") in ("queued", "done") for r in results)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
