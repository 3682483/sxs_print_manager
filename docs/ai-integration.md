# 智能体接入：从「说一句话」到「纸出来了」

这份文档讲清楚三件事：**谁在做什么**、**请求怎么走**、**失败了怎么查**。
接口字段的完整定义见 [../skill/printer-remote-print/reference.md](../skill/printer-remote-print/reference.md)。

---

## 1. 三个角色

| 角色 | 在哪 | 负责 |
| --- | --- | --- |
| 你 | 手机 / 聊天窗口 | 说「把这份报告打出来」 |
| 智能体 | 云端或本地 | 读技能、调接口、汇报结果 |
| 打印网关 | 那台连着打印机的电脑 | 收文件、转格式、真打印、发通知 |

文件只经过你自己的电脑。智能体拿到的是「已提交」「已打印」，不需要接触打印机驱动、纸张、队列这些细节。

---

## 2. 一次完整交互

```mermaid
sequenceDiagram
    autonumber
    participant U as 你
    participant A as 智能体
    participant G as 打印网关（本机）
    participant P as 打印机

    U->>A: 把这份季度报告打出来（附文件）
    A->>G: GET /api/agent/info（X-Agent-Key）
    G-->>A: 打印机列表 + 默认打印机
    A->>G: POST /api/agent/print（file + printer + copies + notify_url）
    G->>G: 存入 inbox → 排队
    G-->>A: {"job_id":12,"wait_url":"...?wait=25"}
    G->>G: 转 PDF → 送打印队列
    G->>P: 真正打印

    alt 智能体给了 notify_url
        G->>A: POST job.finished {"status":"done","total_pages":3}
    else 智能体用长轮询
        A->>G: GET /api/agent/job/12?wait=25
        G-->>A: {"status":"done","total_pages":3}
    end

    A-->>U: 已发送到「HP LaserJet M1136」，共 3 页
```

本机界面上，任务会立刻出现在「任务列表」，状态依次是
`排队中 → 转换中 → 打印中 → 已完成`，来源显示为 **远程**（鼠标悬停能看到智能体的 IP）。

---

## 3. 地址：本地还是公网

网关启动后有两个候选地址，程序会**自动挑一个**给智能体用：

| 配置 | 使用的地址 | 适用 |
| --- | --- | --- |
| 「① 连接信息」里填了公网地址 | 你填的那个，如 `https://print.example.com/` | 智能体在云端、你在外面 |
| 留空 | 局域网地址，如 `http://192.168.3.77:8899/` | 智能体也在这台电脑/同一网络 |

这个选择同时影响三处，保持一处配置、处处一致：

- 左侧二维码里编码的地址（手机扫码不再局限于内网）
- Skill 包与安装指令里写死的 `BASE_URL`
- 提交任务返回的 `status_url` / `wait_url`，以及回调里的 `base_url`

**公网地址怎么来**（任选其一，都属于「你自己的通道」，不经过第三方打印服务）：

- 已有域名 + 反向代理：把 `https://print.example.com` 反代到本机 `8899`
- 内网穿透：frp、Cloudflare Tunnel、Tailscale Funnel、花生壳等，拿到一个 https 地址
- 路由器端口映射（不建议：http 明文，口令会裸奔）

填完点「保存」，点「自检」确认能从外网访问（在手机 4G 下打开二维码试试最直接）。

---

## 4. 两个密钥，别搞混

| | 网页口令 | AI 密钥 |
| --- | --- | --- |
| 用途 | 手机浏览器上传文件 | 智能体调接口 |
| 形态 | 6 位，好念好输入 | `sxs_` + 32 位，长且随机 |
| 位置 | 左侧「远程接收」卡片 | 「AI 接入」页 |
| 能做什么 | 上传打印、看自己的任务 | 上传打印、查任务、读接口文档 |
| 会不会泄露 | 扫码时在链接里，仅限局域网使用 | 只在你和智能体之间传，别贴到公开地方 |

两者相互独立：换掉网页口令不影响智能体，重置 AI 密钥也不影响扫码。
密钥被怀疑泄露时，点「重置」——旧密钥立刻失效，重新给智能体一份新的 Skill 即可。

---

## 5. 结果通知：两条路

**A. 长轮询（默认，最省事）**

```
GET /api/agent/job/12?wait=25
```

没有状态变化时请求会挂住，最多 25 秒后返回当前状态。智能体循环调用，直到
`status` 变成 `done` / `failed` / `cancelled`。好处是智能体不需要有公网地址。

**B. 回调（智能体有自己的公网地址时）**

