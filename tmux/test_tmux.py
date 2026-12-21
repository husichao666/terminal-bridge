"""Private, temporary tmux server and local Bash/Zsh. No SSH or user sessions."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import identity as ident
import panes
import server


class Guard(unittest.TestCase):
    entry=dict(id=["one"],host="me@dev",token="a"*24,uid="501",pid="123:0")

    def test_bad_input(self):
        for text in ("","\r","clear\n","a\x03b","a"*4000):
            with self.assertRaises(ValueError):
                ident.wrap(self.entry,text,"abc")

    def test_ambiguous_pane(self):
        with patch.object(panes,"tmux",return_value="dev-a|$0\ndev-a|$1"):
            with self.assertRaises(ValueError):
                panes.inspect("dev-a")

    def test_disabled_states(self):
        for index in range(7,12):
            row="dev-a|$0|@0|%0|100|101|tty|0|0|0|off|0".split("|")
            row[index]="1"
            with patch.object(panes,"tmux",return_value="|".join(row)):
                with self.assertRaises(ValueError):
                    panes.inspect("dev-a")

    def test_identity_mismatch(self):
        class Fake:
            def __init__(self,body):
                self.sent=[]
                self.body=body
            def send(self,text):
                self.sent.append(text)
            def tail(self,n):
                return "dev $" if not self.sent else "TB_OK_"+self.sent[0].split()[1]+" "+self.body
        for response in ("me@jump 501 123:0","root@dev 501 123:0","me@dev 0 123:0",
                         "me@dev 501 124:0","me@dev 501 123:0\nConnection to dev closed."):
            fake=Fake(response)
            with self.assertRaises(ValueError):
                ident.probe(fake,self.entry)
            self.assertEqual(len(fake.sent),1)

    def test_password(self):
        with self.assertRaises(ValueError):
            ident.check_prompt("Password: ",self.entry)

    def test_closed_during_job(self):
        msg=ident.parse("TB_BEGIN_123\nConnection to dev closed.\njump>", "123")
        self.assertEqual(msg["status"],"disconnected")

    def test_wrong_alias(self):
        with self.assertRaises(ValueError):
            server.dispatch("tools/call",dict(name="execute_command",arguments=dict(session="other",command="true")))

    def test_silent_command(self):
        self.assertEqual(ident.parse("TB_BEGIN_abc","abc")["status"],"running")

    def test_unknown_job(self):
        self.assertEqual(ident.parse("anything","12")["status"],"unknown")


class Live(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for name in ("panes.py","identity.py","server.py"):
            shutil.copy(panes.ROOT/name,self.root)
        binary=panes.argv()[0]
        (self.root/".local/bin").mkdir(parents=True)
        (self.root/".local/bin/tmux").symlink_to(binary)
        for obj,k,v in [(panes,"RUNTIME",self.root/".state"),(server,"RUNTIME",self.root/".state"),
                        (server,"STATE",self.root/".state/sessions.json")]:
            pt=patch.object(obj,k,v)
            pt.start()
            self.addCleanup(pt.stop)
        self.addCleanup(self.shutdown)
        self.start("dev-a","/bin/bash","--noprofile","--norc","-i")
        self.start("dev-b","/bin/zsh","-f","-i")
        time.sleep(.12)
        with patch.object(sys.stdin,"isatty",return_value=True), patch("builtins.input",side_effect=["","yes"]), contextlib.redirect_stdout(io.StringIO()):
            server.bind(panes.ALIASES)

    def start(self,alias,*args):
        panes.tmux("new-session","-d","-s",alias,"-x","100","-y","35","-c",str(self.root),*args)

    def shutdown(self):
        subprocess.run([*panes.argv(),"kill-server"],capture_output=True,timeout=4)

    def call(self,name,**args):
        req=dict(id=1,jsonrpc="2.0",method="tools/call",params=dict(name=name,arguments=args))
        raw=subprocess.check_output([sys.executable,"-B",str(self.root/"server.py")],
            input=json.dumps(req)+"\n",text=True,timeout=16)
        return json.loads(raw)["result"]

    def ok(self,name,**args):
        result=self.call(name,**args)
        self.assertFalse(result.get("isError"),result)
        return json.loads(result["content"][0]["text"])

    def test_both_shells(self):
        self.assertEqual(set(self.ok("list_sessions")),set(panes.ALIASES))
        for key in panes.ALIASES:
            cmd="""printf '%s' "中文 ; ' ok"; exit 7"""
            got=self.ok("execute_command",session=key,command=cmd)
            self.assertEqual((got.get("output"),got.get("exit_code")),("中文 ; ' ok",7),got)
        self.assertIn("TB_END_",self.ok("read_output",session="dev-a",lines=20)["output"])

    def test_ssh_metadata_change(self):
        panes.Pane("dev-a").send("SSH_CONNECTION=changed\r")
        time.sleep(.12)
        res=self.call("execute_command",session="dev-a",command="touch not_allowed")
        self.assertTrue(res.get("isError"),res)
        self.assertFalse((self.root/"not_allowed").exists())
        self.assertNotIn("touch not_allowed",panes.Pane("dev-a").tail(60))

    def test_recreate_same_name(self):
        panes.tmux("kill-session","-t","dev-a")
        self.start("dev-a","/bin/bash","--norc","-i")
        res=self.call("execute_command",session="dev-a",command="touch not_allowed")
        self.assertTrue(res.get("isError"))
        self.assertFalse((self.root/"not_allowed").exists())

    def test_synchronized_panes(self):
        panes.tmux("set-window-option","-t","dev-a","synchronize-panes","on")
        res=self.call("execute_command",session="dev-a",command="true")
        self.assertTrue(res.get("isError"))

    def test_interrupt(self):
        first=self.ok("execute_command",session="dev-b",command="sleep 10",timeout=1)
        self.assertEqual(first["status"],"running")
        self.assertEqual(self.ok("interrupt",session="dev-b")["status"],"interrupt_sent")

    def test_missing_function_after_new_shell(self):
        pane=panes.Pane("dev-a")
        pane.send("exec /bin/bash --noprofile --norc -i\r")
        time.sleep(.15)
        result=self.call("execute_command",session="dev-a",command="touch no_side_effect")
        self.assertTrue(result.get("isError"))
        self.assertNotIn("touch no_side_effect",pane.tail(80))
        self.assertFalse((self.root/"no_side_effect").exists())

    def test_pending_job(self):
        first=self.ok("execute_command",session="dev-a",command="sleep 2; printf finished",timeout=1)
        self.assertEqual(first["status"],"running")
        self.assertTrue(self.call("execute_command",session="dev-a",command="true").get("isError"))
        self.assertEqual(self.ok("wait_for_output",session="dev-a")["output"],"finished")


if __name__=="__main__":
    unittest.main(verbosity=2)
