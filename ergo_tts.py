"""Local Ergo-V3 MLX narration adapter. No cloud or macOS voice fallback."""
import os,io,json,re,subprocess,threading,time,urllib.request,urllib.error,wave
from pathlib import Path

ROOT=Path(__file__).resolve().parent
ERGO=Path(os.environ.get("FRAMECRAFT_ERGO_DIR",str(Path.home()/"ergo"))).expanduser()
BASE="http://127.0.0.1:1919"
LOCK=threading.Lock()
DEFAULT="AmericanMale"

def get_json(path,timeout=4):
    with urllib.request.urlopen(BASE+path,timeout=timeout) as r: return json.load(r)

def ensure_server():
    with LOCK:
        try:
            if get_json("/v2/health").get("status")=="ok": return
        except (OSError,ValueError): pass
        py=ERGO/".venv/bin/python"; model=ERGO/"servers/ggml/gguf/backbone-ptq.gguf"
        decoder=model.parent/"zac-keep2.gguf"; voices=ERGO/"assets/default_voices"
        if not all(p.exists() for p in (py,model,decoder,voices)):
            raise ValueError("Ergo MLX installation unavailable; check external SSD")
        logs=ROOT/"logs"; logs.mkdir(exist_ok=True)
        with (logs/"ergo.log").open("ab") as log:
            proc=subprocess.Popen([str(py),"-m","zonos3_mlx",str(model),"--zac",str(decoder),"--host","127.0.0.1","--port","1919","--batch","1","--tts-default-voices-dir",str(voices)],cwd=ERGO,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
        (ROOT/"ergo.pid").write_text(str(proc.pid)+"\n")
        for _ in range(90):
            if proc.poll() is not None: raise ValueError("Ergo startup failed; see logs/ergo.log")
            try:
                if get_json("/v2/health").get("status")=="ok":return
            except (OSError,ValueError):pass
            time.sleep(1)
        raise ValueError("Ergo server is not ready; see logs/ergo.log")

def speakers(start=False):
    if start:ensure_server()
    return [{"id":x["id"],"label":x.get("label",x["id"])} for x in get_json("/v2/speakers").get("speakers",[]) if isinstance(x.get("id"),str)]

def language_code(language):
    value=language.strip().lower().replace("-","_")
    aliases={"english":"en_us","en":"en_us","american english":"en_us","british english":"en_gb","filipino":"tl","tagalog":"tl","taglish":"tl","fil":"tl","chinese":"cmn","zh":"cmn"}
    if value in aliases:return aliases[value]
    rows=json.loads((ERGO/"model/src/zonos3/registries/languages.json").read_text())["server"]
    for row in rows:
        if value in (row["code"],row["label"].lower(),row.get("speech")):return row["code"]
    raise ValueError("Unsupported Ergo narration language: "+language)

def segments(text,limit=480):
    # Keep sentence boundaries when possible; split exceptionally long sentences.
    text=text.strip()
    sentences=re.split(r"(?<=[.!?。！？])\s+|\n+",text)
    result=[]; pending=""
    for sentence in sentences:
        sentence=sentence.strip()
        while len(sentence)>limit:
            split=sentence.rfind(" ",0,limit+1)
            if split<1:split=limit
            if pending:result.append(pending);pending=""
            result.append(sentence[:split].strip());sentence=sentence[split:].strip()
        if not sentence:continue
        if pending and len(pending)+1+len(sentence)>limit:
            result.append(pending);pending=""
        pending=(pending+" "+sentence).strip()
    if pending:result.append(pending)
    return result

def synthesize(text,dest,language="English",voice="",emit=lambda *_args,**_kw:None):
    ensure_server()
    voices=speakers()
    if not voices:raise ValueError("Ergo returned no available voices")
    chosen=next((x for x in voices if x["id"]==voice),None) if voice else next((x for x in voices if x["label"]==DEFAULT),voices[0])
    if not chosen:raise ValueError("Selected Ergo voice is unavailable; refresh voices")
    code=language_code(language)
    parts=segments(text)
    if not parts:raise ValueError("Empty narration")
    dest=Path(dest); tmp=dest.with_suffix(".partial.wav")
    emit("stage",text=f"Ergo-V3 MLX · {chosen['label']} · {len(parts)} narration segment(s)")
    try:
        with wave.open(str(tmp),"wb") as writer:
            params=None
            for i,part in enumerate(parts,1):
                emit("stage",text=f"Ergo-V3: synthesizing narration {i}/{len(parts)}")
                body={"text":part,"language":code,"speaker_embedding_id":chosen["id"],"stream":False,"format":"wav"}
                req=urllib.request.Request(BASE+"/v2/generate",data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
                try:
                    with urllib.request.urlopen(req,timeout=600) as r: data=r.read(32*1024*1024+1)
                except urllib.error.HTTPError as e: raise ValueError(f"Ergo TTS HTTP {e.code}; check local engine log") from None
                if len(data)>32*1024*1024:raise ValueError("Ergo audio response too large")
                with wave.open(io.BytesIO(data),"rb") as reader:
                    current=(reader.getnchannels(),reader.getsampwidth(),reader.getframerate())
                    if current!=(1,2,44100) or reader.getnframes()==0:raise ValueError("Unexpected Ergo WAV format")
                    if params is None:params=current;writer.setparams((1,2,44100,0,"NONE","not compressed"))
                    writer.writeframes(reader.readframes(reader.getnframes()))
        tmp.replace(dest)
    except Exception:
        tmp.unlink(missing_ok=True);raise
    return {"engine":"ergo-v3-mlx","voice_id":chosen["id"],"voice_label":chosen["label"],"language":code,"segments":len(parts),"endpoint":BASE}