提交时带 `notify_url`，任务一结束本机就 `POST`：

```json
{"event":"job.finished","job_id":12,"status":"done","total_pages":3,
 "message":"已提交 3 页到 HP LaserJet M1136","finished_at":"2026-11-29T23:41:02+0800"}
```

失败会重试 3 次（2s / 4s / 6s 退避），成功一次即停；`job.notified` 会记成 1。
回调接口请 3 秒内返回 2xx，并按 `job_id` 做幂等——重复投递是有可能的。

两条路可以同时用：回调用来「主动叫醒」，长轮询作为兜底。

---

## 6. 状态与失败

| status | 含义 | 智能体该做什么 |
| --- | --- | --- |
| `queued` | 排队中 | 继续等 |
| `converting` | 转 PDF 中 | 继续等（Office 首次 3–10 秒） |
| `printing` | 正在送打印机 | 继续等 |
| `done` | 已送达打印机 | 汇报成功 |
| `failed` | 失败 | 把 `message` 原文转告你，别自己编原因 |
| `cancelled` | 被取消（你在界面点了取消） | 告知已取消 |

常见 `message` 与处理：

| message | 原因 | 处理 |
| --- | --- | --- |
| 打印机「XXX」当前不可用 | 打印机被删/离线/改名 | 重连打印机，界面点「刷新」 |
| 未找到 LibreOffice，无法转换 Office 文档 | 没装转换引擎 | 装 LibreOffice；或先把文档另存为 PDF 再传 |
| 不支持的格式：.exe | 白名单拦截 | 换文件 |
| 文件超过 200MB 限制 | 太大 | 拆文件或压缩 |
| 打印机拒绝了打印任务 | 驱动/权限问题 | 在系统里打印测试页确认 |

---

## 7. 安装给智能体的三种方式

**① 下载 Skill 包（推荐）**

「AI 接入」→「下载 Skill 包」得到 `sxs-print-skill.zip`：

```
printer-remote-print/
  SKILL.md            ← 智能体读这个（地址和密钥已填好）
  reference.md        ← 接口细节
  scripts/sxs_print.py ← 不想写代码就直接跑这个
  安装说明.txt         ← 给不熟悉技能目录的人看
```

解压到智能体的 skills 目录即可。WorkBuddy / Claude 的技能目录一般是
`~/.claude/skills/` 或工作区的 `.workbuddy/skills/`。

**② 复制安装指令**

「复制安装指令」会把整份 `SKILL.md`（含真实地址与密钥）复制到剪贴板，
直接粘进任意聊天窗口，对话式智能体立刻就能用，适合临时场景。

**③ 让智能体自己去取**

```
GET {BASE_URL}skill/install.md?key={AGENT_KEY}
```

返回填好参数的完整说明书。已经知道密钥的智能体可以自助安装。

---

## 8. 命令行直连（不装技能也能测）

```bash
# 自检
curl -H "X-Agent-Key: sxs_xxx" http://192.168.3.77:8899/api/agent/info

# 打印一个文件并等结果
python skill/printer-remote-print/scripts/sxs_print.py \
  --url http://192.168.3.77:8899/ --key sxs_xxx \
  季度报告.docx --copies 2 --wait
```

`--wait` 会一直阻塞到打完，最后输出 JSON，退出码 0 表示成功。

---

## 9. 安全边界

- 密钥只能：查打印机、传文件、查自己提交的任务、读技能文档。
- 密钥不能：删除文件、改配置、操作别人的任务、访问电脑上的其他文件。
- 上传的文件限制在 `data/inbox/<日期>/`，扩展名走白名单，单文件 200MB。
- 服务只做「收文件 → 打印」，不提供目录浏览、不执行上传内容。
- 建议：公网暴露时务必走 https（反代或隧道自带），别用裸 http + 端口映射。

---

## 10. 排查顺序

1. **连不上** → 界面「服务在线」亮着吗？手机 4G 下能打开二维码地址吗？防火墙放行了吗？
2. **401** → 密钥对不对？被重置过吗？`X-Agent-Key` 拼写对吗（不是 `X-Token`）？
3. **上传成功但一直 converting** → 看日志区；多半是 LibreOffice 没装或文档加密。
4. **done 了但没出纸** → 打开「打印机队列」页看系统队列；确认选的是物理打印机而不是「打印到 PDF」。
5. **回调没到** → 智能体那边防火墙/HTTPS 证书；可先只依赖长轮询验证链路。

日志在 `data/app.log`，「AI 接入」→「自检」能快速确认本机这一侧是否健康。
