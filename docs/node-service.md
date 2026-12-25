# Node 服务部署

Node 是本机长期运行的控制平面。它应当使用拥有 Codex 或 OpenCode 登录态的本机用户运行，不能用 Hub 账号替代原生客户端登录。

## Linux

把 Node 配置放在 `~/.link/node/node.json`，在包含 Node wheel 的发布包目录执行：

```bash
./deploy/install-node.sh
systemctl --user status link-node.service
```

安装脚本创建用户级 systemd 服务，监听 `127.0.0.1:8787`，使用 `UMask=0077`，失败自动重启。需要覆盖配置目录时设置 `LINK_NODE_HOME`。

## Windows

在 PowerShell 中以管理员身份执行：

```powershell
.\deploy\install-node-windows.ps1
```

脚本会要求输入运行服务的 Windows 用户凭据。这个用户应当就是已经登录 Codex 或 OpenCode 的用户。服务只监听本机管理页面，配置目录默认是 `$HOME\.link\node`，可用 `-NodeHome` 覆盖。

## 更新

先停止服务，再安装新发布包。Node 会保留本机 `node.json`、证书、数据库和原生客户端配置。升级脚本不覆盖这些文件。正式发布流水线应在安装后执行健康检查和一次只读开发会话探测，再切换服务版本。
