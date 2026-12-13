"""Deterministic, explainable shot routing through advertised Phosphene capabilities."""
import re,json,urllib.request,sys
from pathlib import Path

MODES=("auto","ltx","h3")
PRESETS={"ltx":{"draft":("quick","balanced","standard"),"finish":("standard",)},"h3":{"draft":("fast_draft","draft","ultra_draft"),"finish":("standard",)}}

def capabilities():
    for port in (8931,8932):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/agents/info",timeout=3) as r: info=json.load(r)
            engines=info.get("engines",{})
            if any(engines.get(k,{}).get("available") for k in PRESETS):
                return {k:engines[k] for k in PRESETS if engines.get(k,{}).get("available")}
        except (OSError,ValueError):pass
    raise ValueError("No available local Phosphene video engine")

def route(s,mode="auto",previous=None,available=None):
    if mode not in MODES:raise ValueError("Invalid video routing mode")
    duration=s["end"]-s["start"]
    if not 0<duration<=15.0001:raise ValueError("Shot duration exceeds supported H3 duration")
    if mode!="auto":engine=mode;reason="Manual engine override"
    elif previous and s.get("continuity",{}).get("mode")=="continue":
        engine=previous["video_engine"];reason="Preserve previous shot engine for continuous motion"
    else:
        cue=" ".join(str(s.get(k,"")) for k in ("scene_type","visual_action","narrative_function")).lower()
        if duration>7 or re.search(r"\b(chase|running|runs|crowd|fighting|dance|dancing|explosion|vehicle|driving|complex motion|wide establishing|aerial|panorama|transformation|stunt|multiple characters)\b",cue):
            engine="h3";reason="Extended or complex scene motion"
        else:engine="ltx";reason="Controlled shot, close detail or character performance"
    if engine=="ltx" and duration>7.0001:raise ValueError("LTX shot exceeds the current validated 7-second pacing limit")
    if available is not None and engine not in available:
        if mode!="auto" or (previous and s.get("continuity",{}).get("mode")=="continue"):raise ValueError(f"{engine} is unavailable")
        alternatives=[x for x in PRESETS if x in available and (x!="ltx" or duration<=7.0001)]
        if not alternatives:raise ValueError("No available engine fits the shot")
        engine=alternatives[0];reason="Available-engine fallback"
    return engine,reason

def quality(engine,phase,available=None):
    candidates=PRESETS[engine][phase]
    offered=None if available is None else available.get(engine,{}).get("qualities",[])
    for q in candidates:
        if offered is None or q in offered:return q
    raise ValueError(f"Phosphene {engine} has no advertised {phase} preset")

def annotate(scenes,mode,phase="draft",available=None):
    previous=None
    for s in scenes:
        engine,reason=route(s,mode,previous,available)
        s.update(video_engine=engine,video_quality=quality(engine,phase,available),routing_reason=reason)
        previous=s
    return scenes

def adapter_config(adapter):
    args=[sys.executable,str(adapter),"--output","{output}","--seconds","{seconds}","--aspect","{aspect_ratio}","--seed","{seed}","--engine","{video_engine}","--quality","{video_quality}"]
    return {"argv":args+["--prompt={prompt}"],"i2v_argv":args+["--start-image","{start_image}","--prompt={prompt}"],"timeout_seconds":3800}
