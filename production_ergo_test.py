import copy,json,subprocess,tempfile,threading,urllib.request,sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import production,studio

class Mock(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        payload=json.dumps({"data":[{"id":"mock-chat"}]}).encode()
        self.send_response(200);self.send_header("Content-Length",str(len(payload)));self.end_headers();self.wfile.write(payload)
    def do_POST(self):
        data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert data["stream"] is True
        prompt=data["messages"][-1]["content"]
        if "ACTUAL AUDIO TIMELINE:" in prompt:
            slots=json.loads(prompt.split("ACTUAL AUDIO TIMELINE:\n",1)[1].split("\nSCHEMA:",1)[0])
            def fill(obj):
                if isinstance(obj,dict): return {k:fill(v) for k,v in obj.items()}
                if isinstance(obj,str) and "REPLACE_WITH_" in obj: return "Natural cinematic forest footage, realistic physical action"
                return obj
            scenes=[]
            for i,t in enumerate(slots):
                row=fill(copy.deepcopy(studio.SCENE));row.update(t)
                row["continuity"]["mode"]="continue" if i else "hard_cut"
                scenes.append(row)
            result=json.dumps({"narration":"ignored by audio source","scenes":scenes})
        else: result="A seed grows slowly. With patience, a forest begins to emerge."
        self.send_response(200);self.send_header("Content-Type","text/event-stream");self.end_headers()
        for i in range(0,len(result),91):
            data={"choices":[{"delta":{"content":result[i:i+91]}}]}
            self.wfile.write(("data: "+json.dumps(data)+"\n\n").encode());self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")

with tempfile.TemporaryDirectory(prefix="framecraft-stream-test-") as tmp:
    root=Path(tmp); production.PROJECTS=root/"productions"
    adapter=root/"mock_video.py"
    adapter.write_text("import sys,subprocess,argparse\np=argparse.ArgumentParser();p.add_argument('--output');p.add_argument('--seconds');p.add_argument('--aspect');p.add_argument('--seed');p.add_argument('--start-image');p.add_argument('--prompt');a=p.parse_args();subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=c=green:s=160x90:r=30','-t',a.seconds,'-c:v','libx264','-pix_fmt','yuv420p',a.output],check=True)\n")
    production.ADAPTER=adapter
    audio=root/"narration.aiff"
    subprocess.run(["/usr/bin/say","-r","145","-o",str(audio),"A seed grows slowly. With patience, a forest begins to emerge. It takes many years of quiet care."],check=True)
    mock=ThreadingHTTPServer(("127.0.0.1",0),Mock);server=ThreadingHTTPServer(("127.0.0.1",0),studio.Handler);server.render_project=None
    for srv in (mock,server):threading.Thread(target=srv.serve_forever,daemon=True).start()
    base="http://127.0.0.1:"+str(server.server_port)
    def req(path,b=None,headers=None,raw=False):
        h={"Origin":base,"Content-Type":"application/json"};h.update(headers or {})
        data=b if raw else (json.dumps(b).encode() if b is not None else None)
        return urllib.request.urlopen(urllib.request.Request(base+path,data=data,headers=h),timeout=120)
    try:
        with req("/api/connect",{"provider":"compatible","base":"http://127.0.0.1:"+str(mock.server_port)+"/v1","key":"test"}) as r: token=json.load(r)["token"]
        with req("/api/audio",audio.read_bytes(),{"Content-Type":"application/octet-stream","X-Session":token},True) as r: up=json.load(r)
        print("PASS real audio upload",up["duration"],flush=True)
        b={"provider":"compatible","model":"mock-chat","topic":"Forest","content_purpose":"Inspirational","target_audience":"General","duration_seconds":up["duration"],"fps":30,"orientation":"landscape","language":"English","narration":"","token":token,"audio_id":None,"auto_video":True}
        events=[]
        with req("/api/produce-stream",b) as r:
            for line in r:
                e=json.loads(line);events.append(e)
                if e["type"] in ("stage","done","error","render_log"): print(e,flush=True)
        errors=[e for e in events if e["type"]=="error"]
        assert not errors,errors
        types=[e["type"] for e in events]
        assert types.index("audio_ready") < types.index("timeline_ready") < types.index("storyboard_delta") < types.index("plan")
        assert types.index("analysis_delta") < types.index("script_delta") < types.index("script_ready") < types.index("audio_ready")
        audio_event=next(e for e in events if e["type"]=="audio_ready")
        with req(audio_event["url"],headers={"Range":"bytes=0-31"}) as r:
            assert r.status==206 and r.headers["Content-Type"]=="audio/mpeg" and len(r.read())==32
        print("PASS event ordering and narration preview",flush=True)

        assert any(e["type"]=="script_delta" for e in events)
        assert sum(e["type"]=="storyboard_delta" for e in events)>2
        done=events[-1]; assert done["type"]=="done" and done["status"]=="complete",done
        d=production.lookup(done["id"])
        assert (d/"audio/narration.wav").is_file()
        meta=json.loads((d/"audio/tts_metadata.json").read_text());assert meta["engine"]=="ergo-v3-mlx";print("PASS real Ergo generated narration",meta,flush=True)
        assert (d/"output/qa_report.json").exists()
        with req(done["video"],headers={"Range":"bytes=0-31"}) as r: assert r.status==206 and len(r.read())==32
        print("PASS real Whisper STT, chunked storyboard, automatic renderer (synthetic adapter), Ergo narration, final MP4, HTTP range",flush=True)
    finally:
        mock.shutdown();server.shutdown();mock.server_close();server.server_close()
