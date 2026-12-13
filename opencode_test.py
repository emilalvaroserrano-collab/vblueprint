import unittest, urllib.request
from unittest.mock import patch
from opencode_gateway import OpenCodeGateway,zero_cost
from llm_gateway import Gateway
from stream_llm import chunks

def model(name,input=0,output=0):
    return {"id":name,"name":name,"cost":{"input":input,"output":output},"modalities":{"output":["text"]}}
def catalog():
    return {"connected":["openrouter","opencode","other"],"all":[
      {"id":"openrouter","models":{"vendor/free:free":model("vendor/free:free"),"paid":model("paid",1,1),"unknown":{"id":"unknown"}}},
      {"id":"opencode","models":{"zen-free":model("zen-free"),"cache-paid":{**model("cache-paid"),"cost":{"input":0,"output":0,"cache":{"read":0.1}}}}},
      {"id":"other","models":{"free":model("free")}}]}
class TestOpenCode(unittest.TestCase):
    def gateway(self):
        return OpenCodeGateway("https://example.org","test",urllib.request.build_opener())
    def test_cost(self):
        self.assertTrue(zero_cost(model("free")))
        self.assertFalse(zero_cost(model("paid",0,1)))
        self.assertFalse(zero_cost({"cost":{"input":0}}))
        self.assertFalse(zero_cost({"cost":{"input":0,"output":0,"cache":{"read":0.01}}}))
    def test_catalog(self):
        g=self.gateway();g.call=lambda *a:catalog()
        self.assertEqual([m["id"] for m in g.models()],["opencode/zen-free","openrouter/vendor/free:free"])
        with self.assertRaisesRegex(ValueError,"free-only"):
            list(g.chunks("openrouter/paid","system","prompt"))
    def test_stream(self):
        g=self.gateway();calls=[];messages=iter([[],[{"info":{"role":"assistant","providerID":"opencode","modelID":"zen-free","time":{}},"parts":[{"type":"text","text":"Hel"}]}],[{"info":{"role":"assistant","providerID":"opencode","modelID":"zen-free","time":{"completed":1}},"parts":[{"type":"text","text":"Hello"}]}]])
        def call(path,body=None,method=None):
            calls.append((path,body))
            if path=="/provider":return catalog()
            if path=="/session":return {"id":"ses_test","permission":body["permission"]}
            if path.endswith("/prompt_async"):return None
            if path.endswith("/message"):return next(messages)
            raise AssertionError(path)
        g.call=call
        with patch("opencode_gateway.time.sleep"):
            self.assertEqual(list(g.chunks("opencode/zen-free","system","prompt")),["Hel","lo"])
        body=[b for p,b in calls if p.endswith("/prompt_async")][0]
        self.assertEqual(body["model"],{"providerID":"opencode","modelID":"zen-free"})
    def test_permission_fail_closed(self):
        g=self.gateway();calls=[]
        def call(path,body=None,method=None):
            calls.append(path)
            if path=="/provider":return catalog()
            if path=="/session":return {"id":"ses_test"}
            if path=="/session/ses_test":return {}
            if path.endswith("/abort"):return True
            raise AssertionError(path)
        g.call=call
        with self.assertRaisesRegex(ValueError,"tool restrictions"):
            list(g.chunks("opencode/zen-free","system","prompt"))
        self.assertFalse(any(p.endswith("/prompt_async") for p in calls))
if __name__=="__main__":unittest.main(verbosity=2)
