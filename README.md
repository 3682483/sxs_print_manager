<div align="center">

# 打印机管理器 · SXS Print Manager

**把一台普通电脑变成打印服务器，顺便让 AI 也能打印。**

Windows · macOS · Linux ｜ 单文件运行，无需安装 Python ｜ 免费开源

[功能](#功能) · [下载安装](#下载与安装) · [让智能体帮你打印](#让智能体帮你打印) · [自己构建](#自己构建) · [关于我们](#关于-sxs-工作室)

</div>

![主界面](docs/images/main.png)

---

## 为什么做这个

打印这件事，在 2026 年依然是很多人的日常麻烦：

- 店里那台用了八年的激光打印机只有 USB，老板想用手机把报价单打出来；
- 学校机房、社区服务点、小诊所，一台电脑连着一台打印机，谁想打印都得跑过去插 U 盘；
- 买一台「网络打印服务器」要几百块，配起来还要看说明书；
- 把合同传到某个云打印小程序，谁也不知道文件在别人服务器上留了多久。

我们做的事很简单：**在这台已经连着打印机的电脑上跑一个小程序**，它就把这台电脑变成了打印网关——
同一个 Wi-Fi 里的手机扫码就能传文件打印，办公室外的同事拿到链接和口令也能用。
文件不出局域网，转换和打印都在这台机器上完成。

而 2026 年的新问题是：**AI 已经会写文档了，但它没法把文档打到纸上。**
所以我们又加了一层「AI 接入」：给智能体一个密钥和一份技能说明书，它就能自己把文件传过来打印，
打完还能收到结果通知，再回头告诉你「已经打好了，共 3 页」。

## 功能

**本机打印管理**
- 任务表：文件名、来源（本机 / 远程 / 智能体）、目标打印机、份数、页数、状态、实时进度
- 右键取消 / 重新打印 / 打开源文件；拖拽文件直接入队
- 系统打印队列：暂停、继续、取消作业、清空队列（Windows `EnumJobs` / CUPS `lpq`）
- 支持份数、页码范围（`1-3,5`）、适应纸张、打印测试页

**远程接收**
- 内嵌 HTTP 服务，手机/平板/电脑浏览器打开即用，界面适配手机
- 二维码里已带口令，扫码就能传，不用手输
- 口令鉴权、格式白名单、单文件 200MB 上限
- 上传的文件按日期存在本机 `inbox` 里，不外传

**格式兼容**
- 直接支持：PDF、TXT、图片（PNG / JPG / BMP / GIF / WEBP / TIF）
- 需转换：Word / Excel / PPT / RTF / ODT / CSV / HTML
- 转换优先用本机 LibreOffice（常驻预热，常见文档 3 秒左右），Windows 上还会退回 MS Office / WPS 的 COM 接口

**AI 接入**
- 独立于网页口令的 **AI 密钥**，可随时重置
- 一键下载 Skill 包 / 复制安装指令，任何支持 Skill 的智能体都能装
- 打印完成主动回调（`notify_url`）或长轮询（`?wait=25`），智能体不必傻等
- 支持「本地地址」与「公网地址」双地址：配了内网穿透或域名就用外网，没配就自动用局域网

## 下载与安装

到 [Releases](../../releases) 下载对应平台的包：

| 系统 | 文件 | 用法 |
| --- | --- | --- |
| Windows 10 / 11 | `PrinterManager-windows-x64.exe` | 双击运行，免安装（便携，数据在 exe 同级 `data`） |
| macOS（Apple Silicon） | `PrinterManager-macos-arm64.dmg` | 拖进「应用程序」；首次打开需右键 → 打开 |
| Linux (Debian / Ubuntu) | `printer-manager_*.deb` | `sudo apt install ./printer-manager_*.deb` |
| Linux（免安装） | `printer-manager` | `chmod +x` 后直接运行 |

> 附件用英文名是 GitHub 的限制：非 ASCII 文件名会被改写成 `default.*`，下载后可以随意改名。
> `README-zh.txt` 就是完整使用说明。

> 各平台包由对应系统的原生 runner 构建（PyInstaller 不支持交叉编译），Windows 上的 exe 无法在 macOS 直接运行。

启动后点「启动服务」，左边会显示访问地址、口令和二维码；手机连同一个 Wi-Fi 扫码即可。

## 三种用法

**1. 本机打印** — 拖文件进窗口，或用「＋ 添加文件」。

**2. 手机 / 其他电脑** — 扫码打开上传页 → 选打印机 → 选文件 → 开始打印。

**3. 智能体** — 见下一节。

## 让智能体帮你打印

![AI 接入](docs/images/ai-tab.png)

1. 打开「AI 接入」页，看到 **AI 密钥**（`sxs_` 开头）。
2. 有两种交给智能体的方式：
   - **下载 Skill 包**：得到一个 zip，里面 `SKILL.md` / `reference.md` / `scripts/sxs_print.py` 都已填好地址和密钥，解压到智能体的技能目录；
   - **复制安装指令**：把整份说明书直接粘进对话，任何聊天机器人都能用。
3. 之后你对智能体说「把这份季度报告打出来」，它会：
   - `GET /api/agent/info` 自检，拿到可用打印机；
   - `POST /api/agent/print` 上传文件（Word / PDF 都行，服务端负责转换）；
   - 轮询 `GET /api/agent/job/<id>?wait=25`，或者由本机在打完时 `POST` 回调它；
   - 回头告诉你「已发送到 HP LaserJet M1136，共 3 页」。

完整的交互流程、接口字段、地址选择与排错，见 **[docs/ai-integration.md](docs/ai-integration.md)**。

**关于两个地址**：默认用局域网地址（如 `http://192.168.3.77:8899/`）。
如果你有公网域名或内网穿透（frp、Cloudflare Tunnel、花生壳等），把它填进「① 连接信息」的输入框并保存，
二维码、Skill 包、回调地址会全部换成它——智能体在外面也能用。留空就还是局域网。

## 技术实现

同一套界面，打印底层按平台分派：

| 平台 | 后端 | 做法 |
| --- | --- | --- |
| Windows | `win32print` + GDI | PDF 按 300dpi 渲染成位图，`StretchBlt` 输出到打印 DC，兼容所有驱动 |
| macOS / Linux | CUPS | `lp` 直接投递 PDF（原生格式），`page-ranges` / `-n` 控制页数与份数 |

共同部分：所有格式先统一转 PDF → 任务进队列线程 → 逐页输出 → 状态机写 SQLite → 通知订阅方。

选择理由与踩过的坑（LibreOffice 绝对路径、中文字体子集化、`LC_ALL=C` 防翻译等）都写在 [打包说明.txt](打包说明.txt)。

## 自己构建

```bash
# Windows
python build.py                 # → build_out/打印机管理器.exe

# macOS
./build_mac.sh                  # → dist/打印机管理器.dmg

# Linux
./build_linux.sh                # → dist/printer-manager + .deb
```

或者直接用云端：[.github/workflows/build.yml](.github/workflows/build.yml) 三个平台并行构建，
打一个 `v*` 标签就会自动跑完并把产物发到 Releases。

## 目录结构

```
app/
  config.py              配置、路径、支持格式
  core/
    backend.py           打印后端分派（Windows / CUPS）
    win_backend.py       Windows 后端
    printers.py          win32print：枚举、队列、作业控制
    render.py            GDI 打印
    cups.py              CUPS：lpstat/lpq 解析、lp 投递
    convert.py           统一转 PDF（LibreOffice 预热 / Office COM / PyMuPDF）
    engine.py            任务队列与状态机、回调通知
    server.py            HTTP 服务（网页上传 + 智能体接口 + 技能下发）
    skill_doc.py         技能包读取与渲染
    web_page.py          手机端上传页
  ui/                    PySide6 界面
skill/printer-remote-print/   SKILL.md、reference.md、scripts/sxs_print.py
docs/ai-integration.md       智能体接入流程详解
```

## 关于 SXS 工作室

我们是几个人凑在一起写小工具的工作室，做一些「本来该有但没人做」的软件。
这个项目按三个原则做：

**公益** — 免费、无广告、不收集数据。用旧电脑 + 旧打印机就能搭起来，不需要额外买硬件；
小店、学校、社区、公益组织拿去用就好，不用打招呼，也不用付费。

**专业** — 打印链路不将就：Windows 走 GDI 兼容所有驱动，macOS/Linux 走 CUPS 保留矢量质量；
格式转换、队列状态、回调重试、崩溃日志都做了该做的事；三个平台各自构建、各自验证。

**分享** — 源码全部公开，采用 MIT 许可，可自由使用、修改、商用；
踩过的坑写在文档里，不藏私。如果你改了更好的实现，欢迎提 PR。

| | |
| --- | --- |
| 联系邮箱 | 3682483@qq.com |
| 问题反馈 | [Issues](../../issues) |
| 打赏支持 | 见程序内「关于」 |

> 如果你用它解决了实际问题，欢迎在 Issues 里说一声——那是我们继续维护的动力。

## 许可

[MIT](LICENSE) © SXS工作室
