"""Trusted local adapter; no model-generated commands or arbitrary endpoints."""
import argparse,json,subprocess,sys,tempfile,shutil,math,urllib.request
from pathlib import Path
CLI=Path.home()/"Library/Application Support/Phosphene/app/current/agents/phosphene_cli.py"
def select_url(engine="ltx",quality=None):
    for port in (8931,8932):
        base=f"http://127.0.0.1:{port}"
        try:
            with urllib.request.urlopen(base+"/agents/info",timeout=3) as r:
                info=json.load(r)
            e=info.get("engines",{}).get(engine,{})
            if e.get("available") and (quality is None or quality in e.get("qualities",[])):return base
        except (OSError,ValueError):pass
    raise RuntimeError("Requested local Phosphene engine/preset unavailable on ports 8931/8932")
URL=None
def call(kind,args,out,prompt):
    result=subprocess.run([sys.executable,str(CLI),"--url",URL,"--json",kind,*args,"--out",str(out),"--timeout","1800","--",prompt],capture_output=True,text=True,timeout=1850)
    if result.returncode: raise RuntimeError("Phosphene "+kind+" failed: "+(result.stdout or result.stderr)[-1500:])
    data=json.loads(result.stdout)
    if not data.get("ok"): raise RuntimeError("Phosphene did not finish")
    files=[Path(x) for x in data.get("files",[]) if isinstance(x,str)]
    files.extend(out.rglob("*"))
    return files
def main():
    p=argparse.ArgumentParser(); p.add_argument("--output",required=True);p.add_argument("--seconds",type=int,required=True);p.add_argument("--aspect",required=True,choices=["9:16","16:9"]);p.add_argument("--seed",type=int,required=True);p.add_argument("--start-image");p.add_argument("--engine",choices=["ltx","h3"],default="ltx");p.add_argument("--quality",default="quick");p.add_argument("--prompt",required=True);a=p.parse_args()
    global URL
    if not CLI.is_file(): raise RuntimeError("Phosphene CLI not installed")
    URL=select_url(a.engine,a.quality)
    dest=Path(a.output); dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="framecraft-",dir=dest.parent) as t:
        root=Path(t); image=a.start_image
        if not image:
            d=root/"image";d.mkdir()
            print("Generating cinematic opening keyframe "+dest.stem,flush=True)
            files=call("image",["--aspect",a.aspect,"--n","1","--size","high","--seed",str(a.seed)],d,a.prompt)
            image=next((str(x) for x in files if x.is_file() and x.suffix.lower() in (".png",".jpg",".jpeg",".webp")),None)
            if not image: raise RuntimeError("No keyframe returned")
        print("Generating I2V "+dest.stem+" with actual start frame",flush=True)
        d=root/"video";d.mkdir()
        allowed={"ltx":{"quick","standard","balanced","high","high_720p"},"h3":{"draft","fast_draft","ultra_draft","fast_hd","standard","high","native"}}
        if a.quality not in allowed[a.engine]: raise ValueError("Invalid quality preset")
        if a.engine=="h3":
            length=next((n for n in (3,5,10,15) if n>=a.seconds),None)
            if length is None: raise ValueError("H3 maximum shot length is 15 seconds")
            length_args=["--length",str(length)+"s"]
        else: length_args=["--seconds",str(max(3,a.seconds))]
        files=call("video",["--engine",a.engine,"--quality",a.quality,*length_args,"--image",image,"--seed",str(a.seed)],d,a.prompt)
        video=next((x for x in files if x.is_file() and x.suffix.lower()==".mp4"),None)
        if not video: raise RuntimeError("No generated video returned")
        tmp=dest.with_suffix(".partial.mp4"); shutil.copy2(video,tmp); tmp.replace(dest)
if __name__=="__main__": main()
