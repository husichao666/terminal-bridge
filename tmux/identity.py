"""Per-binding Shell identity check and output framing for tmux."""
import re
import secrets
import time


def function_name(token):
    if not re.fullmatch("[0-9a-f]{24}", token):
        raise ValueError("绑定信息无效，请重新绑定")
    return "__tmbridge_" + token


def setup_line(token):
    # Keep SSH metadata in the original shell only. Never send an expected
    # identity to a later prompt or define the function during a probe.
    fn = function_name(token)
    script = r"""
    __FN__() {
        local tb_user tb_uid tb_host tb_pid tb_identity tb_cmd;
        if tb_user=$(command id -un) && tb_uid=$(command id -u) &&
           tb_host=$(command hostname) && [ -n "$tb_user" ] &&
           [ -n "$tb_uid" ] && [ -n "$tb_host" ]; then
            tb_pid="${BASHPID:-$$}:${ZSH_SUBSHELL:-0}";
            tb_identity="$tb_user@$tb_host $tb_uid $tb_pid";
            if [ "$#" = 0 ]; then
                TMB_SESSION=__TOKEN__;
                TMB_IDENTITY="$tb_identity";
                TMB_CONNECTION="${SSH_CONNECTION-}|${SSH_TTY-}|${SSH_CLIENT-}";
                builtin printf '\nTB_READY_%s %s\n' "$TMB_SESSION" "$tb_identity";
                return 0;
            fi;
            if [ "${TMB_SESSION-}" = __TOKEN__ ] &&
               [ "${TMB_IDENTITY-}" = "$tb_identity" ] &&
               [ "${TMB_CONNECTION-}" = "${SSH_CONNECTION-}|${SSH_TTY-}|${SSH_CLIENT-}" ]; then
                if [ "$#" = 1 ]; then
                    builtin printf '\nTB_OK_%s %s\n' "$1" "$tb_identity";
                    return 0;
                fi;
                if [ "$#" = 2 ]; then
                    tb_cmd=$2;
                    builtin printf '\nTB_BEGIN_%s\n' "$1";
                    ( set --; builtin eval "$tb_cmd" ) </dev/null;
                    builtin printf '\nTB_END_%s:%s\n' "$1" "$?";
                    return 0;
                fi;
            fi;
        fi;
        builtin printf '\nTB_DENIED_%s\n' "${1:-bind}";
        return 1;
    }; __FN__
    """
    return " " + " ".join(script.split()).replace("__FN__", fn).replace("__TOKEN__", token) + "\r"


def binding(sid, token, buf):
    pattern = r"(?m)^TB_READY_" + token + r" (\S+@\S+) ([0-9]+) ([0-9]+:[0-9]+)$"
    matches = re.findall(pattern, buf)
    if len(matches) == 1:
        host, uid, pid = matches[0]
        return dict(id=sid, token=token, host=host, uid=uid, pid=pid)


def wrap(entry, command, job):
    if not isinstance(command, str) or not command.strip() or any(ord(c)<32 or ord(c)==127 for c in command):
        raise ValueError("请提供非空的单行命令，不允许控制字符")
    # Quote even a bare word. Only the bound function evaluates the argument.
    quoted = "'" + command.replace("'", "'\\''") + "'"
    line = " " + function_name(entry["token"]) + " " + job + " " + quoted + "\r"
    if len(line.encode()) > 3500:
        raise ValueError("命令过长，请拆分")
    return line


DISCONNECTED = re.compile(
    r"(?im)^(?:Connection to .+ closed(?: by remote host)?\.?|"
    r"Connection (?:reset|closed) by .+|client_loop: send disconnect: .+|"
    r"Received disconnect from .+|packet_write_wait: .+|"
    r"Timeout, server .+ not responding\.?|Broken pipe)\s*$"
)


LOGIN_INPUT = re.compile(
    r"(?i)(?:password|passphrase(?: for [^\n]+)?|verification code|one.time password|"
    r"login|密码|验证码|请选择目标主机|请选择服务器|select (?:a )?(?:host|server))[:：]\s*$"
)


def check_prompt(buf, entry):
    # Only consider disconnects since this binding. Old scrollback may
    # contain earlier logouts unrelated to the present connection.
    anchor = "TB_READY_" + entry["token"] + " "
    if LOGIN_INPUT.search(buf.rstrip().split("\n")[-1]) or (
        anchor in buf and DISCONNECTED.search(buf.rsplit(anchor,1)[1])
    ):
        raise ValueError("窗口显示登录提示或断线信息，未发送探测或业务命令。请检查窗口。")


def probe(s, entry):
    identity = " ".join(entry[k] for k in ("host", "uid", "pid"))
    fn = function_name(entry["token"])
    nonce = secrets.token_hex(16)
    check_prompt(s.tail(60), entry)
    s.send(" " + fn + " " + nonce + "\r")
    ack = "TB_OK_" + nonce
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        time.sleep(.15)
        buf = s.tail(60)
        if re.search("(?m)^TB_DENIED_" + nonce + "$", buf):
            break
        seen = [line for line in buf.splitlines() if line.startswith(ack)]
        if seen:
            check_prompt(buf, entry)
            if seen == [ack + " " + identity] and not DISCONNECTED.search(buf.split(ack,1)[1]):
                return
            break
    raise ValueError("无法确认绑定的机器和用户，未发送业务命令。请检查连接，重登后重新绑定。")


def parse(buf, job):
    if re.search("(?m)^TB_DENIED_" + job + "$", buf):
        return dict(status="denied", reason="Shell 或主机已变化，请重新绑定")
    start = re.search("(?m)^TB_BEGIN_" + job + r"(?:\n|\Z)", buf)
    end = re.search(r"(?m)^TB_END_" + job + r":(\d+)$", buf)
    if start and not end and DISCONNECTED.search(buf[start.end():]):
        return dict(status="disconnected", reason="检测到连接中断，已停止向此窗口发送输入。请核实任务状态并重新绑定。")
    if not start and not end:
        return dict(status="unknown", reason="未看到标记，勿重发，请检查窗口")
    body = buf[start.end():end.start() if end else None] if start else ""
    result = dict(status="completed" if end else "running", output=body[-24000:].rstrip("\n"),
                  truncated=not start or len(body)>24000)
    if end:
        result["exit_code"] = int(end[1])
    return result


