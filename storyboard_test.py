import copy,json,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import studio, storyboard_planner as sp, render_stages as rs
from studio_test import fill
from production import slots,parse_srt
class Tests(unittest.TestCase):
    def test_split_recovery(self):
        p=studio.brief(dict(topic="Forest",content_purpose="Inspirational",target_audience="General",language="English",duration_seconds=35,fps=30,orientation="vertical"))
        t=[dict(start=i*5,end=(i+1)*5,narration_anchor="Forest grows") for i in range(7)]
        calls=[]
        def fake(g,m,s,prompt,structured):
            batch=json.loads(prompt.split("ACTUAL AUDIO TIMELINE:\n",1)[1].split("\nSCHEMA:",1)[0]);calls.append(len(batch))
            if len(batch)>2:yield '{"scenes":[]}';return
            rows=[]
            for slot in batch:
                row=fill(copy.deepcopy(studio.SCENE));row.update(slot);rows.append(row)
            yield json.dumps({"scenes":rows})
        with patch.object(sp,"chunks",fake):
            plan=sp.plan_storyboard(None,"mock",p,"Forest grows",t,lambda *a,**k:None)
        self.assertEqual(len(plan["scenes"]),7);self.assertEqual(plan["scenes"][-1]["end"],35)
        self.assertEqual(plan["scenes"][0]["start"],0);self.assertIn(4,calls)
    def test_stage_seeds(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp);(d/"audio").mkdir()
            p=studio.brief(dict(topic="Forest",content_purpose="Inspirational",target_audience="General",language="English",duration_seconds=6,fps=30,orientation="vertical"))
            p["audio"]["sha256"]="test";p["captions"]["selectable_srt"]=[]
            (d/"project.json").write_text(json.dumps(p));(d/"narration.txt").write_text("Forest grows")
            (d/"audio/transcript.srt").write_text("1\n00:00:00,000 --> 00:00:06,000\nForest grows\n")
            a=fill(copy.deepcopy(studio.SCENE));a.update(start=0,end=3,seed=45)
            b=copy.deepcopy(a);b.update(start=3,end=6,seed=99)
            review={"narration":"Forest grows","scenes":[a,b]}
            (d/"scene_manifest.json").write_text(json.dumps(review))
            draft,k,x=rs.prepare(d,"draft","ltx",review);final,k2,y=rs.prepare(d,"finish","ltx",review)
            self.assertEqual([s["seed"] for s in x["scenes"]],[45,99]);self.assertEqual([s["seed"] for s in y["scenes"]],[45,99]);self.assertNotEqual(k,k2)
            self.assertEqual(json.loads((draft/"project.json").read_text())["video"]["resolution"],[360,640])
            self.assertIsNone(json.loads((final/"project.json").read_text())["video"]["resolution"])
if __name__=="__main__":unittest.main(verbosity=2)
