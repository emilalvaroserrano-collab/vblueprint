"""Temporary read/settings facade for upgrading while a legacy render is active.

This process never starts a renderer. It preserves the sole active worker.
"""
import argparse, http.client, json, os, re, types
from pathlib import Path
from urllib.parse import urlsplit
from http.server import ThreadingHTTPServer

cfg=Path.home()/".config/framecraft"
for filename,env in (("allowed-hosts","FRAMECRAFT_ALLOWED_HOSTS"),("allowed-origins","FRAMECRAFT_ALLOWED_ORIGINS"),("opencode-base-url","OPENCODE_BASE_URL")):
    path=cfg/filename
    if path.is_file(): os.environ[env]=path.read_text().strip()

import studio
import settings_db
from production import lookup,narration_info

UPSTREAM=8765
GET_ROUTES={"/api/config","/api/job","/api/gallery","/api/review","/api/tts/voices"}
MEDIA=re.compile(r"/api/(?:video/[a-f0-9]{32}|clip/[a-f0-9]{32}/shot_\d{3,}-[a-f0-9]{20}\.mp4)")

class Handler(studio.Handler):
    def allowed_hosts(self):
        hosts=super().allowed_hosts()
        return hosts|{h.rsplit(":",1)[0]+":"+str(self.server.server_port) for h in hosts if h.endswith(":8765")}|{"127.0.0.1:8765","localhost:8765"}
    def upstream_json(self,path,body=None):
        c=http.client.HTTPConnection("127.0.0.1",UPSTREAM,timeout=60)
        try:
            c.request("GET" if body is None else "POST",path,body=body,
                      headers={"Content-Type":"application/json","Origin":"http://127.0.0.1:8765"})
            r=c.getresponse()
            return r.status,json.loads(r.read(16*1024*1024))
        finally:c.close()
    def proxy_get(self,path):
        c=http.client.HTTPConnection("127.0.0.1",UPSTREAM,timeout=30)
        try:
            headers={}
            if self.headers.get("Range"):headers["Range"]=self.headers["Range"]
            c.request("GET",path,headers=headers)
            r=c.getresponse();self.send_response(r.status)
            for k,v in r.getheaders():
                if k.lower() in ("content-type","content-length","content-range","accept-ranges","cache-control","x-content-type-options"):
                    self.send_header(k,v)
            self.end_headers()
            while True:
                b=r.read(65536)
                if not b:break
                self.wfile.write(b)
        except (BrokenPipeError,ConnectionResetError):pass
        finally:c.close()
    def do_GET(self):
        try:
            self.guard();p=urlsplit(self.path).path
            if p=="/api/narration/current":
                status,j=self.upstream_json("/api/job")
                if status!=200:return self.reply(503,{"error":"Render worker unavailable"})
                pid=j.get("id")
                return self.reply(200,narration_info(lookup(pid)) if pid else {"ready":False})
            if p in GET_ROUTES or MEDIA.fullmatch(p):return self.proxy_get(p)
            if p in ("/api/settings","/api/topic") or p.startswith("/api/prompt-history/") or p in ("/","/app.js","/style.css") or re.fullmatch(r"/api/narration/[a-f0-9]{32}",p):
                return super().do_GET()
            return self.reply(404,{"error":"Not found"})
        except (ValueError,OSError,KeyError):self.reply(503,{"error":"Local worker unavailable or invalid request"})
    def do_POST(self):
        try:
            self.guard(True);p=urlsplit(self.path).path
            if p in ("/api/settings","/api/topic"):return super().do_POST()
            if p=="/api/connect":
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=65536 or self.headers.get("Content-Type","").split(";")[0]!="application/json":
                    return self.reply(400,{"error":"Invalid connection request"})
                b=json.loads(self.rfile.read(n));provider=b["provider"]
                base=settings_db.validate_provider(provider,b.get("base",""))
                explicit=b.get("key","")
                if not isinstance(explicit,str) or len(explicit)>8192 or any(c in explicit for c in ("\r","\n","\0")):
                    return self.reply(400,{"error":"Invalid credential"})
                body=json.dumps({"provider":provider,"base":base,"key":explicit or settings_db.get_credential(provider,base)}).encode()
                status,d=self.upstream_json(p,body)
                if status==200 and isinstance(d.get("token"),str):
                    with studio.LOCK:
                        if len(studio.SESSIONS)>=32:studio.SESSIONS.pop(next(iter(studio.SESSIONS)))
                        studio.SESSIONS[d["token"]]=types.SimpleNamespace(provider=provider,base=base,explicit_key=explicit)
                return self.reply(status,d)
            return self.reply(409,{"error":"Existing production preserved. New rendering requires the upgraded worker."})
        except (ValueError,KeyError,TypeError):self.reply(400,{"error":"Invalid request"})
        except OSError:self.reply(503,{"error":"Local render worker unavailable"})

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--port",type=int,default=8766);a=p.parse_args()
    server=ThreadingHTTPServer(("127.0.0.1",a.port),Handler);server.render_project=None
    print("Live upgrade facade",a.port,flush=True);server.serve_forever()
