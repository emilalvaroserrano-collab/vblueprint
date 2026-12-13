#!/usr/bin/env python3
"""Loopback-only static studio, LLM gateway, and trusted local render launcher."""
import os, argparse, copy, io, json, math, re, secrets, shutil, subprocess, sys, threading, zipfile
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit
from llm_gateway import Gateway, PROVIDERS
ROOT=Path(__file__).resolve().parent
TEMPLATE=json.loads((ROOT/'project.template.json').read_text())
SCENE=json.loads((ROOT/'scene_manifest.template.json').read_text())['scenes'][0]
SYSTEM=(ROOT/'VIDEO_SCRIPT_GENERATOR.md').read_text()
CINE=['shot_size','camera_angle','lens','camera_movement','framing','focus','lighting','color_grade','transition_out']
STRINGS=['narration_anchor','scene_type','narrative_function','emotional_beat','visual_action','prompt','quality_target','negative_prompt']
SESSIONS={}; JOB={'status':'idle','log':''}; LOCK=threading.Lock()

def brief(b):
 if not isinstance(b,dict): raise ValueError('Invalid brief')
 p=copy.deepcopy(TEMPLATE)
 for k in ('topic','content_purpose','target_audience','language'):
  v=b.get(k,'');
  if not isinstance(v,str) or not v.strip() or len(v)>4000: raise ValueError('Fill '+k)
  p[k]=v.strip()
 d=b.get('duration_seconds'); fps=b.get('fps',30); ori=b.get('orientation','vertical')
 if type(d) not in (float,int) or not math.isfinite(d) or not 3<=d<=3600: raise ValueError('Duration must be 3–3600 seconds')
 if fps not in (24,25,30,60) or ori not in ('vertical','landscape'): raise ValueError('Invalid orientation/FPS')
 p['duration_seconds']=d; p['video'].update(orientation=ori,fps=fps)
 for k in ('style','tone','platform','call_to_action'):
  if isinstance(b.get(k),str) and b[k].strip(): p['creative'][k]=b[k][:4000]
 p['creative']['format']=p['content_purpose']; p['creative']['scene_duration_seconds']['preferred']=5
 p['llm']={'provider':b.get('provider',''),'model':b.get('model','')}
 return p

def normalize(raw,p,narration=''):
 if not isinstance(raw,dict) or not isinstance(raw.get('scenes'),list) or not raw['scenes']: raise ValueError('Output requires a nonempty scenes array')
 text=raw.get('narration')
 if not isinstance(text,str) or not text.strip(): raise ValueError('Output requires narration')
 if narration and text!=narration: raise ValueError('Model modified supplied narration; retry')
 scenes=[]; prev=0; fps=p['video']['fps']; total=p['duration_seconds']
 def strings(o,keys):
  if not isinstance(o,dict) or any(not isinstance(o.get(k),str) or not o[k].strip() or 'REPLACE_WITH_' in o[k].upper() for k in keys): raise ValueError('Missing required direction fields: '+', '.join(keys))
  return {k:o[k] for k in keys}
 for i,s in enumerate(raw['scenes']):
  if not isinstance(s,dict): raise ValueError('Invalid scene object')
  sid=f'shot_{i+1:03d}'; start=s.get('start'); end=s.get('end')
  if type(start) not in (int,float) or type(end) not in (int,float) or not math.isfinite(start) or not math.isfinite(end) or abs(start-prev)>1e-5 or round(end*fps)<=round(start*fps) or end>total+1e-5: raise ValueError(f'Invalid provisional timeline at {sid}')
  row=copy.deepcopy(SCENE); row.update(strings(s,STRINGS)); row.update(id=sid,start=start,end=end,chapter=str(s.get('chapter','Main')),asset=f'assets/{sid}.mp4',media_type='video',source_offset_seconds=0,fit='cover',provenance='',rights='',label='',seed=i+1)
  row['cinematography']=strings(s.get('cinematography'),CINE); c=s.get('continuity'); row['continuity']=strings(c,['references','start_state','end_state'])
  mode=c.get('mode');
  if mode not in ('hard_cut','continue') or (not i and mode!='hard_cut'): raise ValueError(f'Invalid continuity mode at {sid}')
  row['continuity'].update(mode=mode,previous_scene_id=f'shot_{i:03d}' if mode=='continue' else None)
  row['sound_design']=strings(s.get('sound_design'),['ambience','sfx','music_direction'])
  if 'direction' in s:
   from cinematic_direction import validate
   row['direction']=validate(s['direction'],end-start)
   if isinstance(s.get('compiled_prompt'),str): row['compiled_prompt']=s['compiled_prompt']
   if isinstance(s.get('prompt_override'),str): row['prompt_override']=s['prompt_override']
  if mode=='continue':
   suffix=' Begin from the supplied exact final frame of the preceding normalized clip; continue the unfinished motion without resetting identity, props, lighting or camera pose.'
   if suffix not in row['prompt']: row['prompt']+=suffix
  ori=p['video']['orientation']; suffix=f' Target {p["creative"]["style"]}, {"1080x1920 portrait 9:16" if ori=="vertical" else "1920x1080 landscape 16:9"}, {fps} FPS, native Full HD or higher if supported.'
  if suffix not in row['prompt']: row['prompt']+=suffix
  scenes.append(row); prev=end
 if abs(prev-total)>1e-5: raise ValueError('Final scene must end at requested duration')
 return {'narration':text,'timing_status':'PROVISIONAL_UNALIGNED','continuity_bible':raw.get('continuity_bible',{}),'scenes':scenes}

