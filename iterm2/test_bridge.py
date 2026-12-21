import asyncio, json, subprocess, sys, unittest, tempfile
from unittest.mock import patch, AsyncMock
from pathlib import Path
import bridge as b

host = subprocess.check_output(["sh","-c",'printf "%s@%s" "$(id -un)" "$(hostname)"'],text=True)
entry = dict(id="test",host=host,token="a"*24,uid="501",pid="123:0")
job = "aa33"

class Test(unittest.TestCase):
    def test_shell(self):
        for sh in ["/bin/bash","/bin/zsh"]:
            for token in [entry["token"],"wrong"]:
                line = b.wrap(entry, """printf '%s' "中文 ' ok"; exit 7""",job)
                proc = subprocess.run([sh,"-c",b.setup_line(entry["token"]).strip()+"\nTB_SESSION="+token+";"+line.strip()],text=True,capture_output=True)
                self.assertEqual(proc.returncode,0 if token==entry["token"] else 1)
                result = proc.stdout
                got = b.parse(line+result,job)
                if token==entry["token"]:
                    self.assertEqual((got["output"],got["exit_code"]),("中文 ' ok",7))
                else:
                    self.assertEqual(got["status"],"denied")
                    self.assertNotIn("中文",result)

    def test_markers(self):
        self.assertEqual(b.parse(b.wrap(entry,"echo 1",job),job)["status"],"unknown")
        self.assertEqual(b.parse("TB_BEGIN_aa33\nx",job)["status"],"running")
        self.assertEqual(b.parse("secret\nTB_END_aa33:0",job)["output"],"")
        for cmd in ["","abc\r","hi\n","\x03","x"*4000]:
            with self.assertRaises(ValueError):
                b.wrap(entry,cmd,job)

    def test_mcp(self):
        reqs = [{"jsonrpc":"2.0","id":i,"method":m,"params":p} for i,(m,p) in enumerate([
          ("initialize",{"protocolVersion":"2025-06-18"}),("tools/list",{}),
          ("tools/call",{"name":"list_sessions"}),
          ("tools/call",{"name":"execute_command","arguments":{"session":"other","command":"true"}})])]
        out=subprocess.check_output([sys.executable,"-B",b.__file__],text=True,input="".join(json.dumps(x)+"\n" for x in reqs))
        results=[json.loads(line) for line in out.splitlines()]
        self.assertEqual(len(results[1]["result"]["tools"]),5)
        self.assertEqual(results[2]["result"]["content"][0]["type"],"text")
        self.assertEqual(results[3]["error"]["code"],-32602)

    def test_pending(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(b,"STATE",Path(tmp)/"state"), patch.object(b,"connect",new_callable=AsyncMock) as conn, patch.object(b,"send",new_callable=AsyncMock) as send, patch.object(b,"tail",new_callable=AsyncMock) as tail, patch.object(b,"probe",new_callable=AsyncMock):
            from types import SimpleNamespace
            conn.return_value=SimpleNamespace(get_session_by_id=lambda *a,**kw: SimpleNamespace(session_id="test"))
            b.save({"dev-a":entry})
            args=dict(session="dev-a",command="true",timeout=0)
            tail.return_value=""
            self.assertEqual(asyncio.run(b.operate("execute_command",args))["status"],"unknown")
            with self.assertRaises(ValueError):
                asyncio.run(b.operate("execute_command",args))
            send.assert_awaited_once()
            j=b.load()["dev-a"]["job"]
            tail.return_value=f"TB_BEGIN_{j}\nhello\nTB_END_{j}:0"
            self.assertEqual(asyncio.run(b.operate("wait_for_output",args))["output"],"hello")
            self.assertNotIn("job",b.load()["dev-a"])

if __name__=="__main__":
    unittest.main()
