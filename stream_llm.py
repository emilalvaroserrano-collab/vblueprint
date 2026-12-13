import json, re, urllib.request, urllib.parse, urllib.error

def chunks(g,model,system,prompt,structured=False):
    if not isinstance(model,str) or not model.strip() or len(model)>300:
        raise ValueError("Choose a model")
    if g.kind=="opencode":
        yield from g.opencode.chunks(model,system,prompt,structured)
        return
    messages=[{"role":"system","content":system},{"role":"user","content":prompt}]
    if g.kind=="gemini":
        model=model.removeprefix("models/")
        if not re.fullmatch(r"[A-Za-z0-9._-]+",model): raise ValueError("Invalid model")
        path="/models/"+model+":streamGenerateContent?alt=sse"
        body={"systemInstruction":{"parts":[{"text":system}]},"contents":[{"role":"user","parts":[{"text":prompt}]}]}
        if structured: body["generationConfig"]={"responseMimeType":"application/json"}
    elif g.kind=="ollama":
        path="/chat" if g.base.endswith("/api") else "/api/chat"
        body={"model":model,"messages":messages,"stream":True}
        if structured and g.provider=="ollama" and not model.endswith("-cloud"): body["format"]="json"
    else:
        path="/chat/completions"; body={"model":model,"messages":messages,"stream":True}
    headers={"Content-Type":"application/json","Accept":"application/x-ndjson, text/event-stream, application/json"}
    if g.key: headers["x-goog-api-key" if g.kind=="gemini" else "Authorization"]=g.key if g.kind=="gemini" else "Bearer "+g.key
    req=urllib.request.Request(g.base+path,data=json.dumps(body).encode(),headers=headers)
    count=0
    try:
        with g.opener.open(req,timeout=300) as response:
            for line in response:
                line=line.decode("utf-8").strip()
                if not line or line.startswith((":","event:","id:")): continue
                if line.startswith("data:"): line=line[5:].strip()
                if line=="[DONE]": break
                obj=json.loads(line)
                if obj.get("error"): raise ValueError("Provider streaming error")
                if g.kind=="gemini":
                    items=[p.get("text","") for c in obj.get("candidates",[])[:1] for p in c.get("content",{}).get("parts",[]) if not p.get("thought")]
                elif g.kind=="ollama": items=[obj.get("message",{}).get("content","")]
                else: items=[c.get("delta",{}).get("content","") for c in obj.get("choices",[])[:1]]
                for item in items:
                    if isinstance(item,str) and item:
                        count+=len(item)
                        if count>8_000_000: raise ValueError("Model output too large")
                        yield item
    except urllib.error.HTTPError as e: raise ValueError(f"Streaming provider HTTP {e.code}") from None
    except urllib.error.URLError: raise ValueError("Streaming connection failed") from None
    if not count: raise ValueError("Provider returned no streamed text")
