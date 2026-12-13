#!/usr/bin/env python3
"""Synthetic 2-second technical test; never use fixture media in production."""
import json, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def run(*args): subprocess.run(list(map(str,args)),check=True)
with tempfile.TemporaryDirectory(prefix='video-blueprint-test-') as t:
    p=Path(t)
    run('ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=2','-c:a','pcm_s16le',p/'master.wav')
    run('ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=100:duration=1','-c:a','pcm_s16le',p/'bed.wav')
    run('ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=320x180:rate=30:duration=1.2','-c:v','libx264','-pix_fmt','yuv420p',p/'clip.mp4')
    # ppm is a real static image; no external image dependencies.
    (p/'still.ppm').write_bytes(b'P6\n32 32\n255\n'+bytes([40,100,150])*32*32)
    (p/'captions.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\nTest only.\n\n2\n00:00:01,000 --> 00:00:02,000\nSecond shot.\n')
    scenes=[dict(id='shot_001',start=0,end=1,asset='clip.mp4',media_type='video',provenance='synthetic test fixture',rights='test only',label='TEST FIXTURE'),dict(id='shot_002',start=1,end=2,asset='still.ppm',media_type='image',provenance='synthetic test fixture',rights='test only',fit='contain')]
    (p/'scenes.json').write_text(json.dumps({'scenes':scenes}))
    reports=[]
    for o in ('vertical','landscape'):
        cfg=dict(topic='Synthetic test',content_purpose='technical QA only',target_audience='engineer',language='English',duration_seconds=2,video=dict(orientation=o,fps=30,encoder='libx264',encoder_args=['-preset','ultrafast','-crf','28']),audio=dict(master='master.wav',layers=[dict(path='bed.wav',gain=0.08,loop=True)]),captions=dict(enabled=True,burn='captions.srt',selectable_srt=['captions.srt']),scene_manifest='scenes.json',output_dir=o)
        (p/'project.json').write_text(json.dumps(cfg)); run(sys.executable,ROOT/'render_video.py',p/'project.json','--check'); run(sys.executable,ROOT/'render_video.py',p/'project.json','--assemble-only')
        q=json.loads((p/o/'qa_report.json').read_text()); assert q['resolution']==([1080,1920] if o=='vertical' else [1920,1080]); assert q['audio_tracks']==2 and q['subtitle_tracks']==1 and q['decode_check']=='pass'; reports.append({k:q[k] for k in ('orientation','resolution','fps','output_duration_seconds','audio_tracks','subtitle_tracks','decode_check')})
    print('SMOKE TEST PASSED:',json.dumps(reports))
