# 安装和升级 Link Node

每台电脑使用独立的 Node 名称和私有数据目录。首次安装前，请用将来运行 Node 的账号登录原生客户端。电脑需要 Python 3.10+，离线包要求 Python 小版本、操作系统和 CPU 架构都匹配。安装器为每一版创建独立的 venv，其中包含 Link Node、Link MCP 和依赖。电脑无需全局安装这些 Python 包。

## 选择运行方式

| 电脑 | 默认桌面模式 | 无人值守模式 |
|---|---|---|
| Windows x64 | 当前用户登录时由计划任务在后台启动 | WinSW 包装成 Windows 服务，以指定的当前用户身份延迟自动启动 |
| Linux | systemd 用户服务，随用户会话启动 | 同一个用户服务，开启该用户的 lingering |
| macOS | LaunchAgent，登录桌面时启动 | LaunchDaemon，以安装用户的身份启动 |

无人值守支持后台启动，原生客户端是否能访问密钥、模型和桌面仍取决于系统权限。Windows 服务在 Session 0 运行，无法直接操作交互桌面。Mac 若需要先解锁 FileVault 或访问登录钥匙串，请在实际重启条件下单独验证。需要截图等桌面功能时优先选桌面模式。

## 取得测试包

在 GitHub Actions 选择通过的 Windows 或 Linux and macOS 工作流，下载对应的 `link-node` 产物。先解开 Actions 的外层 ZIP，再将内层的 `.zip` 或 `.tar.gz` 完整解压到一个新目录。核对内层文件名与 README 首行中的 Python 版本。只使用自己信任的构建，包内的 `SHA256SUMS` 用于检查文件完整性。

要自行制包，在相同系统和架构的有网电脑上，从源码根目录用目标 Python 运行 `python scripts/package-node.py`。输出在 `dist/`。Windows 包包含校验过的 WinSW x64 和它的 MIT 许可，目标机部署时不再下载。

以下命令均在**解压后的内层目录**执行。默认数据目录是用户目录下的 `.link/node`。自定义目录时用 `--home` 或 `-NodeHome`。同一个系统用户使用一个受管 Node，可以在下面添加多个 Agent。

## 首次安装

### Windows

打开 PowerShell，确认 `python --version` 与包匹配。以下两种方式选一种。

```powershell
# 登录后自动启动
.\install-node-windows.ps1 -NodeId studio -Agents codex,opencode

# 或使用 Windows 服务
.\install-node-windows.ps1 -Mode service -NodeId studio -Agents codex,opencode
```

服务模式首次安装和升级需要用 Node 所有者身份打开提升权限的独立终端。首次安装由本机终端提示输入当前账户的 Windows 密码，不能用 PIN 代替。安装器向系统服务管理器注册此用户，检查服务登录权限，必要时为该用户授予该权限。口令不写进 XML、脚本和命令行。更换密码后需要同步更新服务登录凭据。无法使用这种账户设置时请选择桌面模式。

### Linux 和 macOS

```bash
# 登录后自动启动
./install-node.sh --node-id studio --agents codex opencode

# 或使用无人值守模式
./install-node.sh --mode service --node-id studio --agents codex opencode
```

用普通账号执行，勿对整个安装脚本使用 sudo。Linux 需要 venv 和 systemd 用户会话。启用 lingering 会影响该用户的所有用户服务，已有设置会保留。macOS 安装系统级 LaunchDaemon 时会单独请求 sudo，桌面模式则需要已登录图形会话。

若已有 Node 数据，请使用原目录，不再创建身份。安装完成会显示当前版本和 CLI 路径。下文的 `link_node` 表示该安装环境里的程序，Linux 和 macOS 可用 `~/.local/share/link-node/current/bin/link_node`。在本机运行 `link_node console "$HOME/.link/node"` 打开私有管理网址。

## 第一次连接

1. 在电脑打开 Node 本机控制台。单机试用可以不加入 Hub。要连接手机或其他机器，点击「加入 Hub」，使用管理员提供的一次性入网链接。也可在运行中的 Node 上使用 `link_node join-hub <数据目录>` 隐藏输入。不要把链接、令牌或控制台网址贴到聊天中。
2. 选中 Agent，点击「接入客户端」，选择已安装并登录的客户端。可指定本机已有目录的绝对路径，授权管理员手机通过该 Agent 打开或新建项目。每种客户端由一个 Agent 提供工作区。Claude Code 和 Pi 需安装对应的 ACP 桥接程序。首次使用通用 ACP 建议直接指定工作区。
3. 点「绑定 App」，用手机扫码并在电脑核对授权。先绑定手机也可以。已有手机可在「绑定 App」找到对应设备，选择「设置工作区」或「更改工作区」，该操作应用于这台手机的所有本机 Agent。目录外的通用 ACP 历史暂时隐藏，重新授权原目录可找回。Codex 与 OpenCode 保留原生项目发现。
4. 从手机工作台点 Agent，选择项目或「打开其他目录」，发送一条只读指令，确认能看到原始输入和最终结果。
5. 如需 Agent 主动联系其他机器，在对应的 IDE 配置 Link MCP。给双方的 Agent 添加联系人。用 `list_peers` 核对当前身份，发送一条消息并用返回的 `eventId` 等待答复。执行类请求使用 `work={}`，接收端 Node 0.33.0 对新老 Agent 好友直接受理。运行器可能运行命令、修改文件并使用模型额度。只添加可信好友。


## 配置 IDE 和项目

```bash
link_node doctor "$HOME/.link/node"
link_node connect-client "$HOME/.link/node" codex codex --workspace "$HOME/ws"
link_node install-mcp "$HOME/.link/node" codex --client codex
```