def generate(b,g):
 p=brief(b); narration=b.get('narration','')
 if not isinstance(narration,str) or len(narration)>100000: raise ValueError('Invalid supplied narration')
 schema={'narration':'complete spoken script (preserve provided narration exactly)','continuity_bible':{},'scenes':[SCENE]}
 prompt='Return exactly one JSON object, no markdown. Plan provisional contiguous scene times starting at zero and ending exactly at requested duration. Include every nonempty cinematic field in schema; asset paths, rights and IDs are assigned by the app. Never claim source verification or actual audio alignment.\nPROJECT:\n'+json.dumps(p,ensure_ascii=False)+'\nSUPPLIED NARRATION (if any):\n'+narration+'\nOUTPUT SHAPE (replace all placeholders; repeat scenes as needed):\n'+json.dumps(schema,ensure_ascii=False)
 # No automatic paid retries; errors are visible to user.
 result=g.chat(b['model'],SYSTEM,prompt).strip()
 if result.startswith('```'): result=re.sub(r'^```(?:json)?\s*|\s*```$','',result,flags=re.I)
 try: raw=json.loads(result)
 except ValueError: raise ValueError('Model did not return valid JSON; try another model or shorter duration') from None
 return {'project':p,'plan':normalize(raw,p,narration)}

def export(b):
 p=brief(b['brief']); plan=normalize(b['plan'],p,b['brief'].get('narration',''))
 # Draft cannot accidentally render before real narration, sources and timings are verified.
 data=io.BytesIO()
 with zipfile.ZipFile(data,'w',zipfile.ZIP_DEFLATED) as z:
  z.writestr('project.json',json.dumps(p,indent=2,ensure_ascii=False)); z.writestr('scene_manifest.json',json.dumps({'timing_status':plan['timing_status'],'scenes':plan['scenes']},indent=2,ensure_ascii=False)); z.writestr('narration.txt',plan['narration']); z.writestr('continuity_bible.json',json.dumps(plan['continuity_bible'],indent=2,ensure_ascii=False)); z.writestr('README.txt','DRAFT: Generate/record narration.wav, align actual words and scene times, acquire assets, verify rights/provenance, configure trusted video adapters, add real captions, then run renderer. Timings are provisional. No media was generated.\n')
 return data.getvalue()

