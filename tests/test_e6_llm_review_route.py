"""Actual local HTTP handlers + provider adapters with all external calls mocked."""
import hashlib
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from basketball_tactics.preview import create_server
from basketball_tactics.video_evidence import VideoReviewService,canonical_bytes
from basketball_tactics.providers import call

CID="video-segment-y-rbAhT_o--jQ-8000-14000"
PACKET={"clip_id":CID,"scope":"screened_video_observations_and_reconstructed_hypotheses","source":{"viewer_clip_sha256":"a"*64},
        "actions":[{"evidence_id":"H-1","kind":"reconstructed_window","metrics":{}}]}
DIGEST=hashlib.sha256(canonical_bytes(PACKET)).hexdigest()
REVIEW={"clip_id":"clip-local","summary":"攻方弧頂持球，弱側拉開。","observations":[{"text":"側翼接應。","evidence_ids":["H-1"]}],"interpretations":[],"conditional_suggestions":[],"limitations":["戰術推演"]}
class FakeResponse:
    def __init__(self,body):self.body=body
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def read(self,*args):return json.dumps(self.body,ensure_ascii=False).encode()
class Manager:
    reserved=set()
    def __init__(self,root):self.root=root
    def catalog(self):return []
    def evidence_documents(self,*a):raise AssertionError("fixture")
    def tactical_hypothesis_document(self,*a):raise AssertionError("fixture")

class TestReviewRoute(unittest.TestCase):
    def test_real_settings_and_review_route_each_provider(self):
        txt=json.dumps(REVIEW,ensure_ascii=False)
        chat={"choices":[{"finish_reason":"stop","message":{"content":txt}}]}
        cases=[("openai","test-model",chat),("groq","test-model",chat),
               ("gemini","gemini-test",{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":txt}]}}]}),
               ("claude","claude-test",{"stop_reason":"end_turn","content":[{"type":"text","text":txt}]}),
               ("ollama","llama-test:8b",{"done":True,"done_reason":"stop","message":{"content":txt}})]
        with tempfile.TemporaryDirectory() as temp, patch.object(VideoReviewService,"packet",return_value=(PACKET,DIGEST)):
            server=create_server(None,0,import_manager=Manager(Path(temp)))
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            def request(method,path,body=None):
                c=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=5)
                try:
                    c.request(method,path,body=json.dumps(body) if body is not None else None,headers={"Content-Type":"application/json","X-Requested-With":"basketball-tactics"})
                    r=c.getresponse();return r.status,json.loads(r.read())
                finally:c.close()
            try:
                with patch("basketball_tactics.providers.request.build_opener") as mock:
                    for i,(provider,model,answer) in enumerate(cases,1):
                        status,settings=request("POST","/api/llm/config",{"provider":provider,"model":model,"api_key":"fake-key"})
                        self.assertEqual(status,200);self.assertEqual(settings["revision"],i)
                        status,ev=request("GET","/api/video-analysis/evidence/"+CID)
                        self.assertEqual(status,200);self.assertEqual(ev["llm"]["provider"],provider)
                        body={"clip_id":CID,"input_evidence_sha256":ev["input_evidence_sha256"],"consent":True,"revision":i}
                        before=mock.return_value.open.call_count
                        self.assertEqual(request("POST","/api/video-analysis/review",{**body,"consent":False})[0],400)
                        self.assertEqual(request("POST","/api/video-analysis/review",{**body,"revision":i-1})[0],409)
                        self.assertEqual(mock.return_value.open.call_count,before)
                        mock.return_value.open.return_value=FakeResponse(answer)
                        status,review=request("POST","/api/video-analysis/review",body)
                        self.assertEqual(status,200,review);self.assertEqual(review["provider"],provider)
                        self.assertEqual(review["review"]["summary"],REVIEW["summary"]);self.assertEqual(mock.return_value.open.call_count,before+1)
            finally:server.shutdown();server.server_close();t.join()