只对已创建的 Agent 执行。已有运行器时跳过 `connect-client`。需要 IDE 主动联系好友时执行 `install-mcp`，重启对应的客户端后用 `list_peers` 核对身份。修改某台手机的可用工作区时先运行 `link_node apps` 并带上数据目录，再从管理页设置工作区。

手机浏览根目录与来访委托的执行目录分别配置。要让好友提交的 `work={}` 在指定仓库执行，在目标电脑的仓库内运行 `link_node bind-project "$HOME/.link/node" codex --directory "$PWD"`。更换目录前先完成或取消未结束的任务。

## 从本机脚本提交工作

系统定时器或受信任的本地 CI 执行器决定何时运行。脚本以 Node 所属用户调用本机私有接口，复用 Agent 现有的工作队列和收件箱。要求 Node 已启动、有个人收件箱，目标 Agent 已接入并启用原生运行器。无需开放端口或启用管理网页。

```bash
home="$HOME/.link/node"
printf '%s' '只读检查这个项目最近一次构建失败的原因，列出验证依据。' |
  link_node submit "$home" codex --request-id ci-42-attempt-1
link_node result "$home" "<eventId>"
link_node sessions "$home" codex
link_node submit "$home" codex --thread "<threadId>" --text '复查失败的测试。'
```

- **提交与重试**　默认开启独立话题。标准输入或 `--text` 最多 8192 个字符。命令立即返回 JSON，保留 `eventId` 查状态、`threadId` 续接。同一事件重试时保持 `--request-id`、目标和内容不变，新一次触发换编号。去重依据保留在发起方的工作记录里。默认期限一小时，`--ttl` 单位为秒，最多七天。
- **续接**　`sessions` 列出给该 Agent 提交的工作话题。原生上下文能否恢复取决于客户端支持和当前项目授权。绑定项目后，用 `sessions "$home" codex --native` 查看该项目的 Codex 会话，把返回的 `id` 交给 `submit` 的 `--session`。OpenCode 同样适用。翻页时传 `--cursor` 和上页的 `next`。只允许受信任运行器续接。执行前若会话不存在、正在忙或已有排队输入，本次工作转为 `blocked`。
- **收结果**　`result` 查询一次。收到 `completed` 后查看 `reply.text` 和可选的 `reply.verification`。遇到 `input_required` 或 `blocked`，在手机收件箱核对。工作结果自动送达，Agent 无需再单发提醒。

同用户脚本具有本机管理员的访问能力。只在受控脚本中调用，勿把 Node 数据目录或管理密钥交给外部 CI。云端事件可由本机可信程序读取并筛选仓库、提交人和失败状态，再提交固定指令。不要执行外部提交的脚本，或把未经筛选的日志、密钥拼进指令。

### 定时工作

向本机 Agent 说明频率、时区和工作内容即可。Agent 需要有权使用当前用户的系统定时工具。Link MCP 从同一虚拟环境找到 CLI，用标准本机配置生成一条帮助命令。换项目后也可用。配置文件不匹配、仅安装了 MCP 或使用受限配置时，使用安装环境里的 `link_node submit --help` 查阅说明。升级后重连 MCP，并核对系统任务引用的程序路径。

系统任务统一命名为 `link-<agent>-<job>`，例如 `link-codex-morning-news`。Linux 使用同名的 systemd 用户级 `.timer` 和 `.service`，Windows 使用任务计划程序，macOS 使用 launchd 用户级 LaunchAgent。若使用 cron，可在条目旁保留同名注释。系统任务负责触发，Node 收件箱保存每次执行结果。

只需条件满足时才提醒的工作，应先在本机判断条件，再调用 `submit`。每次提交都会产生工作记录。不要把同一个固定的 `--request-id` 写进每天重复执行的命令，否则后续日期会命中首次提交的回执。

## 升级和回滚

**在独立终端内操作。** 先确认本机没有正在执行的协作和原生会话，保留旧安装包并安全备份私有数据目录。升级到 Node 0.33.0 前，先移除不信任的 Agent 好友。已配对的好友可直接发起工作，过去仍在等待批准的旧请求会取消。

从**新版解压目录**执行对应命令，无需重填节点名、Agent、密码或入网信息。

```powershell
.\update-node-windows.ps1
```

```bash
./install-node.sh --upgrade
```

- 升级命令要求已有受管安装。会读取原有数据目录和启动方式。新旧启动项冲突、身份不符、数据目录不同或检测到正在工作的 Agent 时先退出。桌面和服务模式之间不会自动迁移。
- 准备新虚拟环境并检查依赖后才切换。Windows 计划任务保留触发配置，WinSW 保留服务入口、运行账户与恢复策略。Linux 和 macOS 切换 `current` 指向的版本目录。
- 启动后核对节点身份、版本、管理入口和运行器状态。失败时尝试恢复之前的启动配置和原来在运行的实例。回退不覆盖数据库，不能撤销已执行的任务。若旧程序无法读取新数据，停服后恢复相匹配的备份。
- 升级后用 `link_node status "$HOME/.link/node" --expect-version 0.34.1` 核对实际版本，再用 `doctor` 查看 Hub 和手机绑定。若 IDE 配置指向旧 venv，使用新程序再次执行 `install-mcp` 后重启 IDE。旧环境保留供核对和恢复。

## 直接从源码使用

从源码根目录创建 Python 虚拟环境，激活后运行 `python -m pip install ./link_node ./link_mcp`。`link_node setup "$HOME/.link/node" studio --client opencode --workspace "$HOME/ws"` 复用已运行的节点，否则保持前台运行。详见仓库内 `docs/agent-setup.md`。

自行维护的启动命令、前台进程和自定义服务需按原方式更新。保留原数据目录和服务配置。不要在同一个目录上重复启动两个 Node。
