import io,json,subprocess,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import model_router as mr, reference_assets as ra
from render_video import hashfile
class Tests(unittest.TestCase):
    def test_router(self):
        s=[dict(start=0,end=4,scene_type="close-up",visual_action="hand connects plug",continuity={"mode":"hard_cut"}),dict(start=4,end=9,scene_type="chase",visual_action="running",continuity={"mode":"hard_cut"}),dict(start=9,end=12,scene_type="close-up",visual_action="reaction",continuity={"mode":"continue"})]
        caps={"ltx":{"qualities":["quick","standard"]},"h3":{"qualities":["fast_draft","standard"]}}
        mr.annotate(s,"auto","draft",caps)
        self.assertEqual([x["video_engine"] for x in s],["ltx","h3","h3"])
        self.assertEqual([x["video_quality"] for x in s],["quick","fast_draft","fast_draft"])
        mr.annotate(s,"auto","finish",caps)
        self.assertEqual([x["video_quality"] for x in s],["standard"]*3)
        self.assertEqual([x["video_engine"] for x in s],["ltx","h3","h3"])
    def test_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/"source.png";d=root/"project";d.mkdir()
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=red:s=320x240","-frames:v","1","-threads","1",str(src)],check=True)
            data=src.read_bytes()
            with patch.object(ra,"ROOT",root/"uploads"):
                result=ra.upload(SimpleNamespace(headers={"Content-Length":str(len(data))},rfile=io.BytesIO(data)))
                a=ra.attach(result["id"],d,"vertical")
                self.assertEqual(hashfile(d/"opening_reference.png"),a["sha256"])
                self.assertEqual(a["source_sha256"],result["sha256"])
                info=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(d/"opening_reference.png")]))
                self.assertEqual((info["streams"][0]["width"],info["streams"][0]["height"]),(1080,1920))
                with self.assertRaises(ValueError):ra.upload(SimpleNamespace(headers={"Content-Length":"3"},rfile=io.BytesIO(b"bad")))
if __name__=="__main__":unittest.main(verbosity=2)
