# SXS 打印机管理器 · 接口参考

面向智能体/脚本的完整接口说明。所有接口都需要鉴权头。

```
X-Agent-Key: <AGENT_KEY>
# 或
Authorization: Bearer <AGENT_KEY>
```

测试连通性时也可以用查询参数：`?key=<AGENT_KEY>`（不建议长期使用）。

---

## 1. GET /api/agent/info

返回服务能力，用于开打前自检。

```json
{
  "ok": true,
  "app": "打印机管理器",
  "version": "1.1.0",
  "base_url": "http://192.168.3.77:8899/",
  "default_printer": "HP LaserJet M1136",
  "printers": [
    {"name": "HP LaserJet M1136", "status_text": "空闲", "is_default": true, "virtual": false}
  ],
  "formats": [".pdf", ".docx", ".xlsx", ".pptx", ".png", "..."],
  "max_upload_mb": 200,
  "callback_supported": true,
  "long_poll_max": 30
}
```

---

## 2. POST /api/agent/print

`multipart/form-data` 上传并排队打印。

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `file` | file | 是 | 原始文件 |
| `printer` | str | 否 | 打印机名，需存在于 printers |
| `copies` | int | 否 | 1–99，默认 1 |
| `pages` | str | 否 | `1-3,5`、`1-3;5` 均可 |
| `notify_url` | str | 否 | 结束回调地址，需 http/https |

成功 `200`：

```json
{"ok": true, "job_id": 12, "status": "queued", "file": "报告.docx",
 "printer": "HP LaserJet M1136", "size": 34821,
 "status_url": "http://.../api/agent/job/12",
 "wait_url": "http://.../api/agent/job/12?wait=25"}
```

错误：

| 状态码 | error | 原因 |
| --- | --- | --- |
| 400 | 不支持的格式：.exe | 扩展名不在白名单 |
| 400 | 打印机不可用：xxx | printer 不存在或离线 |
| 401 | 密钥无效 | AGENT_KEY 不对 |
| 413 | 文件超过 200MB 限制 | 文件太大 |
| 500 | 提交任务失败 | 服务端异常，可重试一次 |

---

## 3. GET /api/agent/job/<job_id>

查询单个任务。带 `?wait=N`（N ≤ 30）时做长轮询：状态发生变化或 N 秒后返回。

```json
{
  "ok": true,
  "job": {
    "id": 12, "status": "done", "progress": 100,
    "file_name": "报告.docx", "printer": "HP LaserJet M1136",
    "copies": 1, "total_pages": 3, "message": "已提交 3 页到 HP LaserJet M1136",
    "source": "agent", "source_ip": "10.0.0.7",
    "created_at": 1796000000.0, "finished_at": 1796000021.0,
    "notified": 1
  }
}
```

`404` 表示任务号不存在（可能被清理）。

---

## 4. GET /api/agent/jobs?limit=20

最近任务列表，字段同上，按提交时间倒序。便于「我刚才那个打完了吗」这类追问。

---

## 5. 回调（notify_url）

打印结束（done / failed / cancelled）时 POST JSON：

```json
{
  "event": "job.finished",
  "job_id": 12,
  "status": "done",
  "file_name": "报告.docx",
  "printer": "HP LaserJet M1136",
  "copies": 1,
  "pages": "",
  "total_pages": 3,
  "message": "已提交 3 页到 HP LaserJet M1136",
  "source": "agent",
  "finished_at": "2026-11-29T23:41:02+0800",
  "notified_to": "https://your-agent.example.com/hooks/print"
}
```

约定：

- 收到 2xx 视为送达，否则重试 3 次（2s / 4s / 6s）
- 请 3 秒内返回，不要阻塞
- 可能重复投递，请按 `job_id` 幂等处理

---

## 6. 常见问题

**连不上**：电脑端没点「启动服务」，或不在同一网络；外网访问需用户配置
公网地址/内网穿透，并把地址告诉你。

**401**：密钥被用户重置过，让用户复制新密钥。

**一直 converting**：Office 文档转换依赖 LibreOffice，首次启动较慢；
超过 3 分钟仍未结束，可以查 `/api/agent/jobs` 看是否已 failed。

**打印出来是空白**：源文件受保护或字体缺失，建议让用户先导出 PDF 再重试。
