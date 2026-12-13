import copy,json,os,subprocess,threading,unittest,urllib.request,tempfile
from unittest.mock import patch
from pathlib import Path
from http.server import ThreadingHTTPServer
import studio,settings_db as db,storyboard_planner as sp,cinematic_direction as cd
from studio_test import fill
from render_video import hashobj
class Tests(unittest.TestCase):
    def test_full_direction(self):
        p=studio.brief(dict(topic="Forest",content_purpose="Cinematic storytelling",target_audience="General",language="English",duration_seconds=9,fps=30,orientation="vertical",style="3D comedy animation"))
        t=[dict(start=0,end=4,narration_anchor="The seed falls"),dict(start=4,end=9,narration_anchor="The tree grows")]
        bible={k:"Stable visual references for the forest and red scarf" for k in cd.BIBLE_FIELDS}
        def mock(g,m,system,prompt,structured):
            if "BIBLE_SCHEMA:" in prompt:yield json.dumps(bible);return
            batch=json.loads(prompt.split("ACTUAL AUDIO TIMELINE:\n",1)[1].split("\nSCHEMA:",1)[0])
            rows=[]
            for slot in batch:
                s=fill(copy.deepcopy(studio.SCENE));s.update(slot)
                s["direction"]={k:{f:"Concrete visual detail for "+f for f in fs} for k,fs in cd.GROUPS.items()}
                s["direction"]["choreography"]=[{"start":0,"end":slot["end"]-slot["start"],"action":"The subject lowers the seed steadily into the soil."}]
                rows.append(s)
            yield json.dumps({"scenes":rows})
        with patch.object(sp,"chunks",mock):plan=sp.plan_storyboard(None,"mock",p,"The seed falls. The tree grows.",t,lambda *a,**k:None,engine="h3",cinematic=True)
        self.assertEqual(len(plan["scenes"]),2)
        self.assertEqual(plan["continuity_bible"],bible)
        s=plan["scenes"][0]
        for term in ("3D comedy animation","Hailuo H3","TIMED CHOREOGRAPHY","POST-PRODUCTION SOUND","CONTINUITY BIBLE","9:16"):
            self.assertIn(term,s["prompt"])
        bad=copy.deepcopy(s["direction"]);bad["choreography"][0]["end"]=3
        with self.assertRaises(ValueError):cd.validate(bad,4)
        self.plan=plan
        return plan
    def test_database_history_and_topic(self):
        name="framecraft_cinematic_test_"+str(os.getpid());args=["-h",str(db.SOCKET),"-p",db.PORT,"-w"];pg="/opt/homebrew/opt/postgresql@17/bin/"
        subprocess.run([pg+"createdb",*args,name],check=True)
        try:
            with patch.object(db,"DB",name):
                db.initialize()
                s=ThreadingHTTPServer(("127.0.0.1",0),studio.Handler);s.render_project=None
                threading.Thread(target=s.serve_forever,daemon=True).start()
                base=f"http://127.0.0.1:{s.server_port}"
                def req(path,body=None):
                    data=json.dumps(body).encode() if body is not None else None
                    with urllib.request.urlopen(urllib.request.Request(base+path,data=data,headers={"Origin":base,"Content-Type":"application/json"}),timeout=12) as r:return json.load(r)
                try:
                    topic="A filmmaker's new topic"
                    self.assertEqual(req("/api/topic",{"topic":topic})["topic"],topic)
                    db.save({"provider":"ollama","topic":"Stale settings topic","base":"http://127.0.0.1:11434"})
                    self.assertEqual(req("/api/topic")["topic"],topic)
                    plan=self.test_full_direction()
                    pid="a"*32;rev=hashobj(plan)
                    db.persist_prompts(pid,rev,plan["scenes"],"h3",plan["continuity_bible"])
                    records=req("/api/prompt-history/"+pid)["revisions"]
                    self.assertEqual(len(records),2)
                    self.assertEqual(records[0]["payload"]["scene"]["prompt"],plan["scenes"][0]["prompt"])
                finally:s.shutdown();s.server_close()
        finally:subprocess.run([pg+"dropdb",*args,name],check=True)
if __name__=="__main__":unittest.main(verbosity=2)
