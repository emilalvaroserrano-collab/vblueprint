"""Offline API contract and browser integration tests; no real credentials or billable calls."""
import copy, io, json, threading, zipfile, unittest, tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from llm_gateway import Gateway, PROVIDERS
from studio import SCENE, Handler, brief, normalize, generate, export

def fill(obj):
 if isinstance(obj,dict):return {k:fill(v) for k,v in obj.items()}
 if isinstance(obj,str) and 'REPLACE_WITH_' in obj:return 'Natural realistic forest scene; clear subject and coherent physical action.'
 return obj
S=fill(SCENE); S.update(start=0,end=3)
S2=copy.deepcopy(S); S2.update(start=3,end=6); S2['continuity']['mode']='continue'
PLAN={'narration':'A seed grows into a forest.','scenes':[S,S2]}
B={'provider':'compatible','model':'test-chat','topic':'Forest','content_purpose':'Inspirational','target_audience':'General','duration_seconds':6,'fps':30,'orientation':'vertical','language':'English','narration':''}
class Mock(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def send(self,data):
  payload=json.dumps(data).encode(); self.send_response(200);self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
 def do_GET(self):self.send({'data':[{'id':'test-chat'}]})
 def do_POST(self):
  b=json.loads(self.rfile.read(int(self.headers['Content-Length']))); assert b['model']=='test-chat'; assert 'Video Script Generator' in b['messages'][0]['content']; self.send({'choices':[{'message':{'content':json.dumps(PLAN)}}]})
class Tests(unittest.TestCase):
 def test_providers(self):
  for provider in PROVIDERS:
   if provider=="opencode":continue # native session contract covered separately
   with self.subTest(provider=provider):
    g=Gateway(provider,key='fake-test-key'); calls=[]
    def mock(path,body=None):
     calls.append((path,body))
     if body is None:
      if g.kind=='gemini':return {'models':[{'name':'models/test-chat','supportedGenerationMethods':['generateContent']}]}
      if g.kind=='ollama':return {'models':[{'name':'test-chat'}]}
      return {'data':[{'id':'test-chat'}]}
     if g.kind=='gemini':return {'candidates':[{'content':{'parts':[{'text':'ok'}]}}]}
     if g.kind=='ollama':return {'message':{'content':'ok'}}
     return {'choices':[{'message':{'content':'ok'}}]}
    g.call=mock
    self.assertEqual(g.models()[0]['id'],'test-chat');self.assertEqual(g.chat('test-chat','sys','prompt'),'ok')
    if provider=='ollama_cloud':self.assertEqual(calls[-1][0],'/chat');self.assertNotIn('format',calls[-1][1])
    if provider=='ollama':self.assertEqual(calls[-1][0],'/api/chat');self.assertEqual(calls[-1][1]['format'],'json')
 def test_plan(self):
  p=brief(B); x=normalize(PLAN,p);self.assertEqual(x['scenes'][1]['continuity']['previous_scene_id'],'shot_001'); self.assertIn('exact final frame',x['scenes'][1]['prompt']);self.assertIn('1080x1920',x['scenes'][1]['prompt']);self.assertEqual(x['timing_status'],'PROVISIONAL_UNALIGNED')
  bad=copy.deepcopy(PLAN);bad['scenes'][1]['start']=4
  with self.assertRaises(ValueError):normalize(bad,p)
  with self.assertRaises(ValueError):normalize(PLAN,p,'Different narration')
  with zipfile.ZipFile(io.BytesIO(export({'brief':B,'plan':x}))) as z:
   m=json.loads(z.read('scene_manifest.json'));self.assertEqual(m['scenes'][1]['prompt'],x['scenes'][1]['prompt']);self.assertEqual(m['scenes'][0]['rights'],'');self.assertNotIn('key',json.loads(z.read('project.json'))['llm'])
 def test_http_roundtrip(self):
  import urllib.request, urllib.error
  mock=ThreadingHTTPServer(('127.0.0.1',0),Mock);server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.render_project=None
  for s in (mock,server):threading.Thread(target=s.serve_forever,daemon=True).start()
  base=f'http://127.0.0.1:{server.server_port}'
  def req(path,b=None):
   headers={'Origin':base,'Content-Type':'application/json'}
   with urllib.request.urlopen(urllib.request.Request(base+path,data=None if b is None else json.dumps(b).encode(),headers=headers),timeout=10) as r:return r.read()
  try:
   self.assertIn(b'Framecraft',req('/'));self.assertIn(b'/api/produce-stream',req('/app.js'));self.assertEqual(len(json.loads(req('/api/config'))['providers']),len(PROVIDERS))
   connection=json.loads(req('/api/connect',{'provider':'compatible','base':f'http://127.0.0.1:{mock.server_port}/v1','key':'test-key'}));self.assertEqual(connection['models'][0]['id'],'test-chat')
   b={**B,'orientation':'landscape','token':connection['token']};result=json.loads(req('/api/generate',b));self.assertIn('1920x1080',result['plan']['scenes'][1]['prompt'])
   with zipfile.ZipFile(io.BytesIO(req('/api/export',{'brief':b,'plan':result['plan']}))) as z:self.assertEqual(json.loads(z.read('project.json'))['video']['orientation'],'landscape')
   with self.assertRaises(urllib.error.HTTPError):req('/api/render',{'mode':'full'})
   with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(urllib.request.Request(base+'/api/connect',data=b'{}',headers={'Content-Type':'application/json','Origin':'http://example.com'}))
  finally:
   for s in (mock,server):s.shutdown();s.server_close()
if __name__=='__main__':unittest.main(verbosity=2)
