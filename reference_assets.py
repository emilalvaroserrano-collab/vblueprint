"""Bounded image uploads; references stay private on the production worker."""
import json,subprocess,secrets,re,shutil
from pathlib import Path
from render_video import hashfile
ROOT=Path(__file__).resolve().parent/"reference_uploads"
def upload(handler):
    n=int(handler.headers.get("Content-Length","0"))
    if not 0<n<=20*1024*1024:raise ValueError("Reference image must be at most 20 MiB")
    data=handler.rfile.read(n)
    if len(data)!=n:raise ValueError("Incomplete image upload")
    if not (data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff") or (data[:4]==b"RIFF" and data[8:12]==b"WEBP")):raise ValueError("Use PNG, JPG or WebP")
    ROOT.mkdir(mode=0o700,exist_ok=True);key=secrets.token_hex(16);d=ROOT/key;d.mkdir(mode=0o700)
    try:
        src=d/"input";src.write_bytes(data)
        info=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(src)],timeout=15))
        streams=info["streams"]
        if len(streams)!=1 or streams[0].get("codec_type")!="video":raise ValueError("Expected a still image")
        w,h=streams[0]["width"],streams[0]["height"]
        if not 1<=w<=8192 or not 1<=h<=8192 or w*h>40_000_000:raise ValueError("Image dimensions too large")
        out=d/"reference.png"
        subprocess.run(["ffmpeg","-v","error","-y","-i",str(src),"-frames:v","1","-vf","scale=2048:2048:force_original_aspect_ratio=decrease","-threads","1",str(out)],check=True,timeout=30,capture_output=True)
        src.unlink();return {"id":key,"width":w,"height":h,"sha256":hashfile(out)}
    except Exception:
        shutil.rmtree(d,ignore_errors=True);raise ValueError("Invalid or unsupported reference image") from None
def lookup(key):
    if not isinstance(key,str) or not re.fullmatch(r"[a-f0-9]{32}",key):raise ValueError("Invalid reference ID")
    p=ROOT/key/"reference.png"
    if not p.is_file():raise ValueError("Reference not found")
    return p
def attach(key,d,orientation):
    src=lookup(key); dest=d/"opening_reference.png"
    w,h=(1080,1920) if orientation=="vertical" else (1920,1080)
    subprocess.run(["ffmpeg","-v","error","-y","-i",str(src),"-frames:v","1","-vf",f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2","-threads","1",str(dest)],check=True,timeout=30,capture_output=True)
    return {"path":dest.name,"sha256":hashfile(dest),"source_sha256":hashfile(src),"role":"opening_frame","fit":"contain"}
