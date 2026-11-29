## 打印机管理器 v1.1.0

本机打印队列管理 + 局域网远程打印网关，本版新增 **AI 远程打印**。

手机扫码上传，或让智能体直接把文件传过来，打印完成后自动通知。

### 下载哪个

| 系统 | 文件 | 用法 |
| --- | --- | --- |
| Windows 10 / 11 | `PrinterManager-windows-x64.exe` | 双击运行，免安装（便携，数据在 exe 同级 `data`） |
| macOS（Apple Silicon） | `PrinterManager-macos-arm64.dmg` | 拖进「应用程序」；首次打开需右键 → 打开 |
| Linux (Debian / Ubuntu) | `printer-manager_*_amd64.deb` | `sudo apt install ./printer-manager_*.deb` |
| Linux（免安装） | `printer-manager` | `chmod +x` 后直接运行 |

### 本版新增：AI 远程打印

- **AI 密钥**：`sxs_` 开头，和网页口令分开，可随时重置
- **技能包**：一键下载 zip（含 `SKILL.md`、`reference.md`、`scripts/sxs_print.py`，地址与密钥已填好），或复制安装指令贴进任意聊天窗口
- **完成通知**：智能体可长轮询 `/api/agent/job/<id>?wait=25`，也可提交时给 `notify_url`，打完本机主动回调（失败重试 3 次）
- **双地址**：有公网域名/内网穿透就填进去，二维码、Skill、回调全部换成它；留空则用局域网地址

接口一览：`/api/agent/info`、`/print`、`/job/<id>`、`/jobs`，技能文档同时可通过 `/skill/SKILL.md`、`/skill/package.zip` 直接下发。

### 使用要点

- 点「启动服务」，手机连同一 Wi-Fi 扫码即可上传打印
- Word / Excel / PPT 转换需要本机装有 LibreOffice（macOS：`brew install --cask libreoffice`；Linux：`sudo apt install libreoffice`）
- 首次运行需在防火墙放行服务端口（默认 8899）

> 附件名用英文是 GitHub 的限制（非 ASCII 会被改写成 default.*），下载后可以随意改名。

### 注意

- macOS 包未做代码签名，首次打开请右键 → 打开，或执行
  `xattr -dr com.apple.quarantine "/Applications/打印机管理器.app"`
- 各平台包由对应系统的原生 runner 构建（PyInstaller 不支持交叉编译）
- 详细说明见包内 `使用说明.txt`，AI 接入流程见 `docs/ai-integration.md`
