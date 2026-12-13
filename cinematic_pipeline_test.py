"""Real audio/DB pipeline; mock text and vision responses, no GPU rendering."""
import copy,io,json,os,subprocess,tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch
import studio,production,storyboard_planner as sp,cinematic_direction as cd,cinematic_qa as qa,settings_db as db
from studio_test import fill
class Tests(unittest.TestCase):
    def test_audio_first_persistence(self):
        name="framecraft_pipeline_test_"+str(os.getpid());pg="/opt/homebrew/opt/postgresql@17/bin/"
        args=["-h",str(db.SOCKET),"-p",db.PORT,"-w"]
        subprocess.run([pg+"createdb",*args,name],check=True)
        try:
            with tempfile.TemporaryDirectory() as tmp,patch.object(db,"DB",name),patch.object(production,"PROJECTS",Path(tmp)/"productions"):
                db.initialize();d=production.folder()
                audio=d/"audio/narration.original"
                subprocess.run(["/usr/bin/say","-o",str(audio.with_suffix(".aiff")),"A seed grows slowly. The forest begins with patience."],check=True)
                audio.with_suffix(".aiff").replace(audio)
                master_hash=production.hashfile(audio)
                import reference_assets as ra,model_router as mr
                source=Path(tmp)/"reference.png"
                subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=red:s=320x240","-frames:v","1","-threads","1",str(source)],check=True)
                data=source.read_bytes()
                from types import SimpleNamespace
                with patch.object(ra,"ROOT",Path(tmp)/"uploads"):
                    ref=ra.upload(SimpleNamespace(headers={"Content-Length":str(len(data))},rfile=io.BytesIO(data)))

                def mock(g,m,system,prompt,structured):
                    if "BIBLE_SCHEMA:" in prompt:
                        yield json.dumps({k:"Consistent forest visual reference details" for k in cd.BIBLE_FIELDS});return
                    batch=json.loads(prompt.split("ACTUAL AUDIO TIMELINE:\n",1)[1].split("\nSCHEMA:",1)[0]);rows=[]
                    for slot in batch:
                        s=fill(copy.deepcopy(studio.SCENE));s.update(slot)
                        s["direction"]={k:{f:"Detailed shot-specific "+f for f in fs} for k,fs in cd.GROUPS.items()}
                        s["direction"]["choreography"]=[{"start":0,"end":slot["end"]-slot["start"],"action":"The subject carefully lowers a seed into the soil."}]
                        rows.append(s)
                    yield json.dumps({"scenes":rows})
                events=[]
                b=dict(topic="Forest",content_purpose="Educational",target_audience="General",language="English",duration_seconds=10,fps=30,orientation="vertical",style="3D animation",provider="compatible",model="mock",engine="auto",audio_id=d.name,reference_id=ref["id"],auto_video=False)
                with patch.object(sp,"chunks",mock),patch.object(ra,"ROOT",Path(tmp)/"uploads"):
                    result=production.pipeline(b,None,lambda kind,**kw:events.append((kind,kw)),lambda x:None)
                self.assertEqual(result["status"],"planned")
                self.assertEqual(production.hashfile(audio),master_hash)
                order=[x[0] for x in events]
                self.assertLess(order.index("audio_ready"),order.index("continuity_bible"))
                self.assertLess(order.index("continuity_bible"),order.index("plan"))
                m=json.loads((d/"scene_manifest.json").read_text())
                self.assertEqual(len(db.prompt_history(d.name)),len(m["scenes"]))
                self.assertIn("LTX",m["scenes"][0]["prompt"])
                self.assertEqual(m["scenes"][0]["video_engine"],"ltx")
                self.assertAlmostEqual(m["scenes"][-1]["end"],production.duration(audio))
                # Real renderer and FFmpeg assembly with an isolated synthetic video adapter.
                import render_video,sys
                adapter=Path(tmp)/"mock_video.py"
                adapter.write_text("import argparse,subprocess\np=argparse.ArgumentParser();p.add_argument('--output');p.add_argument('--seconds');p.add_argument('--aspect');p.add_argument('--seed');p.add_argument('--prompt');p.add_argument('--start-image');p.add_argument('--engine');p.add_argument('--quality');a=p.parse_args();subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=c=green:s=160x90:r=30','-t',a.seconds,'-c:v','libx264','-pix_fmt','yuv420p',a.output],check=True)\n")
                cfg=json.loads((d/"project.json").read_text())
                cfg["video"]["resolution"]=[180,320]
                cfg["provider"]=mr.adapter_config(adapter)
                (d/"project.json").write_text(json.dumps(cfg))
                attempts={}
                def fake_review(path,scene,seconds,reference,model,report_dir):
                    sid=scene["id"];attempts[sid]=attempts.get(sid,0)+1
                    failed=sid=="shot_001" and attempts[sid]==1
                    return {"scene":sid,"verdict":"fail" if failed else "sampled_pass","correction":"Correct the test defect."}
                with patch.object(qa,"review_clip",fake_review),patch.object(sys,"argv",["render_video.py",str(d/"project.json")]):
                    render_video.main()
                self.assertTrue((d/"output/final.mp4").is_file())
                ledger=json.loads((d/"output/asset_ledger.json").read_text())
                self.assertEqual(ledger[0]["start_image_sha256"],cfg["opening_reference"]["sha256"])
                self.assertEqual(ledger[0]["engine"],"ltx")
                self.assertEqual(ledger[0]["quality"],"quick")

                self.assertEqual(attempts["shot_001"],2)
                self.assertTrue(list((d/"output/rejected").glob("*.mp4")))
                self.assertGreater(len(db.prompt_history(d.name)),len(m["scenes"]))
                self.assertEqual(production.hashfile(audio),master_hash)

        finally:subprocess.run([pg+"dropdb",*args,name],check=True)
    def test_visual_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);clip=d/"clip.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=green:s=160x90:r=30","-t","3","-c:v","libx264","-pix_fmt","yuv420p",str(clip)],check=True)
            scene={"id":"shot_001","prompt":"A green test frame","narration_anchor":"Test"}
            checks={k:{"status":"pass","evidence":"Mock evidence from sampled test frames."} for k in qa.CHECKS}
            checks["visual_artifacts"]["status"]="fail"
            reply={"message":{"content":json.dumps({"checks":checks,"correction":"Remove the visible defect."})}}
            def fake(req,timeout):
                body=json.loads(req.data);self.assertEqual(len(body["messages"][-1]["images"]),5)
                return io.BytesIO(json.dumps(reply).encode())
            with patch.object(qa.urllib.request,"urlopen",fake):
                report=qa.review_clip(clip,scene,3,None,"mock",d/"reports")
            self.assertEqual(report["verdict"],"fail")
            self.assertEqual(report["technical_decode"],"pass")
            self.assertEqual(len(report["sample_seconds"]),5)
if __name__=="__main__":unittest.main(verbosity=2)
