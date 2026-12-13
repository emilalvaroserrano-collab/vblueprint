"""Integration tests against a dedicated disposable database; never overwrite user settings."""
import json,os,subprocess,threading,tempfile,unittest,urllib.request
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch
import settings_db as db
import studio
class Tests(unittest.TestCase):
    def test_store_and_http(self):
        name="framecraft_settings_test_"+str(os.getpid())
        args=["-h",str(db.SOCKET),"-p",db.PORT,"-w"]
        subprocess.run(["/opt/homebrew/opt/postgresql@17/bin/createdb",*args,name],check=True)
        try:
            with tempfile.TemporaryDirectory() as tmp,patch.object(db,"DB",name),patch.object(db,"CONFIG",Path(tmp)):
                db.initialize()
                self.assertEqual(db.load()["settings"],{})
                s=ThreadingHTTPServer(("127.0.0.1",0),studio.Handler);s.render_project=None
                threading.Thread(target=s.serve_forever,daemon=True).start()
                base=f"http://127.0.0.1:{s.server_port}"
                def req(body=None):
                    data=json.dumps(body).encode() if body is not None else None
                    with urllib.request.urlopen(urllib.request.Request(base+"/api/settings",data=data,headers={"Origin":base,"Content-Type":"application/json"}),timeout=12) as r:return json.load(r)
                try:
                    raw={"provider":"compatible","base":"http://127.0.0.1:8000/v1","model":"mock-model","topic":"Forest's future 🌱","duration_seconds":45,"fps":30,"orientation":"vertical","engine":"h3","workflow":"staged","tts_voice":"voice1","auto_video":False,"provider_preferences":{"ollama":{"base":"http://127.0.0.1:11434","model":"local-model"}},"secret":"must-not-persist"}
                    saved=req({"settings":raw,"key":"synthetic-test-key"})
                    self.assertEqual(saved,req())
                    self.assertEqual(saved["settings"]["topic"],raw["topic"])
                    self.assertEqual(saved["settings"]["provider_preferences"]["ollama"]["model"],"local-model")
                    self.assertNotIn("synthetic-test-key",json.dumps(saved))
                    self.assertNotIn("secret",saved["settings"])
                    self.assertEqual(db.get_credential("compatible",raw["base"]),"synthetic-test-key")
                    self.assertEqual(db.get_credential("compatible","http://127.0.0.1:9000/v1"),"")
                    self.assertEqual(db.credential_path("compatible").stat().st_mode&0o777,0o600)
                    raw["fps"]=24;updated=req({"settings":raw})
                    self.assertEqual(req(),updated)
                    self.assertEqual(updated["settings"]["fps"],24)
                    self.assertEqual(db.sql("SELECT count(*) FROM studio_settings;"),"1")
                    self.assertEqual(db.get_credential("compatible",raw["base"]),"synthetic-test-key")
                finally:s.shutdown();s.server_close()
        finally:subprocess.run(["/opt/homebrew/opt/postgresql@17/bin/dropdb",*args,name],check=True)
    def test_validation(self):
        for raw in [{"provider":"bogus"},{"provider":"openrouter","base":"https://untrusted.example"},{"provider":"ollama","fps":15},{"provider":"ollama","provider_preferences":[]},{"provider":"ollama","duration_seconds":float("nan")}]:
            with self.assertRaises(ValueError):db.sanitize(raw)
if __name__=="__main__":unittest.main(verbosity=2)
