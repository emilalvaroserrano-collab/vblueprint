#!/usr/bin/env python3
"""Manifest-driven FFmpeg renderer. Python 3.10+, FFmpeg + ffprobe; no pip deps."""
import argparse, hashlib, json, math, os, re, shlex, shutil, subprocess, sys, tempfile
from fractions import Fraction
from pathlib import Path


def fail(msg): raise SystemExit(msg)
def run(args, **kwargs):
    return subprocess.run([str(x) for x in args], check=True, **kwargs)
def probe(p):
    return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(p)], text=True))
def duration(p): return float(probe(p)['format']['duration'])
def hashfile(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()
def hashobj(x): return hashlib.sha256(json.dumps(x,sort_keys=True).encode()).hexdigest()
def dump(p,x): p.write_text(json.dumps(x,indent=2,ensure_ascii=False)+'\n')
def need(p):
    if not p.is_file(): fail(f'Missing input: {p}')
    return p
def stream(p,kind):
    if not any(s['codec_type']==kind for s in probe(p)['streams']): fail(f'No {kind} stream: {p}')
def srt_cues(p):
    pat=r'(\d\d:\d\d:\d\d[,.]\d{3})\s*-->\s*(\d\d:\d\d:\d\d[,.]\d{3})'
    def sec(s):
        a,b,c=s.replace(',','.').split(':'); return int(a)*3600+int(b)*60+float(c)
    return [(sec(a),sec(b)) for a,b in re.findall(pat,p.read_text(encoding='utf-8-sig'))]

def validate_cinematic(s):
    """Validate direction metadata, not visual realism or provider compliance."""
    def require(obj, keys, prefix=''):
        for k in keys:
            val=obj.get(k) if isinstance(obj,dict) else None
            if not isinstance(val,str) or not val.strip() or 'REPLACE_WITH_' in val.upper():
                fail(f'Incomplete cinematic direction: {s.get("id")} {prefix}{k}')
    require(s, ('narration_anchor','scene_type','narrative_function','emotional_beat','visual_action','quality_target','negative_prompt','prompt'))
    require(s.get('cinematography'), ('shot_size','camera_angle','lens','camera_movement','framing','focus','lighting','color_grade','transition_out'), 'cinematography.')
    require(s.get('continuity'), ('references','start_state','end_state'), 'continuity.')
    require(s.get('sound_design'), ('ambience','sfx','music_direction'), 'sound_design.')

def main():
    a=argparse.ArgumentParser(); a.add_argument('project',type=Path); a.add_argument('--check',action='store_true'); a.add_argument('--generate-only',action='store_true'); a.add_argument('--assemble-only',action='store_true'); args=a.parse_args()
    if sum([args.check,args.generate_only,args.assemble_only])>1: fail('Choose one mode.')
    for t in ('ffmpeg','ffprobe'):
        if not shutil.which(t): fail(f'Missing dependency: {t}')
    cfg=json.loads(need(args.project.resolve()).read_text()); root=args.project.resolve().parent
    def path(p): return (root/Path(p).expanduser()).resolve()
    for k in ('topic','content_purpose','target_audience','language'):
        if not isinstance(cfg.get(k),str) or not cfg[k].strip(): fail(f'Fill {k} in project configuration.')
    v=cfg['video']; orientation=v['orientation']; standard={'vertical':(1080,1920),'landscape':(1920,1080)}
    if orientation not in standard: fail('orientation must be vertical or landscape')
    w,h=v.get('resolution') or standard[orientation]; fps=v.get('fps',30)
    if not all(type(x)==int and x>0 for x in (w,h,fps)) or w%2 or h%2: fail('Resolution must be positive even integers; FPS must be a positive integer')
    if w*standard[orientation][1]!=h*standard[orientation][0]: fail('Resolution must match 9:16 or 16:9 orientation')
    if v.get('fit','cover') not in ('cover','contain'): fail('fit must be cover or contain')
    au=cfg['audio']; master=need(path(au['master'])); stream(master,'audio'); dur=duration(master); expected=cfg.get('duration_seconds'); tolerance=float(cfg.get('duration_tolerance_seconds',0.25))
    if not math.isfinite(dur) or dur<=0: fail('Invalid master duration')
    if expected is not None and abs(dur-float(expected))>tolerance: fail(f'Master audio {dur:.3f}s differs from target {expected}s; revise recording, never silently speed or truncate.')
    if au.get('sha256') and hashfile(master)!=au['sha256']: fail('Master audio checksum mismatch')
    total=round(dur*fps); manifest=need(path(cfg['scene_manifest'])); m=json.loads(manifest.read_text()); scenes=m['scenes']
    if not scenes: fail('No scenes in manifest')
    if abs(float(scenes[0]['start']))>1e-5 or abs(float(scenes[-1]['end'])-dur)>0.005: fail('Scene plan must start at zero and end at actual master duration')
    prev=0.; ids=set(); rows=[]; output=path(cfg.get('output_dir','output')); output.mkdir(parents=True,exist_ok=True)
    for s in scenes:
        sid=s['id']; start=float(s['start']); end=float(s['end']); n=round(end*fps)-round(start*fps)
        if not re.fullmatch(r'[A-Za-z0-9_-]+',sid) or sid in ids: fail(f'Invalid or repeated scene ID: {sid}')
        if abs(start-prev)>1e-5 or n<=0: fail(f'Gap, overlap or empty scene: {sid}')
        if s['media_type'] not in ('video','image'): fail(f'Unsupported media type: {sid}')
        if cfg.get('creative',{}).get('require_cinematic_direction',False): validate_cinematic(s)
        if cfg.get('cinematic_direction_version')==2:
            from cinematic_direction import validate
            validate(s.get('direction'),end-start)
        if not s.get('provenance') or not s.get('rights'): fail(f'Asset provenance and rights required: {sid}')
        continuity=s.get('continuity',{}); mode=continuity.get('mode','hard_cut')
        if mode not in ('hard_cut','continue'): fail(f'Invalid continuity mode: {sid}')
        if mode=='continue':
            if not rows or continuity.get('previous_scene_id')!=rows[-1][0]['id']: fail(f'Continuation must reference immediate previous scene: {sid}')
            if s['media_type']!='video': fail(f'Continuation requires moving video: {sid}')
            if rows[-1][0].get('label'): fail(f'Continuation from a visibly labeled shot requires a clean source cut first: {sid}')
        elif continuity.get('previous_scene_id'): fail(f'Hard cut must not declare a previous scene reference: {sid}')
        ids.add(sid); prev=end; rows.append((s,n,path(s['asset'])))
    c=cfg.get('captions',{}); burn=path(c['burn']) if c.get('burn') else None; tracks=[path(p) for p in c.get('selectable_srt',[])]
    if c.get('enabled',True) and not burn and not tracks: fail('Captions enabled but no caption file supplied')
    if not c.get('enabled',True): burn=None; tracks=[]
    for p in ([burn] if burn else [])+tracks:
        need(p)
        if p.suffix.lower() not in ('.srt','.ass'): fail(f'Unsupported caption format: {p}')
        if p in tracks and p.suffix.lower()!='.srt': fail('Selectable caption tracks must be SRT')
        if p.suffix.lower()=='.srt':
            cues=srt_cues(p)
            if not cues or any(x<0 or y<=x or y>dur+0.05 for x,y in cues) or any(a[1]>b[0]+0.001 for a,b in zip(cues,cues[1:])): fail(f'Invalid/overlapping/out-of-range SRT cues: {p}')
    layers=[]
    for layer in au.get('layers',[]):
        p=need(path(layer['path'])); stream(p,'audio'); gain=float(layer.get('gain',0.1))
        if not math.isfinite(gain) or not 0<=gain<=1: fail('Layer gain must be 0..1')
        layers.append((p,gain,bool(layer.get('loop',False))))
    if burn:
        filters=subprocess.check_output(['ffmpeg','-hide_banner','-filters'],stderr=subprocess.STDOUT,text=True)
        if not re.search(r'\bsubtitles\s+V',filters): fail('FFmpeg lacks libass subtitles support')
    enc=v.get('encoder','libx264'); encoders=subprocess.check_output(['ffmpeg','-hide_banner','-encoders'],stderr=subprocess.STDOUT,text=True)
    if not re.search(r'\b'+re.escape(enc)+r'\s',encoders): fail(f'Encoder unavailable: {enc}')
    encargs=v.get('encoder_args',['-preset','fast','-crf','20'] if enc=='libx264' else ['-b:v','8M'])
    provider=cfg.get('provider',{}); missing=[]
    for s,n,p in rows:
        if not p.is_file(): missing.append(s['id'])
        else: stream(p,'video')
    print(f'PLAN: {cfg["topic"]} | {orientation} {w}x{h} @ {fps}fps | {dur:.3f}s | {len(rows)} scenes | {len(missing)} missing assets',flush=True)
    if args.check:
        print('Missing assets:', ', '.join(missing) or 'none'); print('Timeline/config checks passed; editorial review not performed.'); return
    cache=output/'cache'; cache.mkdir(exist_ok=True); ledger=[]; clips=[]
    refs=output/'continuity'; refs.mkdir(exist_ok=True)
    visual_qa=cfg.get('visual_qa',{}); qa_results=[]
    for index,(s,n,p) in enumerate(rows):
        sid=s['id']; continuity=s.get('continuity',{}); mode=continuity.get('mode','hard_cut'); reference=None; reference_hash=None
        if mode=='continue':
            previous=clips[-1]; previous_id=rows[index-1][0]['id']; previous_frames=rows[index-1][1]
            reference=refs/f'{previous.stem}-last.png'
            # Select the exact last frame after timeline trimming, aspect normalization and FPS conversion.
            run(['ffmpeg','-v','error','-y','-i',previous,'-vf',f'select=eq(n\\,{previous_frames-1})','-frames:v','1','-threads','1',reference])
            need(reference); reference_hash=hashfile(reference)
        if index==0 and cfg.get('opening_reference'):
            asset=cfg['opening_reference']
            reference=need(path(asset['path']))
            reference_hash=hashfile(reference)
            if reference_hash!=asset['sha256']: fail('Opening reference checksum mismatch')
        if s.get('video_engine') is not None:
            from model_router import PRESETS
            engine=s.get('video_engine')
            if engine not in PRESETS or s.get('video_quality') not in set(sum((list(v) for v in PRESETS[engine].values()),[])):
                fail('Invalid scene engine or preset: '+sid)
        adapter=provider.get('i2v_argv',[]) if reference else provider.get('argv',[])
        sidecar=p.with_name(p.name+'.continuity.json')
        request_hash=hashobj([s,reference_hash,w,h,fps,n,adapter]) if reference else None
        if reference and p.is_file():
            recorded=json.loads(sidecar.read_text()) if sidecar.is_file() else {}
            valid=(recorded.get('reference_sha256')==reference_hash and recorded.get('request_sha256')==request_hash and recorded.get('asset_sha256')==hashfile(p))
            # Manually produced clips may explicitly attest to the exact input reference.
            if not sidecar.is_file():
                valid=(continuity.get('reference_sha256')==reference_hash and continuity.get('asset_sha256')==hashfile(p))
            if not valid: fail(f'Stale or unverified continuation {sid}; move the old asset/sidecar aside and regenerate with the current reference. Expected reference SHA256: {reference_hash}')
        if not p.is_file():
            if args.assemble_only or not adapter: fail(f'Missing asset {sid}; supply asset or configure provider.{"i2v_argv" if reference else "argv"}. No placeholder generated.')
            if reference and not any('{start_image}' in str(x) for x in adapter): fail(f'I2V adapter must consume {{start_image}}: {sid}')
            p.parent.mkdir(parents=True,exist_ok=True)
            ctx=dict(s); ctx.update(output=str(p),outdir=str(p.parent),width=w,height=h,fps=fps,orientation=orientation,aspect_ratio='9:16' if orientation=='vertical' else '16:9',seconds=math.ceil(n/fps),topic=cfg['topic'],purpose=cfg['content_purpose'],start_image=str(reference) if reference else '',reference_sha256=reference_hash or '',previous_scene_id=continuity.get('previous_scene_id') or '')
            cmd=[str(x).format_map(ctx) for x in adapter]
            print(f'GENERATE {sid} ({mode})',flush=True); run(cmd,timeout=float(provider.get('timeout_seconds',1800)),cwd=root)
            need(p); stream(p,'video')
            if reference: dump(sidecar,{'reference_sha256':reference_hash,'request_sha256':request_hash,'asset_sha256':hashfile(p)})
        if visual_qa.get('required'):
            from cinematic_qa import review_clip
            from settings_db import persist_prompts
            from copy import deepcopy
            actual_scene=deepcopy(s); audit=p.with_suffix('.qa-revision.json')
            if audit.is_file():
                saved=json.loads(audit.read_text())
                if saved.get('asset_sha256')==hashfile(p):actual_scene=saved['scene']
            qa_ref=reference
            if qa_ref is None and index:
                prev=clips[-1];qa_ref=refs/(prev.stem+'-qa-last.png')
                if not qa_ref.is_file():
                    run(['ffmpeg','-v','error','-y','-i',prev,'-vf',f'select=eq(n\\,{rows[index-1][1]-1})','-frames:v','1','-threads','1',qa_ref])
            report=review_clip(p,actual_scene,n/fps,qa_ref,visual_qa['model'],output/'scene_qa')
            if report['verdict']=='fail' and adapter and not args.assemble_only and visual_qa.get('max_regenerations',0)>0 and not audit.exists():
                # Keep original failed take and prompt; repair only the defective scene.
                correction=report.get('correction','').strip()
                if not correction:fail(f'QA rejected {sid} without actionable correction; review required.')
                rejected=output/'rejected';rejected.mkdir(exist_ok=True)
                bad=rejected/(sid+'-'+hashfile(p)[:16]+p.suffix)
                p.replace(bad)
                actual_scene['prompt']=s['prompt']+'\nQA CORRECTION: '+correction
                actual_scene['seed']=1+(s['seed']+104729)%2147483646
                pid=root.name if re.fullmatch(r'[a-f0-9]{32}',root.name) else root.parent.parent.name
                persist_prompts(pid,hashobj(actual_scene),[actual_scene],s.get('video_engine',cfg.get('video_engine','ltx')),m.get('continuity_bible',{}))
                ctx=dict(actual_scene);ctx.update(output=str(p),outdir=str(p.parent),width=w,height=h,fps=fps,orientation=orientation,aspect_ratio='9:16' if orientation=='vertical' else '16:9',seconds=math.ceil(n/fps),topic=cfg['topic'],purpose=cfg['content_purpose'],start_image=str(reference) if reference else '',reference_sha256=reference_hash or '',previous_scene_id=continuity.get('previous_scene_id') or '')
                print(f'REGENERATE {sid} after sampled visual QA',flush=True)
                run([str(x).format_map(ctx) for x in adapter],timeout=float(provider.get('timeout_seconds',1800)),cwd=root)
                need(p);stream(p,'video')
                dump(audit,{'asset_sha256':hashfile(p),'scene':actual_scene})
                if reference:dump(sidecar,{'reference_sha256':reference_hash,'request_sha256':request_hash,'asset_sha256':hashfile(p)})
                report=review_clip(p,actual_scene,n/fps,qa_ref,visual_qa['model'],output/'scene_qa')
            qa_results.append(report)
            dump(output/'scene_qa_summary.json',qa_results)
            if report['verdict']!='sampled_pass':
                fail(f'Visual QA {report["verdict"]} for {sid}; review evidence in output/scene_qa. Final assembly blocked.')
        digest=hashfile(p); ledger.append({'scene':sid,'asset':str(p),'sha256':digest,'provenance':s['provenance'],'rights':s['rights'],'label':s.get('label',''),'continuity_mode':mode,'previous_scene_id':continuity.get('previous_scene_id'),'start_image':str(reference) if reference else None,'start_image_sha256':reference_hash,'engine':s.get('video_engine'),'quality':s.get('video_quality')})
        fit=s.get('fit',v.get('fit','cover')); d=n/fps
        if fit=='cover': vf=f'scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}'
        elif fit=='contain': vf=f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black'
        else: fail(f'Invalid fit: {sid}')
        key=hashobj([digest,s,n,w,h,fps,enc,encargs,hashfile(Path(__file__).resolve())]); out=cache/f'{sid}-{key[:20]}.mp4'; clips.append(out)
        if out.exists():
            try:
                if abs(duration(out)-d)<=1/fps+0.01 and int(next(x for x in probe(out)['streams'] if x['codec_type']=='video').get('nb_frames',0))==n: continue
            except (subprocess.CalledProcessError,ValueError,KeyError): pass
        offset=float(s.get('source_offset_seconds',0)); extra=[]; hold=0
        if not math.isfinite(offset) or offset<0: fail(f'Invalid source offset: {sid}')
        if s['media_type']=='image': extra=['-loop','1','-framerate',str(fps)]
        else:
            available=duration(p)-offset
            if available<=0: fail(f'Source offset exceeds media length: {sid}')
            hold=max(0,d-available)
            if hold>float(v.get('max_freeze_seconds',0.25))+1/fps: fail(f'Clip {sid} short by {hold:.2f}s; supply longer footage or explicitly raise freeze allowance')
            if offset: extra=['-ss',str(offset)]
        filters=f'{vf},setsar=1,fps={fps},format=yuv420p'
        if hold>0: filters+=f',tpad=stop_mode=clone:stop_duration={hold+1/fps:.6f}'
        # Optional visible provenance label. Use textfile to avoid filter escaping arbitrary text.
        if s.get('label'):
            labelpath=cache/f'{sid}-{key[:20]}.txt'; labelpath.write_text(s['label']); filters+=f",drawtext=textfile='{labelpath.name}':expansion=none:fontsize={max(16,round(h*0.022))}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=6:x=w-tw-w*0.04:y=h*0.04"
        tmp=out.with_suffix('.tmp.mp4'); run(['ffmpeg','-hide_banner','-loglevel','error','-y',*extra,'-i',p,'-vf',filters,'-an','-frames:v',str(n),'-c:v',enc,*encargs,'-pix_fmt','yuv420p',tmp],cwd=cache); tmp.replace(out)
        if abs(duration(out)-d)>1/fps+0.01 or int(next(x for x in probe(out)['streams'] if x['codec_type']=='video').get('nb_frames',0))!=n: fail(f'Rendered scene frame count/duration mismatch: {sid}')
    dump(output/'asset_ledger.json',ledger)
    if args.generate_only: print('Asset generation and scene normalization complete; no final render requested.'); return
    concat=cache/'concat.txt'; concat.write_text(''.join(f"file '{p.name}'\n" for p in clips)); visual=cache/'visual.mp4'
    run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','concat','-safe','0','-i',concat,'-c','copy',visual])
    cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-i',visual,'-i',master]; filters=[]
    for p,g,loop in layers: cmd+=(['-stream_loop','-1'] if loop else [])+['-i',p]
    for p in tracks: cmd+=['-i',p]
    if burn:
        name='burn'+burn.suffix.lower(); shutil.copyfile(burn,cache/name)
        style=f"FontName=Arial,FontSize={20 if orientation=='vertical' else 18},Outline=2,Shadow=0,Alignment=2,MarginV={round(288*(0.15 if orientation=='vertical' else 0.07))},MarginL=24,MarginR=24"
        sub=f"subtitles='{name}'"+(f":force_style='{style}'" if burn.suffix.lower()=='.srt' else '')
        filters.append(f'[0:v]{sub}[v]')
    if layers:
        for i,(p,g,loop) in enumerate(layers,2): filters.append(f'[{i}:a]volume={g}[a{i}]')
        filters.append('[1:a]'+''.join(f'[a{i}]' for i in range(2,2+len(layers)))+f'amix=inputs={1+len(layers)}:duration=first:normalize=0,alimiter=limit=0.97[a]')
    if filters: cmd+=['-filter_complex',';'.join(filters)]
    cmd+=['-map','[v]' if burn else '0:v:0','-map','[a]' if layers else '1:a:0']
    if layers and au.get('keep_master_track',True): cmd+=['-map','1:a:0']
    for i in range(2+len(layers),2+len(layers)+len(tracks)): cmd+=['-map',f'{i}:s:0']
    cmd+=(['-c:v',enc,*encargs,'-pix_fmt','yuv420p'] if burn else ['-c:v','copy'])+['-c:a','aac','-b:a','192k']
    if tracks: cmd+=['-c:s','mov_text']
    final=output/'final.mp4'; tmp=output/'final.tmp.mp4'; cmd+=['-t',f'{total/fps:.9f}','-movflags','+faststart',tmp]; run(cmd,cwd=cache)
    info=probe(tmp); vs=next(s for s in info['streams'] if s['codec_type']=='video'); actual=float(info['format']['duration']); audio_count=sum(s['codec_type']=='audio' for s in info['streams']); sub_count=sum(s['codec_type']=='subtitle' for s in info['streams'])
    if [vs['width'],vs['height']]!=[w,h] or Fraction(vs['avg_frame_rate'])!=fps or abs(actual-dur)>max(0.1,2/fps) or audio_count<1 or sub_count!=len(tracks): fail('Final technical QA failed; temporary file retained.')
    run(['ffmpeg','-v','error','-xerror','-i',tmp,'-f','null','-']); tmp.replace(final)
    qa={'sampled_visual_qa':qa_results,'status':'TECHNICAL_AND_SAMPLED_VISUAL_PASS_EDITORIAL_REVIEW_PENDING' if visual_qa.get('required') else 'TECHNICAL_PASS_EDITORIAL_REVIEW_PENDING','topic':cfg['topic'],'purpose':cfg['content_purpose'],'orientation':orientation,'resolution':[w,h],'fps':fps,'target_duration_seconds':expected,'master_duration_seconds':dur,'output_duration_seconds':actual,'scene_count':len(rows),'master_sha256':hashfile(master),'final_sha256':hashfile(final),'audio_tracks':audio_count,'subtitle_tracks':sub_count,'burned_captions':bool(burn),'decode_check':'pass','editorial_checks_pending':['visual relevance and continuity (including first/last frame handoff, motion and absence of resets)','cinematic framing, camera movement, lighting, action realism and source quality','caption accuracy and timing','audio balance and intelligibility','asset rights and disclosure','platform safe zones']}
    dump(output/'qa_report.json',qa); print(json.dumps(qa,indent=2)); print(f'OUTPUT {final}')

if __name__=='__main__': main()