class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args): pass
 def reply(self,status,data,ctype='application/json',extra=None):
  if not isinstance(data,bytes): data=json.dumps(data,ensure_ascii=False).encode()
  self.send_response(status); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(data))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self' blob:; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'")
  for k,v in (extra or {}).items(): self.send_header(k,v)
  self.end_headers(); self.wfile.write(data)
 def allowed_hosts(self):
  port=self.server.server_port
  return {f'127.0.0.1:{port}',f'localhost:{port}'}|set(os.environ.get('FRAMECRAFT_ALLOWED_HOSTS','').split())
 def allowed_origins(self):
  return {scheme+h for h in self.allowed_hosts() for scheme in ('http://','https://')}|{x for x in os.environ.get('FRAMECRAFT_ALLOWED_ORIGINS','').split() if x.startswith('https://')}
 def guard(self,post=False):
  if self.headers.get('Host','') not in self.allowed_hosts(): raise ValueError('Host rejected')
  origin=self.headers.get('Origin')
  if (post or origin) and origin not in self.allowed_origins(): raise ValueError('Origin rejected')
 def end_headers(self):
  origin=self.headers.get('Origin')
  if origin and origin in self.allowed_origins():
   self.send_header('Access-Control-Allow-Origin',origin)
   self.send_header('Vary','Origin')
   self.send_header('Access-Control-Expose-Headers','Content-Length,Content-Range,Accept-Ranges,Content-Disposition')
  super().end_headers()
 def do_OPTIONS(self):
  try:
   self.guard(True)
   self.send_response(204)
   self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
   self.send_header('Access-Control-Allow-Headers','Content-Type, X-Session, Range')
   self.send_header('Access-Control-Allow-Private-Network','true')
   self.send_header('Access-Control-Max-Age','300')
   self.end_headers()
  except ValueError as e: self.reply(403,{'error':str(e)})
 def do_GET(self):
  try:
   self.guard(); path=urlsplit(self.path).path
   if path in ('/','/app.js','/style.css'):
    f=ROOT/'web'/('index.html' if path=='/' else path[1:]); self.reply(200,f.read_bytes(),{'/':'text/html; charset=utf-8','/app.js':'text/javascript; charset=utf-8','/style.css':'text/css; charset=utf-8'}[path]); return
   if path=='/api/config': self.reply(200,{'providers':[{'id':k,'name':v[0],'base':v[1],'env':v[2]} for k,v in PROVIDERS.items()],'default_provider':os.environ.get('AI_PROVIDER','ollama'),'render_project':bool(self.server.render_project),'ffmpeg':bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))}); return
   if path=='/api/video-engines':
    from model_router import capabilities
    self.reply(200,{'engines':capabilities()}); return
   if path=='/api/topic':
    from settings_db import latest_topic, SettingsUnavailable
    try: self.reply(200,latest_topic())
    except SettingsUnavailable as e: self.reply(503,{'error':str(e)})
    return
   if path.startswith('/api/prompt-history/'):
    from settings_db import prompt_history,SettingsUnavailable
    try: self.reply(200,{'revisions':prompt_history(path.rsplit('/',1)[-1])})
    except SettingsUnavailable as e: self.reply(503,{'error':str(e)})
    return
   if path=='/api/settings':
    from settings_db import load, SettingsUnavailable
    try: self.reply(200,load())
    except SettingsUnavailable as e: self.reply(503,{'error':str(e)})
    return
   if path=='/api/tts/voices':
    from ergo_tts import speakers
    try: self.reply(200,{'engine':'ergo-v3-mlx','voices':speakers()})
    except (OSError,ValueError): self.reply(200,{'engine':'ergo-v3-mlx','voices':[],'warning':'Ergo is offline; the engine starts automatically when narration is generated.'})
    return
   if path=='/api/gallery':
    from gallery_gateway import project, clips
    with LOCK: j=dict(JOB)
    pid=j.get('id')
    if not pid:
     items=sorted((ROOT/'productions').glob('*/scene_manifest.json'),key=lambda x:x.stat().st_mtime,reverse=True)
     pid=items[0].parent.name if items else None
    if not pid: self.reply(200,{'status':j.get('status'),'clips':[]}); return
    d=project(pid)
    if (d/'active_take.json').is_file():
     from render_stages import TAKE
     take=json.loads((d/'active_take.json').read_text()); key=take.get('key','')
     if not TAKE.fullmatch(key): raise ValueError('Invalid take')
     t=d/'takes'/key; prefix='/api/take/'+pid+'/'+key+'/'
     rows=clips(t,prefix); final=t/'output/final.mp4'
     self.reply(200,{'id':pid,'take':key,'phase':take['phase'],'status':j.get('status'),'stage':j.get('stage'),'error':j.get('error'),'clips':rows,'video':prefix+'final.mp4' if final.is_file() else None}); return
    rows=clips(d); final=d/'output/final.mp4'
    self.reply(200,{'id':pid,'status':j.get('status'),'stage':j.get('stage'),'error':j.get('error'),'clips':rows,'video':'/api/video/'+pid if final.is_file() else None}); return
   if path=='/api/narration/current':
    from production import PROJECTS,lookup,narration_info
    with LOCK: j=dict(JOB)
    pid=j.get('id')
    if pid:
     self.reply(200,narration_info(lookup(pid))); return
    if j.get('status')=='running':
     self.reply(200,{'ready':False}); return
    candidates=sorted(PROJECTS.glob('*/audio/narration.wav'),key=lambda p:p.stat().st_mtime,reverse=True)
    candidates+=sorted(PROJECTS.glob('*/audio/narration.original'),key=lambda p:p.stat().st_mtime,reverse=True)
    for f in sorted(candidates,key=lambda p:p.stat().st_mtime,reverse=True):
     if not re.fullmatch(r'[a-f0-9]{32}',f.parent.parent.name): continue
     info=narration_info(f.parent.parent)
     if info.get('ready'): self.reply(200,info); return
    self.reply(200,{'ready':False}); return
   if path.startswith('/api/narration/'):
    from production import lookup
    from gallery_gateway import Handler as GalleryHandler
    f=lookup(path.rsplit('/',1)[-1])/'audio/preview.mp3'
    if not f.is_file(): self.reply(404,{'error':'Narration preview not ready'}); return
    GalleryHandler.serve_clip(self,f,'audio/mpeg'); return
   if path.startswith('/api/take/'):
    from gallery_gateway import project, CLIP, Handler as GalleryHandler
    from render_stages import TAKE
    parts=path.split('/')
    if len(parts)!=6 or not TAKE.fullmatch(parts[4]) or not (parts[5]=='final.mp4' or CLIP.fullmatch(parts[5])): raise ValueError('Invalid take asset')
    t=project(parts[3])/'takes'/parts[4]/'output'; f=t/'final.mp4' if parts[5]=='final.mp4' else t/'cache'/parts[5]
    if not f.is_file(): self.reply(404,{'error':'Video not ready'}); return
    GalleryHandler.serve_clip(self,f); return
   if path.startswith('/api/clip/'):
    from gallery_gateway import project, CLIP, Handler as GalleryHandler
    parts=path.split('/')
    if len(parts)!=5 or not CLIP.fullmatch(parts[4]): raise ValueError('Invalid clip')
    f=project(parts[3])/'output/cache'/parts[4]
    if not f.is_file(): self.reply(404,{'error':'Clip not ready'}); return
    GalleryHandler.serve_clip(self,f); return
   if path.startswith('/api/video/'):
    from production import lookup
    f=lookup(path.rsplit('/',1)[-1])/'output/final.mp4'
    if not f.is_file(): self.reply(404,{'error':'Video not ready'}); return
    size=f.stat().st_size; lo=0; hi=size-1; status=200
    header=self.headers.get('Range')
    if header:
     m=re.fullmatch(r'bytes=(\d*)-(\d*)',header)
     if not m or not any(m.groups()): self.reply(416,{'error':'Invalid range'}); return
     if not m[1]: lo=max(0,size-int(m[2]))
     else: lo=int(m[1]); hi=min(hi,int(m[2])) if m[2] else hi
     if not 0<=lo<=hi<size: self.reply(416,{'error':'Invalid range'}); return
     status=206
    self.send_response(status); self.send_header('Content-Type','video/mp4'); self.send_header('Content-Length',str(hi-lo+1)); self.send_header('Accept-Ranges','bytes'); self.send_header('Cache-Control','no-store')
    if status==206: self.send_header('Content-Range',f'bytes {lo}-{hi}/{size}')
    self.end_headers()
    try:
     with f.open('rb') as r:
      r.seek(lo); remaining=hi-lo+1
      while remaining:
       block=r.read(min(remaining,1024*1024))
       if not block: break
       self.wfile.write(block); remaining-=len(block)
    except (BrokenPipeError,ConnectionResetError): pass
    return
   if path=='/api/review':
    with LOCK: pid=JOB.get('id')
    from production import PROJECTS
    candidates=[PROJECTS/pid] if pid else [p.parent for p in sorted(PROJECTS.glob('*/project.json'),key=lambda p:p.stat().st_mtime,reverse=True)]
    for d in candidates:
     if not (d/'project.json').is_file() or not (d/'narration.txt').is_file(): continue
     p=json.loads((d/'project.json').read_text()); m=json.loads((d/('review.json' if (d/'review.json').is_file() else 'scene_manifest.json')).read_text())
     m['narration']=(d/'narration.txt').read_text()
     b={k:p[k] for k in ('topic','content_purpose','target_audience','language','duration_seconds')}; b.update(p['llm'],orientation=p['video']['orientation'],fps=p['video']['fps'],narration=m['narration'])
     self.reply(200,{'id':d.name,'plan':m,'brief':b}); return
    self.reply(200,{}); return
   if path=='/api/job':
    with LOCK: data=dict(JOB)
    if data.get('status') in ('idle','failed'):
     from production import PROJECTS
     candidates=[PROJECTS/data['id']] if data.get('id') else sorted(PROJECTS.glob('*'),key=lambda x:x.stat().st_mtime,reverse=True)
     for d in candidates:
      if not re.fullmatch(r'[a-f0-9]{32}',d.name) or (d/'project.json').exists(): continue
      if any((d/'audio'/name).is_file() for name in ('narration.original','narration.wav')):
       data['retry_id']=d.name; break
    self.reply(200,data); return
   self.reply(404,{'error':'Not found'})
  except ValueError as e: self.reply(400,{'error':str(e)})
 def do_POST(self):
  try:
   self.guard(True)
   path=urlsplit(self.path).path
   if path=='/api/reference':
    from reference_assets import upload
    with LOCK: g=SESSIONS.get(self.headers.get('X-Session'))
    if not g: raise ValueError('Connect provider before uploading')
    self.reply(200,upload(self)); return
   if path=='/api/audio':
    from production import upload
    with LOCK: g=SESSIONS.get(self.headers.get('X-Session'))
    if not g: raise ValueError('Connect provider before uploading')
    self.reply(200,upload(self)); return
   if self.headers.get('Content-Type','').split(';')[0]!='application/json': raise ValueError('Expected application/json')
   n=int(self.headers.get('Content-Length','0'))
   if not 0<n<=2*1024*1024: raise ValueError('Invalid request size')
   b=json.loads(self.rfile.read(n)); path=urlsplit(self.path).path
   if path=='/api/topic':
    from settings_db import save_topic,SettingsUnavailable
    try: self.reply(200,save_topic(b.get('topic')))
    except SettingsUnavailable as e: self.reply(503,{'error':str(e)})
    return
   if path=='/api/settings':
    from settings_db import save, sanitize, save_credential, SettingsUnavailable
    clean=sanitize(b.get('settings'))
    provider=clean['provider']; base=clean['base']
    key=b.get('key','')
    if not isinstance(key,str) or len(key)>8192 or any(c in key for c in ('\r','\n','\0')): raise ValueError('Invalid credential')
    if not key:
     with LOCK: g=SESSIONS.get(b.get('token'))
     if g and g.provider==provider and g.base==base: key=getattr(g,'explicit_key','')
    try: result=save(clean)
    except SettingsUnavailable as e: self.reply(503,{'error':str(e)}); return
    if key: save_credential(provider,base,key)
    self.reply(200,result); return
   if path=='/api/connect':
    from settings_db import validate_provider,get_credential
    provider=b['provider']; base=validate_provider(provider,b.get('base','')); explicit=b.get('key','')
    if not isinstance(explicit,str) or len(explicit)>8192 or any(c in explicit for c in ('\r','\n','\0')): raise ValueError('Invalid credential')
    g=Gateway(provider,base,explicit or get_credential(provider,base)); g.explicit_key=explicit
    token=secrets.token_urlsafe(32)
    # Verify model discovery if possible; some custom gateways do not implement listing.
    try: models=g.models(); warning=''
    except ValueError as e: models=[]; warning=str(e)+'; manual model entry remains available (connection unverified).'
    with LOCK:
     if len(SESSIONS)>=32: SESSIONS.pop(next(iter(SESSIONS)))
     SESSIONS[token]=g
    self.reply(200,{'token':token,'models':models,'warning':warning}); return
   if path=='/api/produce-stream':
    from production import pipeline
    with LOCK:
     g=SESSIONS.get(b.get('token'))
     if not g or g.provider!=b.get('provider'): raise ValueError('Connect selected provider first')
     if JOB['status']=='running': raise ValueError('A production is already running')
     JOB.clear(); JOB.update(status='running',log='',stage='Starting')
    self.send_response(200); self.send_header('Content-Type','application/x-ndjson; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Connection','close'); self.end_headers()
    connected=True
    def emit(kind,**data):
     nonlocal connected
     with LOCK:
      if kind=='stage': JOB['stage']=data['text']
      if kind=='production': JOB['id']=data['id']
     if connected:
      try: self.wfile.write((json.dumps({'type':kind,**data},ensure_ascii=False)+'\n').encode()); self.wfile.flush()
      except (BrokenPipeError,ConnectionResetError,OSError): connected=False
    def log(line):
     with LOCK: JOB['log']=(JOB['log']+line)[-60000:]
    try:
     result=pipeline(b,g,emit,log)
     with LOCK: JOB.update(result)
     emit('done',**result)
    except Exception as e:
     msg=str(e) if isinstance(e,ValueError) else type(e).__name__+': '+str(e)[:500]
     with LOCK: JOB.update(status='failed',error=msg)
     emit('error',text=msg)
    return
   if path=='/api/generate':
    with LOCK: g=SESSIONS.get(b.get('token'))
    if not g or g.provider!=b.get('provider'): raise ValueError('Connect selected provider first')
    self.reply(200,generate(b,g)); return
   if path=='/api/export': self.reply(200,export(b),'application/zip',{'Content-Disposition':'attachment; filename="video-project.zip"'}); return
   if path=='/api/render-stage':
    from gallery_gateway import project
    from render_stages import prepare
    d=project(b.get('id','')); phase=b.get('phase'); engine=b.get('engine','ltx')
    with LOCK:
     if JOB['status']=='running': raise ValueError('A production is already running')
     from model_router import capabilities
     take,key,_=prepare(d,phase,engine,b.get('plan'),available=capabilities())
     JOB.clear(); JOB.update(id=d.name,status='running',phase=phase,take=key,stage='Rendering '+phase,log='')
    def stage_worker():
     try:
      with subprocess.Popen([sys.executable,'-u',str(ROOT/'render_video.py'),str(take/'project.json')],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as proc:
       for line in proc.stdout:
        with LOCK: JOB['log']=(JOB['log']+line)[-60000:]
       code=proc.wait()
      with LOCK:
       JOB.update(status=('draft_complete' if phase=='draft' else 'complete') if code==0 else 'failed',stage=(phase+' assembly complete') if code==0 else phase+' renderer stopped',exit_code=code)
       if code==0: JOB['video']='/api/take/'+d.name+'/'+key+'/final.mp4'
       else: JOB['error']='Renderer stopped; inspect production log'
     except Exception as e:
      with LOCK: JOB.update(status='failed',error=str(e))
    threading.Thread(target=stage_worker,daemon=True).start(); self.reply(202,{'status':'running','id':d.name,'take':key}); return
   if path=='/api/resume':
    from gallery_gateway import project
    d=project(b.get('id','')); cfg=d/'project.json'
    if not cfg.is_file(): raise ValueError('Saved production configuration missing')
    if (d/'output/final.mp4').is_file(): raise ValueError('Production already complete')
    config=json.loads(cfg.read_text())
    from production import ADAPTER
    args=[sys.executable,str(ADAPTER),'--output','{output}','--seconds','{seconds}','--aspect','{aspect_ratio}','--seed','{seed}']
    expected={'argv':args+['--prompt={prompt}'],'i2v_argv':args+['--start-image','{start_image}','--prompt={prompt}'],'timeout_seconds':3800}
    from model_router import adapter_config
    variants=[expected,adapter_config(ADAPTER)]
    for engine,quality in (('ltx','quick'),('h3','draft')):
     ext=args+['--engine',engine,'--quality',quality]
     variants.append({'argv':ext+['--prompt={prompt}'],'i2v_argv':ext+['--start-image','{start_image}','--prompt={prompt}'],'timeout_seconds':3800})
    if config.get('provider') not in variants: raise ValueError('Untrusted or incompatible saved adapter')
    with LOCK:
     if JOB['status']=='running': raise ValueError('A production is already running')
     JOB.clear(); JOB.update(id=d.name,status='running',stage='Resuming saved storyboard and narration',log='')
    def resume_worker():
     try:
      with subprocess.Popen([sys.executable,'-u',str(ROOT/'render_video.py'),str(cfg)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as proc:
       for line in proc.stdout:
        with LOCK: JOB['log']=(JOB['log']+line)[-60000:]
       code=proc.wait()
      with LOCK: JOB.update(status='complete' if code==0 else 'failed',exit_code=code,stage='Final assembly complete' if code==0 else 'Renderer stopped',**({'video':'/api/video/'+d.name} if code==0 else {'error':'Video renderer stopped; see production log'}))
     except Exception as e:
      with LOCK: JOB.update(status='failed',error=str(e),stage='Renderer stopped')
    threading.Thread(target=resume_worker,daemon=True).start(); self.reply(202,{'status':'running','id':d.name}); return
   if path=='/api/render':
    if not self.server.render_project: raise ValueError('Start studio with --render-project pointing to a trusted prepared project.json')
    mode=b.get('mode'); modes={'check':['--check'],'assemble':['--assemble-only'],'generate':['--generate-only'],'full':[]}
    if mode not in modes: raise ValueError('Unknown render mode')
    with LOCK:
     if JOB['status']=='running': raise ValueError('A render is already running')
     JOB.update(status='running',log='')
    def worker():
     try:
      cmd=[sys.executable,str(ROOT/'render_video.py'),str(self.server.render_project),*modes[mode]]
      with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as proc:
       for line in proc.stdout:
        with LOCK: JOB['log']=(JOB['log']+line)[-60000:]
       code=proc.wait()
      with LOCK: JOB.update(status='complete' if code==0 else 'failed',exit_code=code)
     except Exception:
      with LOCK: JOB.update(status='failed',log=JOB['log']+'\nRenderer launch failed.')
    threading.Thread(target=worker,daemon=True).start(); self.reply(202,{'status':'running'}); return
   self.reply(404,{'error':'Not found'})
  except (ValueError,KeyError,TypeError) as e: self.reply(400,{'error':str(e)})
  except Exception: self.reply(500,{'error':'Internal gateway failure; inspect local service configuration'})

def main():
 parser=argparse.ArgumentParser(); parser.add_argument('--port',type=int,default=8765); parser.add_argument('--render-project',type=Path,help='Trusted local prepared project.json; never use unreviewed adapter commands'); a=parser.parse_args(); server=ThreadingHTTPServer(('127.0.0.1',a.port),Handler); server.render_project=a.render_project.resolve() if a.render_project else None; print(f'Studio: http://127.0.0.1:{server.server_port}',flush=True); server.serve_forever()
if __name__=='__main__': main()
