#!/usr/bin/env python3
"""Synthetic test of last-frame extraction and adapter handoff; no real AI provider."""
import hashlib, json, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def run(*args): subprocess.run(list(map(str,args)),check=True)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
with tempfile.TemporaryDirectory(prefix='continuity-test-') as t:
    p=Path(t)
    run('ffmpeg','-v','error','-y','-f','lavfi','-i','sine=duration=3','-c:a','pcm_s16le',p/'master.wav')
    run('ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=160x90:rate=30:duration=2','-c:v','libx264','-pix_fmt','yuv420p',p/'a.mp4')
    (p/'mock.py').write_text('''import subprocess,sys,pathlib\nimage,output=sys.argv[1:]\nassert pathlib.Path(image).is_file()\nsubprocess.run(['ffmpeg','-v','error','-y','-loop','1','-framerate','30','-i',image,'-t','1','-c:v','libx264','-pix_fmt','yuv420p',output],check=True)\n''')
    scenes=[]
    for i,sid in enumerate('abc'):
        scenes.append(dict(id=sid,start=i,end=i+1,asset=sid+'.mp4',media_type='video',provenance='synthetic fixture',rights='test only',continuity=dict(mode='continue' if i else 'hard_cut',previous_scene_id='abc'[i-1] if i else None)))
    (p/'scenes.json').write_text(json.dumps({'scenes':scenes}))
    cfg=dict(topic='Continuity test',content_purpose='test',target_audience='engineer',language='English',duration_seconds=3,video=dict(orientation='landscape',resolution=[160,90],fps=30,encoder_args=['-preset','ultrafast','-crf','18']),audio=dict(master='master.wav'),captions=dict(enabled=False),scene_manifest='scenes.json',provider=dict(i2v_argv=[sys.executable,'mock.py','{start_image}','{output}']))
    (p/'project.json').write_text(json.dumps(cfg))
    run(sys.executable,ROOT/'render_video.py',p/'project.json','--generate-only')
    ledger=json.loads((p/'output/asset_ledger.json').read_text())
    for idx in (1,2):
        entry=ledger[idx]; ref=Path(entry['start_image']); assert sha(ref)==entry['start_image_sha256']; assert json.loads((p/(entry['scene']+'.mp4.continuity.json')).read_text())['reference_sha256']==sha(ref)
        prev=next((p/'output/cache').glob(f'{"abc"[idx-1]}-*.mp4'))
        # Decode the edited predecessor independently; exact PNG bytes must match.
        verify=p/'verify.png'; run('ffmpeg','-v','error','-y','-i',prev,'-vf','select=eq(n\\,29)','-frames:v','1','-threads','1',verify); assert sha(ref)==sha(verify)
    run(sys.executable,ROOT/'render_video.py',p/'project.json','--assemble-only')
    assert (p/'output/final.mp4').is_file()
    # Change the previous asset; continuation must not silently reuse stale conditioned footage.
    run('ffmpeg','-v','error','-y','-f','lavfi','-i','color=red:size=160x90:rate=30:duration=1','-c:v','libx264','-pix_fmt','yuv420p',p/'a.mp4')
    r=subprocess.run([sys.executable,str(ROOT/'render_video.py'),str(p/'project.json'),'--generate-only'],capture_output=True,text=True)
    assert r.returncode and 'Stale or unverified continuation' in r.stderr, r.stderr
    print('PASS: chained extraction, exact last frame, I2V adapter handoff, reference checksums, reuse, final assembly, stale-reference rejection. Synthetic adapter only; real AI conditioning and editorial continuity untested.')
