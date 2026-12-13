#!/usr/bin/env python3
"""Provider adapters. No dependencies beyond Python 3.10+ standard library."""
import json, os, re, urllib.request, urllib.error, urllib.parse
from decimal import Decimal, InvalidOperation

PROVIDERS={
 'opencode':('OpenCode · Free models',os.environ.get('OPENCODE_BASE_URL','https://localhost').rstrip('/'),'OPENCODE_SERVER_PASSWORD','opencode'),
 'openrouter':('OpenRouter','https://openrouter.ai/api/v1','OPENROUTER_API_KEY','compatible'),
 'gemini':('Google Gemini','https://generativelanguage.googleapis.com/v1beta','GEMINI_API_KEY','gemini'),
 'openai':('OpenAI','https://api.openai.com/v1','OPENAI_API_KEY','compatible'),
 'compatible':('OpenAI-compatible','http://127.0.0.1:8000/v1','COMPATIBLE_API_KEY','compatible'),
 'ollama':('Ollama Local','http://127.0.0.1:11434','OLLAMA_LOCAL_API_KEY','ollama'),
 'ollama_cloud':('Ollama Cloud','https://ollama.com/api','OLLAMA_API_KEY','ollama'),
}
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs): return None

class Gateway:
 def __init__(self, provider, base='', key=''):
  if provider not in PROVIDERS: raise ValueError('Unknown provider')
  self.provider=provider
  _,default,env,self.kind=PROVIDERS[provider]
  if provider not in ('compatible','ollama') and base and base.rstrip('/')!=default: raise ValueError('Official provider endpoint cannot be overridden; choose compatible instead')
  self.base=(base or default).rstrip('/')
  u=urllib.parse.urlsplit(self.base)
  if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.query or u.fragment: raise ValueError('Invalid API base URL')
  self.key=key or os.environ.get(env,'')
  if provider=='gemini': self.key=self.key or os.environ.get('GOOGLE_API_KEY','')
  if provider in ('openai','openrouter','gemini','ollama_cloud','opencode') and not self.key: raise ValueError(f'Supply API key or set {env}')
  self.opener=urllib.request.build_opener(NoRedirect())
  if self.kind=='opencode':
   from opencode_gateway import OpenCodeGateway
   self.opencode=OpenCodeGateway(self.base,self.key,self.opener)
 def call(self,path,body=None):
  headers={'Accept':'application/json'}
  if self.key: headers['x-goog-api-key' if self.kind=='gemini' else 'Authorization']=self.key if self.kind=='gemini' else 'Bearer '+self.key
  if body is not None: headers['Content-Type']='application/json'
  req=urllib.request.Request(self.base+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
  try:
   with self.opener.open(req,timeout=240) as r:
    data=r.read(16*1024*1024+1)
    if len(data)>16*1024*1024: raise ValueError('Provider response exceeds 16 MiB')
    return json.loads(data)
  except urllib.error.HTTPError as e:
   # Never echo upstream request headers, keys or arbitrary provider messages.
   raise ValueError(f'Provider HTTP {e.code}; check credentials, quota, model and endpoint') from None
  except urllib.error.URLError as e: raise ValueError('Provider connection failed; verify endpoint and service availability') from None
 def classify(self,m):
  mid=m.get('id') or m.get('model') or m.get('name') or ''
  pricing=m.get('pricing') or {}
  if self.provider=='ollama' and not mid.endswith('-cloud') and not m.get('remote_model') and not m.get('remote_host'): return 'local'
  if isinstance(pricing,dict) and pricing.get('prompt') is not None and pricing.get('completion') is not None:
   try:
    costs=[Decimal(str(pricing[k])) for k in ('prompt','completion','request') if pricing.get(k) is not None]
    if all(c.is_finite() and c==0 for c in costs): return 'free'
    if any(c.is_finite() and c>0 for c in costs): return 'paid'
   except (InvalidOperation,ValueError,TypeError): pass
  if self.provider=='openrouter' and mid.endswith(':free'): return 'free'
  if self.provider=='openai': return 'paid'
  return 'unknown'
 def models(self):
  if self.kind=='opencode': return self.opencode.models()
  if self.kind=='gemini':
   items=[]; page=''; seen=set()
   while True:
    data=self.call('/models?'+urllib.parse.urlencode({'pageSize':100,**({'pageToken':page} if page else {})}))
    items.extend({'id':m['name'].removeprefix('models/'),'label':m.get('displayName',m['name']),'tier':self.classify(m)} for m in data.get('models',[]) if 'generateContent' in m.get('supportedGenerationMethods',[]))
    page=data.get('nextPageToken','')
    if not page or page in seen or len(seen)>=50: break
    seen.add(page)
  elif self.kind=='ollama':
   data=self.call('/tags' if self.base.endswith('/api') else '/api/tags')
   items=[{'id':m.get('model') or m.get('name'),'label':m.get('name') or m.get('model'),'tier':self.classify(m)} for m in data.get('models',[])]
  else:
   data=self.call('/models'); items=[{'id':m['id'],'label':m.get('name',m['id']),'tier':self.classify(m)} for m in data.get('data',[]) if m.get('id')]
  return sorted({m['id']:m for m in items if m['id']}.values(),key=lambda m:({'free':0,'local':0,'unknown':1,'paid':2}.get(m.get('tier'),1),m['id'].casefold()))
 def chat(self,model,system,prompt):
  if not isinstance(model,str) or not model.strip() or len(model)>300: raise ValueError('Choose or enter a model ID')
  if self.kind=='opencode': return ''.join(self.opencode.chunks(model,system,prompt,True))
  messages=[{'role':'system','content':system},{'role':'user','content':prompt}]
  if self.kind=='gemini':
   if not re.fullmatch(r'[A-Za-z0-9._-]+',model.removeprefix('models/')): raise ValueError('Invalid Gemini model ID')
   data=self.call('/models/'+model.removeprefix('models/')+':generateContent',{'systemInstruction':{'parts':[{'text':system}]},'contents':[{'role':'user','parts':[{'text':prompt}]}],'generationConfig':{'responseMimeType':'application/json'}})
   try: result=''.join(p.get('text','') for p in data['candidates'][0]['content']['parts'] if not p.get('thought'))
   except (KeyError,IndexError): raise ValueError('Gemini returned no text candidate') from None
  elif self.kind=='ollama':
   payload={'model':model,'messages':messages,'stream':False}
   if self.provider=='ollama' and not model.endswith('-cloud'): payload['format']='json'
   data=self.call('/chat' if self.base.endswith('/api') else '/api/chat',payload); result=data.get('message',{}).get('content','')
  else:
   data=self.call('/chat/completions',{'model':model,'messages':messages,'stream':False})
   try: result=data['choices'][0]['message']['content']
   except (KeyError,IndexError): raise ValueError('Provider returned no chat completion') from None
  if not isinstance(result,str) or not result.strip(): raise ValueError('Model returned empty text')
  return result
