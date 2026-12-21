# Terminal Bridge

一个项目，两种终端接入方式。两套实现可独立使用，各自保存绑定、任务和锁，没有共享运行依赖。

| 选用场景 | 本地命令 | Codex MCP 服务 |
|---|---|---|
| 已经在 iTerm2 手动登录两个窗口 | `./tbridge iterm2 bind` | `terminal_bridge` |
| 任意支持本地 Shell 的终端，先启动 tmux 再登录 | `./tbridge tmux bind` | `terminal_tmux` |

以下命令在本地目录 `~/code/tmux-bridge` 执行。首次迁移后完全退出并重开 Codex。两套服务可以同时启用。请在请求中说明使用哪个服务。同名的 dev-a 和 dev-b 在两个后端中各自独立。不要将同一个终端同时绑定给两套服务。

## 使用已登录的 iTerm2

1. 在 iTerm2 → Settings → General → Magic 打开 Enable Python API，保留默认自动化授权。
2. 手动登录两个目标机，跳板机选机和密码输入由你完成。确认最终主机及用户正确、两个窗口都在空闲 Bash/Zsh 且没有未提交的输入。
3. 在另一个本地窗口执行 `./tbridge iterm2 bind` 或双击 `iterm2/绑定窗口.command`。选择窗口并核对主机和用户，输入 yes。
4. 在 Codex 中说「使用 terminal_bridge 在 dev-a 和 dev-b 执行 hostname」。可用 `./tbridge iterm2 status` 查看本地记录，`./tbridge iterm2 unbind` 撤销授权。

详见 [iTerm2 说明](iterm2/README.md)。

## 使用 tmux

在两个本地窗口中分别执行 `~/code/tmux-bridge/tbridge tmux dev-a` 和 `~/code/tmux-bridge/tbridge tmux dev-b`，再手动登录，最后在第三个本地窗口执行 `./tbridge tmux bind`。可指定「使用 terminal_tmux 在 dev-a 和 dev-b 执行 hostname」。状态和解绑分别为 `./tbridge tmux status` 与 `./tbridge tmux unbind`。

原来的 `./tbridge dev-a`、`./tbridge dev-b`、`./tbridge bind` 等简写与根目录的 .command 文件保留，仍然只操作 tmux。详见 [tmux 说明](tmux/README.md)。

## 防误操作

两边都不设固定授权期限，执行前会核对绑定会话、主机名、用户名、UID、Shell 和可用的 SSH 环境信息。目录、分支变化不影响使用。status 只读本地记录。断线后请人工确认原任务状态并重新绑定。探测会写入终端，不能保证识别所有特殊界面。不要在密码框、交互菜单或编辑器中使用。解绑不终止已发出的命令。命令输出可能进入云端，使用前确认符合公司规定。

## 维护

- `tbridge` 只负责选择后端。tmux 的源码和测试在 `tmux/`，运行文件在 `tmux/.local/` 和 `tmux/.state/`。iTerm2 的源码、测试、依赖和绑定在 `iterm2/`。私有状态和依赖目录不进入 Git。
- 在本机运行 `./tbridge test` 验证两套实现，也可分别运行 `./tbridge iterm2 test`、`./tbridge tmux test`。测试使用本地 Shell、模拟的 iTerm2 会话和临时的独立 tmux 服务，不访问开发机。
- 迁移到另一台 Mac 时，可只安装使用的后端。tmux 需要系统 tmux 或放在 `tmux/.local/bin/tmux` 的可执行文件。iTerm2 用下方命令安装依赖。两套服务可以分别注册或移除。

```sh
cd ~/code/tmux-bridge
python3 -m venv iterm2/.venv
iterm2/.venv/bin/python -m pip install -r iterm2/requirements.txt
codex mcp add terminal_bridge -- "$PWD/tbridge" iterm2 serve
codex mcp add terminal_tmux -- "$PWD/tbridge" tmux serve
```
