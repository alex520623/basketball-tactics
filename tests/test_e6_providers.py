import json
import unittest
from unittest.mock import patch
from basketball_tactics.providers import Settings, call, normalize, check_revision
from basketball_tactics.llm import gemini_payload, ReviewError

class FakeResponse:
    def __init__(self,data): self.data=data
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def read(self,*args): return json.dumps(self.data).encode()

class TestProviders(unittest.TestCase):
    def test_config_no_key_output(self):
        s=Settings()
        self.assertFalse(s.get().configured)
        out=s.set({"provider":"openai","model":"valid-model","api_key":"secret-fake-test"})
        self.assertTrue(out["configured"])
        self.assertNotIn("secret-fake-test",json.dumps(out))
        self.assertNotIn("secret-fake-test",repr(s.get()))
        with self.assertRaises(ReviewError):check_revision(s.get(),0)
        s.set({"provider":"ollama","model":"llama3.2:3b","api_key":"ignored"})
        self.assertEqual(s.get().api_key,"")
        self.assertTrue(s.get().configured)
        s.set({"provider":"offline","model":"","api_key":""})
        self.assertFalse(s.get().configured)

    def test_all_transports_mocked(self):
        s=Settings()
        payload=gemini_payload({"clip_id":"clip-local","actions":[{"evidence_id":"H-01"}]},"Coach")
        response={"choices":[{"finish_reason":"stop","message":{"content":"{}"}}]}
        cases=[("openai","test","https://api.openai.com/v1/chat/completions",response),
               ("groq","llama-test","https://api.groq.com/openai/v1/chat/completions",response),
               ("claude","claude-test","https://api.anthropic.com/v1/messages",{"stop_reason":"end_turn","content":[{"type":"text","text":"{}"}]}),
               ("ollama","llama-test:8b","http://127.0.0.1:11434/api/chat",{"done":True,"done_reason":"stop","message":{"content":"{}"}})]
        for p,m,url,r in cases:
            s.set({"provider":p,"model":m,"api_key":"fake-key"})
            with patch("basketball_tactics.providers.request.build_opener") as mocked:
                mocked.return_value.open.return_value=FakeResponse(r)
                value=call(payload,s.get())
                req=mocked.return_value.open.call_args.args[0]
                self.assertEqual(req.full_url,url)
                self.assertNotIn("fake-key",req.data.decode())
                self.assertEqual(value["candidates"][0]["content"]["parts"][0]["text"],"{}")
                self.assertEqual(mocked.return_value.open.call_count,1)
        s.set({"provider":"gemini","model":"gemini-test","api_key":"fake-key"})
        with patch("basketball_tactics.providers.gemini_request",return_value={"mock":True}) as mocked:
            self.assertEqual(call(payload,s.get()),{"mock":True})
            self.assertEqual(mocked.call_count,1)

    def test_truncation_and_invalid_model(self):
        with self.assertRaises(ReviewError):normalize("claude",{"stop_reason":"max_tokens","content":[{"type":"text","text":"{}"}]})
        with self.assertRaises(ReviewError):Settings().set({"provider":"openai","model":"https://evil..com","api_key":"fake"})
        with self.assertRaises(ReviewError):Settings().set({"provider":"unknown","model":"test","api_key":"fake"})

class TestLoopbackSettings(unittest.TestCase):
    def test_http_settings_without_provider_request(self):
        import tempfile
        import threading
        from pathlib import Path
        from urllib.request import Request,urlopen
        from urllib.error import HTTPError
        from basketball_tactics.preview import create_server
        class Manager:
            reserved=set()
            def __init__(self,root):self.root=root
            def catalog(self):return []
            def evidence_documents(self,*a):raise AssertionError("no inference")
            def tactical_hypothesis_document(self,*a):raise AssertionError("no inference")
        with tempfile.TemporaryDirectory() as d:
            server=create_server(None,0,import_manager=Manager(Path(d)))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            url=f"http://127.0.0.1:{server.server_port}/api/llm/config"
            body=json.dumps({"provider":"openai","model":"mock-model","api_key":"unit-secret"}).encode()
            try:
                with patch("basketball_tactics.providers.call",side_effect=AssertionError("network must not be called")):
                    with urlopen(url,timeout=5) as r:self.assertEqual(json.load(r)["provider"],"offline")
                    bad=Request(url,data=body,headers={"Content-Type":"application/json","Origin":"https://evil.example","X-Requested-With":"basketball-tactics"})
                    with self.assertRaises(HTTPError) as e:urlopen(bad,timeout=5)
                    self.assertEqual(e.exception.code,403)
                    good=Request(url,data=body,headers={"Content-Type":"application/json","X-Requested-With":"basketball-tactics"})
                    with urlopen(good,timeout=5) as r:
                        out=json.load(r);self.assertTrue(out["configured"]);self.assertNotIn("unit-secret",json.dumps(out))
                    with urlopen(url,timeout=5) as r:self.assertNotIn("unit-secret",r.read().decode())
            finally:
                server.shutdown();server.server_close();thread.join()
