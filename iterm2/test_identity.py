import asyncio
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock

import bridge as b


TOKEN="d"*24
JOB="abcd1234"
ENTRY=dict(id="one",token=TOKEN,host="user@dev",uid="1000",pid="101:0")


class ShellIdentity(unittest.TestCase):
    def shell(self, script):
        for sh in ["/bin/bash","/bin/zsh"]:
            with self.subTest(shell=sh):
                proc=subprocess.run([sh,"-c",script],capture_output=True,text=True,timeout=5)
                yield proc.stdout

    def test_bind_probe_and_reuse(self):
        fn=b.function_name(TOKEN)
        src=b.setup_line(TOKEN).strip()+"\n"+fn+" abc\n"
        src+=b.wrap(ENTRY,"cd / && printf normal",JOB).strip()+"\n"
        src+=fn+" def\n"+b.wrap(ENTRY,"printf another", "bb22").strip()
        for out in self.shell(src):
            info=b.binding("one",TOKEN,out)
            self.assertEqual(info["uid"],str(os.geteuid()))
            for nonce in ("abc","def"):
                self.assertIn("TB_OK_"+nonce+" "+" ".join(info[k] for k in ("host","uid","pid")),out)
            self.assertEqual(b.parse(out,JOB)["output"],"normal")
            self.assertEqual(b.parse(out,"bb22")["output"],"another")

    def test_identity_changes_in_gap(self):
        for change in ("unset TB_SESSION","TB_CONNECTION=changed","SSH_TTY=/dev/changed",
                       "SSH_CONNECTION=different","SSH_CLIENT=other",
                       "TB_IDENTITY=other","TB_IDENTITY=\"wrong@${TB_IDENTITY#*@}\"",
                       "TB_IDENTITY=\"${TB_IDENTITY%%@*}@wrong ${TB_IDENTITY#* }\"",
                       "TB_IDENTITY=\"${TB_IDENTITY%% *} 987654 ${TB_IDENTITY##* }\"",
                       "TB_IDENTITY=\"${TB_IDENTITY% *} 0:0\"","PATH=/nonexistent"):
            with self.subTest(change=change):
                src=b.setup_line(TOKEN).strip()+"\n"+b.function_name(TOKEN)+" before\n"+change+"\n"
                src+=b.wrap(ENTRY,"printf BUSINESS",JOB).strip()
                for out in self.shell(src):
                    self.assertIn("TB_OK_before",out)
                    self.assertEqual(b.parse(out,JOB)["status"],"denied")
                    self.assertNotIn("BUSINESS",out)

    def test_new_shell_cannot_run_payload(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"effect"
            cmd="printf '%s' \"$(touch "+str(path)+")\"; printf BUSINESS"
            for out in self.shell(b.wrap(ENTRY,cmd,JOB).strip()):
                self.assertNotIn("BUSINESS",out)
                self.assertFalse(path.exists())

    def test_no_old_ready(self):
        self.assertIsNone(b.binding("one",TOKEN,"TB_READY_old user@dev 501 100:0"))

    def test_disconnect_after_start(self):
        for line in ("Connection to dev closed.","client_loop: send disconnect: Broken pipe",
                     "Connection reset by 10.0.0.1 port 22"):
            self.assertEqual(b.parse("TB_BEGIN_"+JOB+"\n"+line+"\njump>",JOB)["status"],"disconnected")


class BeforeSend(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=SimpleNamespace(session_id="one",async_send_text=AsyncMock())
        api=SimpleNamespace(get_session_by_id=lambda *a,**kw:self.s)
        pt=patch.multiple(b,STATE=Path(tmp.name)/"state",connect=AsyncMock(return_value=api),
                          tail=AsyncMock(side_effect=self.screen))
        pt.start()
        self.addCleanup(pt.stop)
        pause=patch.object(asyncio,"sleep",new_callable=AsyncMock)
        pause.start()
        self.addCleanup(pause.stop)
        self.response="TB_OK_{nonce} user@dev 1000 101:0"
        b.save({"dev-a":ENTRY})
        self.args=dict(session="dev-a",command="printf BUSINESS",timeout=0)

    async def screen(self,*args):
        calls=self.s.async_send_text.await_args_list
        if len(calls)%2==0 and len(args)>1:
            return "user@dev $"
        nonce=calls[-1].args[0].split()[1]
        if len(calls)%2==0:
            return f"TB_BEGIN_{nonce}\nBUSINESS\nTB_END_{nonce}:0"
        return self.response.format(nonce=nonce)

    async def run_cmd(self):
        return await b.operate("execute_command",self.args)

    async def reject(self,response):
        self.response=response
        with self.assertRaises(ValueError):
            await self.run_cmd()
        self.s.async_send_text.assert_awaited_once()
        self.assertNotIn("BUSINESS",self.s.async_send_text.await_args.args[0])
        self.assertNotIn("job",b.load()["dev-a"])

    async def test_jump_host(self):
        await self.reject("TB_OK_{nonce} user@jump 1000 101:0")

    async def test_wrong_user(self):
        await self.reject("TB_OK_{nonce} root@dev 1000 101:0")

    async def test_wrong_uid(self):
        await self.reject("TB_OK_{nonce} user@dev 0 101:0")

    async def test_shell_replaced(self):
        await self.reject("TB_OK_{nonce} user@dev 1000 102:0")

    async def test_stale_ack(self):
        await self.reject("TB_OK_old user@dev 1000 101:0")

    async def test_echo_only(self):
        await self.reject("__tb_"+TOKEN+" {nonce}")

    async def test_password_after_probe(self):
        await self.reject("Password:")

    async def test_visible_login_before_probe(self):
        b.tail.side_effect=None
        for prompt in ("user@jump's password: ","Verification code:","密码：","请选择服务器："):
            b.tail.return_value=prompt
            with self.assertRaises(ValueError):
                await self.run_cmd()
        self.s.async_send_text.assert_not_awaited()

    async def test_visible_logout_before_probe(self):
        b.tail.side_effect=None
        b.tail.return_value="TB_READY_"+TOKEN+" user@dev 1000 101:0\nConnection to dev closed.\njump> "
        with self.assertRaises(ValueError):
            await self.run_cmd()
        self.s.async_send_text.assert_not_awaited()

    async def test_disconnect_after_probe(self):
        await self.reject(self.response+"\nConnection to dev closed.\njump>")

    async def test_denied(self):
        await self.reject("TB_DENIED_{nonce}")

    async def test_ambiguous(self):
        await self.reject(self.response+"\n"+self.response)

    async def test_timeout(self):
        await self.reject("")

    async def test_changed_window(self):
        self.s.session_id="other"
        with self.assertRaises(ValueError):
            await self.run_cmd()
        self.s.async_send_text.assert_not_awaited()

    async def test_read_error(self):
        b.tail.side_effect=["dev $",OSError()]
        with self.assertRaises(OSError):
            await self.run_cmd()
        self.s.async_send_text.assert_awaited_once()

    async def test_success_twice_fresh_probe(self):
        for _ in range(2):
            self.assertEqual((await self.run_cmd())["output"],"BUSINESS")
        calls=self.s.async_send_text.await_args_list
        self.assertEqual(len(calls),4)
        self.assertNotEqual(calls[0].args,calls[2].args)
        self.assertTrue(all(c.kwargs["suppress_broadcast"] for c in calls))

    async def test_disconnect_does_not_send_ctrl_c(self):
        b.save({"dev-a":dict(ENTRY,job=JOB)})
        b.tail.side_effect=None
        b.tail.return_value=f"TB_BEGIN_{JOB}\nConnection to dev closed.\njump>"
        result=await b.operate("interrupt",dict(session="dev-a"))
        self.assertEqual(result["status"],"disconnected")
        self.s.async_send_text.assert_not_awaited()
