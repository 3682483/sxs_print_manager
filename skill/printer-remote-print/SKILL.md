---
name: sxs-remote-print
description: 通过 SXS 打印机管理器把文件远程发送到用户的打印机打印，并等待打印结果通知。当用户说「把这份文件打印出来」「发到打印机」「帮我打一下这个文档」时需要本技能。
metadata:
  version: 1.1.0
  vendor: SXS工作室
---

# SXS 远程打印

把一个文件送到用户那台装着「打印机管理器」的电脑上打印。你只需要一次 HTTP 上传，
然后确认它有没有打出来，再把结果告诉用户。

## 一、先看配置

| 项目 | 值 |
| --- | --- |
| BASE_URL | `{{BASE_URL}}` |
| AGENT_KEY | `{{AGENT_KEY}}` |

所有请求都必须带上这个请求头，否则会被拒绝（401）：

```
X-Agent-Key: {{AGENT_KEY}}
```

> 也可以用 `Authorization: Bearer {{AGENT_KEY}}`，二者等效。

## 二、先自检一次（每次会话开始时做一次即可）

```
GET {{BASE_URL}}api/agent/info
X-Agent-Key: {{AGENT_KEY}}
```

返回里重点看三样：

- `printers`：可用打印机列表，`name` 是提交时要传的值
- `default_printer`：不指定打印机时用哪台
- `formats`：支持的文件后缀

如果这里就失败（连不上 / 401），**不要继续下一步**，直接把原因告诉用户：
连不上通常是用户那边没点「启动服务」，或手机/电脑不在同一网络。

## 三、提交打印任务

```
POST {{BASE_URL}}api/agent/print
X-Agent-Key: {{AGENT_KEY}}
Content-Type: multipart/form-data
```

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `file` | 是 | 文件本体，直接传原始文件，不要自己转 PDF |
| `printer` | 否 | 打印机名，必须来自 `/api/agent/info` 的 `name` |
| `copies` | 否 | 份数，1–99，默认 1 |
| `pages` | 否 | 页码范围，如 `1-3,5`；留空打印全部 |
| `notify_url` | 否 | 打印结束后回调的地址，见第四节 B |

成功返回：

```json
{
  "ok": true,
  "job_id": 12,
  "status": "queued",
  "file": "季度报告.docx",
  "printer": "HP LaserJet M1136",
  "status_url": "{{BASE_URL}}api/agent/job/12",
  "wait_url": "{{BASE_URL}}api/agent/job/12?wait=25"
}
```

单个文件不超过 200MB；支持 PDF、Word、Excel、PPT、图片、纯文本等
（Office 文档由服务端转换，你不需要预处理）。

## 四、等结果（两种方式，任选其一）

### A. 长轮询（默认用这个，最省事）

```
GET {{BASE_URL}}api/agent/job/12?wait=25
X-Agent-Key: {{AGENT_KEY}}
```

不传 `wait` 立刻返回当前状态；传 `wait=25` 会在状态变化或超时（最多 25 秒）后返回。
**循环调用 `wait_url` 直到 `status` 变成终态**，中间状态（`queued`/`converting`/`printing`）
继续等，不要每 1 秒猛刷。

### B. 回调（你有可被公网访问的地址时用）

提交任务时带上 `notify_url`，打印结束服务端会 POST：

```json
{
  "event": "job.finished",
  "job_id": 12,
  "status": "done",
  "file_name": "季度报告.docx",
  "printer": "HP LaserJet M1136",
  "copies": 1,
  "total_pages": 3,
  "message": "已提交 3 页到 HP LaserJet M1136",
  "finished_at": "2026-11-29T23:41:02+0800"
}
```

回调失败会重试 3 次（2s / 4s / 6s 退避）。你的接口请在 3 秒内返回 2xx，
不要在里面做耗时操作。

## 五、状态含义

| status | 含义 | 你要做什么 |
| --- | --- | --- |
| `queued` | 排队中 | 继续等 |
| `converting` | 正在转成打印格式 | 继续等（Office 文档首次约 3–10 秒） |
| `printing` | 正在发送到打印机 | 继续等 |
| `done` | 已送达打印机 | 告诉用户成功 |
| `failed` | 失败 | 把 `message` 原文转告用户 |
| `cancelled` | 被取消 | 告知用户已被取消 |

## 六、给用户的话术

- 成功：`已发送到「HP LaserJet M1136」，共 3 页 × 1 份，任务号 #12。`
- 失败：`打印没成功：<message 原文>。` 不要自己编原因。
- 超时（3 分钟还没终态）：`任务已提交但还没打完，任务号 #12，可以在电脑端「任务列表」查看。`

## 七、规矩

1. **不要**伪造或猜测 `job_id`，一切以接口返回为准。
2. **不要**自动重试超过 1 次；重试前先重新 `GET /api/agent/info` 确认打印机还在。
3. **不要**把 `AGENT_KEY` 写进日志、回复或任何对外内容里。
4. **不要**替用户决定打印机；`/api/agent/info` 里有 `default_printer` 就用它，
   有多台且用户没指定时，问一句再打。
5. 用户要打印多个文件时，逐个提交，每个都能拿到独立 `job_id`。

## 八、不想写代码？

技能包自带命令行脚本 `scripts/sxs_print.py`（只用标准库，Python 3 即可）：

```bash
python scripts/sxs_print.py \
  --url "{{BASE_URL}}" \
  --key "{{AGENT_KEY}}" \
  报告.docx --printer "HP LaserJet M1136" --copies 2 --wait
```

`--wait` 会一直等到打完并输出最终 JSON，退出码 0 表示成功。
完整接口细节见同目录 `reference.md`。
