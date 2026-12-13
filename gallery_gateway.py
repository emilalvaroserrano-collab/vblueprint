"""Same-origin gallery facade; preserves a running studio and its existing job."""
import os, argparse, http.client, json, re, subprocess, urllib.parse
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT=Path(__file__).resolve().parent
ID=re.compile(r"[a-f0-9]{32}")
CLIP=re.compile(r"shot_\d{3,}-[a-f0-9]{20}\.mp4")
HOST=os.environ.get("FRAMECRAFT_GALLERY_HOST","localhost")
DNS=os.environ.get("FRAMECRAFT_GALLERY_DNS","localhost")
def project(pid):
    if not ID.fullmatch(pid): raise ValueError("Invalid production ID")
    d=ROOT/"productions"/pid
    if not d.is_dir(): raise ValueError("Production not found")
    return d
def clips(d,url_prefix=None):
    mf=d/"scene_manifest.json"
    if not mf.is_file(): return []
    rows=json.loads(mf.read_text())["scenes"]; out=[]
    for s in rows:
        sid=s["id"]
        if not re.fullmatch(r"shot_\d{3,}",sid): continue
        candidates=[p for p in (d/"output/cache").glob(sid+"-*.mp4") if CLIP.fullmatch(p.name) and p.is_file() and p.stat().st_size>0]
        candidates.sort(key=lambda p:p.stat().st_mtime,reverse=True)
        p=candidates[0] if candidates else None
        out.append({"id":sid,"start":s["start"],"end":s["end"],"mode":s.get("continuity",{}).get("mode"),"anchor":s.get("narration_anchor",""),"engine":s.get("video_engine"),"quality":s.get("video_quality"),"url":(url_prefix or "/api/clip/"+d.name+"/")+p.name if p else None})
    return out

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def json(self,status,body):
        data=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Cache-Control","no-store");self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
    def permitted(self):
        port=self.server.server_port
        allowed={f"{x}:{port}" for x in (HOST,DNS,"localhost","127.0.0.1")}
        return self.headers.get("Host") in allowed and (self.command!="POST" or self.headers.get("Origin") in {"http://"+x for x in allowed})
    def proxy(self):
        # Forward only known application endpoints, preserve streaming and audio uploads.
        p=urllib.parse.urlsplit(self.path).path
        if not (p in ("/","/app.js","/style.css","/api/config","/api/job","/api/connect","/api/produce-stream","/api/audio","/api/generate","/api/export","/api/render","/api/resume") or re.fullmatch(r"/api/video/[a-f0-9]{32}",p)):
            return self.json(404,{"error":"Not found"})
        c=http.client.HTTPConnection("127.0.0.1",8765,timeout=3600)
        headers={"Host":"127.0.0.1:8765"}
        for k in ("Content-Type","Content-Length","X-Session","Range"):
            if self.headers.get(k): headers[k]=self.headers[k]
        if self.command=="POST": headers["Origin"]="http://127.0.0.1:8765"
        try:
            c.putrequest(self.command,p,skip_host=True,skip_accept_encoding=True)
            for k,v in headers.items():c.putheader(k,v)
            c.endheaders()
            remaining=int(headers.get("Content-Length","0"))
            while remaining:
                block=self.rfile.read(min(remaining,1024*1024))
                if not block: raise ValueError("Incomplete request")
                c.send(block);remaining-=len(block)
            r=c.getresponse();self.send_response(r.status)
            for k,v in r.getheaders():
                if k.lower() not in ("connection","transfer-encoding","server","date"):self.send_header(k,v)
            self.send_header("Connection","close");self.end_headers()
            while True:
                block=r.read1(65536)
                if not block: break
                self.wfile.write(block);self.wfile.flush()
        except (BrokenPipeError,ConnectionResetError):pass
        finally:c.close()
    def serve_clip(self,p,content_type="video/mp4"):
        size=p.stat().st_size;lo=0;hi=size-1;status=200
        if self.headers.get("Range"):
            m=re.fullmatch(r"bytes=(\d*)-(\d*)",self.headers["Range"])
            if not m or not any(m.groups()):return (self.reply if hasattr(self,"reply") else self.json)(416,{"error":"Invalid range"})
            if m[1]:lo=int(m[1]);hi=min(hi,int(m[2])) if m[2] else hi
            else:lo=max(0,size-int(m[2]))
            if not 0<=lo<=hi<size:return (self.reply if hasattr(self,"reply") else self.json)(416,{"error":"Invalid range"})
            status=206
        self.send_response(status);self.send_header("Content-Type",content_type);self.send_header("Accept-Ranges","bytes");self.send_header("Content-Length",str(hi-lo+1));self.send_header("Cache-Control","private, max-age=3600")
        if status==206:self.send_header("Content-Range",f"bytes {lo}-{hi}/{size}")
        self.end_headers()
        try:
            with p.open("rb") as f:
                f.seek(lo);remaining=hi-lo+1
                while remaining:
                    b=f.read(min(remaining,1024*1024))
                    if not b:break
                    self.wfile.write(b);remaining-=len(b)
        except (BrokenPipeError,ConnectionResetError):pass
    def do_GET(self):
        if not self.permitted():return self.json(403,{"error":"Host rejected"})
        p=urllib.parse.urlsplit(self.path).path
        try:
            if p=="/api/gallery":
                c=http.client.HTTPConnection("127.0.0.1",8765,timeout=5)
                try:c.request("GET","/api/job");j=json.loads(c.getresponse().read())
                finally:c.close()
                pid=j.get("id")
                if not pid:
                    items=sorted((ROOT/"productions").glob("*/scene_manifest.json"),key=lambda x:x.stat().st_mtime,reverse=True)
                    pid=items[0].parent.name if items else None
                if not pid:return self.json(200,{"status":j.get("status"),"clips":[]})
                d=project(pid);rows=clips(d);final=d/"output/final.mp4"
                return self.json(200,{"id":pid,"status":j.get("status"),"stage":j.get("stage"),"error":j.get("error"),"clips":rows,"video":"/api/video/"+pid if final.is_file() else None})
            if p.startswith("/api/clip/"):
                parts=p.split("/")
                if len(parts)!=5 or not CLIP.fullmatch(parts[4]):raise ValueError("Invalid clip")
                d=project(parts[3]);f=d/"output/cache"/parts[4]
                if not f.is_file():return self.json(404,{"error":"Clip not ready"})
                return self.serve_clip(f)
            return self.proxy()
        except (ValueError,KeyError,FileNotFoundError):return self.json(404,{"error":"Production not ready"})
    def do_POST(self):
        if not self.permitted():return self.json(403,{"error":"Origin rejected"})
        return self.proxy()
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--port",type=int,default=8766);a=p.parse_args()
    print("Gallery gateway listening",a.port,flush=True)
    ThreadingHTTPServer(("127.0.0.1",a.port),Handler).serve_forever()
