"""Immutable draft/finish takes, with the same approved scene seeds."""
import copy,json,sys,re
from pathlib import Path
from render_video import hashobj
from production import ADAPTER,parse_srt,save_json
from studio import normalize
from model_router import annotate,adapter_config,MODES
TAKE=re.compile(r"(draft|finish)-[a-f0-9]{16}")
PRESETS={"ltx":{"draft":"quick","finish":"standard"},"h3":{"draft":"draft","finish":"standard"}}
def prepare(d,phase,engine,review=None,available=None):
    if phase not in ("draft","finish") or engine not in MODES:raise ValueError("Invalid render stage or engine")
    p=json.loads((d/"project.json").read_text()); original=json.loads((d/"scene_manifest.json").read_text())
    narration=(d/"narration.txt").read_text()
    previous=original["scenes"]
    if review is None:review={"narration":narration,"scenes":previous}
    if review.get("narration")!=narration:raise ValueError("Narration is locked; start a new production to change it")
    if not isinstance(review.get("scenes"),list) or not 1<=len(review["scenes"])<=1200:raise ValueError("Invalid shot list")
    review=copy.deepcopy(review)
    cues=parse_srt((d/"audio/transcript.srt").read_text(),p["duration_seconds"])
    seeds=[]
    for i,s in enumerate(review["scenes"]):
        a,z=s.get("start"),s.get("end")
        if type(a) not in (int,float) or type(z) not in (int,float) or not 0<z-a<=15.0001:raise ValueError("Each reviewed shot must be longer than zero and at most 15 seconds")
        s["narration_anchor"]=" ".join(t for x,y,t in cues if x<z and y>a) or "Narration pause"
        seed=s.get("seed")
        if type(seed)!=int or not 1<=seed<=2147483647:raise ValueError("Invalid shot seed")
        seeds.append(seed)
        if not i:s["continuity"]["mode"]="hard_cut"
    plan=normalize(review,p,narration)
    annotate(plan["scenes"],engine,phase,available)
    p["video_engine"]=engine
    if p.get("cinematic_direction_version")==2:
        from cinematic_direction import compile_prompt,validate_bible
        from settings_db import persist_prompts
        bible=validate_bible(original.get("continuity_bible"))
        plan["continuity_bible"]=bible
        for s,edited in zip(plan["scenes"],review["scenes"]):
            full=compile_prompt(s,p,bible,s["video_engine"])
            if p.get("opening_reference") and s["id"]=="shot_001":full+="\nUse the supplied opening image as the initial visible state. Preserve its subject, layout and identity."
            # Preserve user edits as additional directions, never discard mandatory fields.
            edited_prompt=edited.get("prompt","")
            if edited_prompt!=edited.get("compiled_prompt",edited_prompt):s["prompt_override"]=edited_prompt
            if s.get("prompt_override"):full+="\nUSER REVIEW NOTES: "+s["prompt_override"]
            s["compiled_prompt"]=full;s["prompt"]=full
    for s,seed in zip(plan["scenes"],seeds):
        s["seed"]=seed;s["provenance"]="Local Phosphene "+s["video_engine"]+" generated footage"
        s["rights"]="AI-generated; editorial disclosure and rights require review"
    plan["timing_status"]="STT_SEGMENT_ALIGNED"
    if p.get("cinematic_direction_version")==2: persist_prompts(d.name,hashobj(plan),plan["scenes"],engine,bible)
    key=phase+"-"+hashobj([engine,plan,p["audio"]["sha256"],p["video"]])[:16]
    take=d/"takes"/key
    take.mkdir(parents=True,exist_ok=True)
    p["audio"]["master"]="../../"+p["audio"]["master"]
    if p.get("opening_reference"):p["opening_reference"]["path"]="../../"+p["opening_reference"]["path"]
    if p["captions"].get("burn"):p["captions"]["burn"]="../../"+p["captions"]["burn"]
    p["captions"]["selectable_srt"]=["../../"+x for x in p["captions"]["selectable_srt"]]
    if phase=="draft":p["video"]["resolution"]=[360,640] if p["video"]["orientation"]=="vertical" else [640,360]
    else:p["video"]["resolution"]=None
    p["provider"]=adapter_config(ADAPTER)
    save_json(take/"project.json",p);save_json(take/"scene_manifest.json",plan)
    save_json(d/"active_take.json",{"key":key,"phase":phase,"engine":engine})
    save_json(d/"review.json",plan)
    return take,key,plan
