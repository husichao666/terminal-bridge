# tmux-bridge

独立的 Codex MCP 服务名为 `terminal_tmux`。在支持本地 Shell 的终端里创建两个专用 tmux 会话，手动登录开发机，复用同一个窗口执行命令。无需给终端开启自动化权限，无需远程安装或连接外网。项目代码、tmux 服务、绑定状态及测试均独立于 iTerm2 版。现有普通 SSH 窗口不能直接接管，请先打开 tmux 再登录。

## 首次使用

1. 在两个本地窗口分别运行以下两条命令，或在 Finder 里双击 dev-a.command 和 dev-b.command。使用项目的启动器才能连到专用 tmux 服务。

   ```sh
   ~/code/tmux-bridge/tbridge dev-a
   ~/code/tmux-bridge/tbridge dev-b
   ```

2. 照常 SSH 登录。跳板机选机、密码和验证码由你完成。核对两个最终主机，确保 Bash 或 Zsh 输入行为空、没有运行中的程序。每个会话保留一个窗口和一个分屏。
3. 双击“绑定窗口.command”，或在第三个**本地**终端运行 `~/code/tmux-bridge/tbridge bind`。按回车检查，核对输出的用户名、主机名和 UID 后输入 yes。只想绑定一台可运行 `~/code/tmux-bridge/tbridge bind dev-a`。
4. 重新打开 Codex，指定「使用 terminal_tmux，在 dev-a 和 dev-b 分别执行 hostname 和 pwd」。两个项目的工具名称相同，请用服务名区分。
5. 暂时离开可按 Ctrl+B，松开后按 D 分离。用相同启动命令重新接入。关闭界面不会自动撤销授权。离开工作环境前请运行 `~/code/tmux-bridge/tbridge unbind` 或双击“解除绑定.command”。这只撤销后续 MCP 访问，不会杀掉已有任务或断开 SSH。
6. `tbridge status` 查看本地记录。断线重登后可用 `tbridge bind dev-b` 只重新绑定 B。日常命令不用反复授权，没有固定到期时间。

## 防误操作和边界

- 本地使用项目的 `tmux/.state/tmux.sock` 和专用 tmux 进程，不读取个人 tmux 配置。绑定保存服务及 pane 进程、TTY、会话、窗口和分屏 ID。拒绝同名重建、多个分屏、同步输入、复制模式和备用屏幕。
- 每次执行先探测原 Shell，核对随机响应、主机名、用户名、UID、进程标记和可用的 SSH 环境变量。执行时由绑定的临时 Shell 函数再次核验。验证失败不会自动重试。首次绑定错误、主机伪造、特殊交互菜单和探测后的瞬间掉线无法完全防范。请不要同时输入，不要在密码框、编辑器或交互程序中调用。只允许受信任的本地账户访问项目及 .state。
- 通过 execute_command 执行任意非交互式单行命令，封装后最多 3500 字节。子 Shell 不保留工作目录变化，使用 cd /path && make。无命令白名单。等待超时只返回状态，可继续 wait_for_output。unknown 或 disconnected 时人工检查原窗口，勿重发。interrupt 基于任务标记发送 Ctrl+C，read_output 读取屏幕历史，二者无法在运行期间独立核验远端身份。长输出可能截断。
- Codex 全局注册的工具可能由其他对话调用，输出可能进入云端。务必遵守公司内网数据规则，避免传递凭据和敏感日志。解绑前先核实正在执行的任务。
- 维护入口为 server.py、identity.py 和 panes.py。要求 Python 3.9+，只用标准库。本机已放置私有的 Apple Silicon tmux 3.5a（含静态 libevent 2.1.12），位于 tmux/.local/bin，未写入系统 PATH。源码仓库忽略本机二进制和 .state。迁移后可安装系统 tmux，并重新执行以下注册命令。第三方许可见 licenses/。

   ```sh
   cd ~/code/tmux-bridge
   codex mcp add terminal_tmux -- "$PWD/tbridge" serve
   ./tbridge tmux test
   ```

测试在临时目录使用独立 tmux 套接字和本地 Bash、Zsh，不访问已绑定的开发机。卸载 MCP 注册可用 `codex mcp remove terminal_tmux`。
