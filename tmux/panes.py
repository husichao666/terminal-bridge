"""Own private tmux server. Address only the freshly verified pane ID."""
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / ".state"
ALIASES = ("dev-a", "dev-b")
FORMAT = ("#{session_name}|#{session_id}|#{window_id}|#{pane_id}|#{pid}|"
          "#{pane_pid}|#{pane_tty}|#{pane_dead}|#{pane_in_mode}|#{alternate_on}|"
          "#{synchronize-panes}|#{pane_input_off}")


def private():
    RUNTIME.mkdir(mode=0o700, exist_ok=True)
    st = RUNTIME.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("请检查 .state 的所有者和权限（700）")


def argv():
    private()
    local = ROOT / ".local/bin/tmux"
    binary = str(local) if local.is_file() else shutil.which("tmux")
    if not binary:
        raise ValueError("请在本机安装 tmux")
    return [binary, "-u", "-f", "/dev/null", "-S", str(RUNTIME / "tmux.sock")]


def tmux(*args):
    p = subprocess.run([*argv(), *args], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=4)
    if p.returncode:
        raise ValueError("tmux 会话不可用，请检查窗口和绑定。")
    return p.stdout.decode("utf-8").rstrip("\n")


def attach(alias):
    if alias not in ALIASES or os.environ.get("TMUX"):
        raise ValueError("请在普通本地终端中打开 dev-a 或 dev-b")
    cmd = argv() + ["new-session", "-A", "-s", alias]
    os.execv(cmd[0], cmd)


def inspect(alias):
    if alias not in ALIASES:
        raise ValueError("未知会话")
    lines = tmux("list-panes", "-a", "-F", FORMAT).splitlines()
    matches = [line.split("|") for line in lines if line.startswith(alias+"|")]
    if len(matches) != 1:
        raise ValueError(alias + " 应恰好有一个窗口和一个分屏，请检查会话")
    fields = matches[0]
    if len(fields) != 12 or not re.fullmatch(r"%[0-9]+", fields[3]):
        raise ValueError("无法确认 tmux 分屏")
    if any(flag not in ("0","off") for flag in fields[7:11]) or fields[11] not in ("","0","off"):
        raise ValueError("分屏处于复制、全屏程序、同步输入或不可用状态，停止操作")
    return fields[:7]


class Pane:
    def __init__(self, alias, expected=None):
        self.alias = alias
        self.identity = inspect(alias)
        if expected is not None and expected != self.identity:
            raise ValueError("tmux 会话或分屏已替换，请重新绑定")
        self.pane = self.identity[3]

    def verify(self):
        if inspect(self.alias) != self.identity:
            raise ValueError("tmux 会话发生变化，已停止")

    def send(self, text):
        self.verify()
        # Literal bytes: never let tmux interpret shell text as keys or separators.
        tmux("send-keys", "-t", self.pane, "-H", *(f"{x:02x}" for x in text.encode()))

    def tail(self, count):
        self.verify()
        raw = tmux("capture-pane", "-p", "-J", "-S", str(-count), "-t", self.pane)
        self.verify()
        return "\n".join(x.rstrip() for x in raw.rstrip("\n").split("\n")[-count:]).rstrip("\n")
