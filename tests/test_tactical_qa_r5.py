import json,threading,unittest
from types import SimpleNamespace
from basketball_tactics.tactical_qa import ask
from basketball_tactics.llm import ReviewError
from basketball_tactics.providers import ProviderConfig
class TestQA(unittest.TestCase):
    def setUp(self):
        self.calls=[]; self.digest='a'*64
        self.packet={'clip_id':'clip','scope':'screened_video_observations_and_reconstructed_hypotheses','tactical_gate':{'status':'hypothesis_only'},'actions':[{'evidence_id':'H-1','kind':'reconstruction_coverage','metrics':{'source_kind':'video-ball-shot-stabilized-e6-1.0'},'range':{'end_t_ms':6000}}]}
        self.service=SimpleNamespace(config_loader=lambda:ProviderConfig('gemini','gemini-2.5-flash','fake',1),lock=threading.Lock(),cache={},packet=lambda cid:(self.packet,self.digest),transport=self.transport)
        self.body=dict(clip_id='clip',input_evidence_sha256=self.digest,consent=True,revision=1,question='此刻如何傳球？',history=[],cursor_ms=2500)
    def transport(self,p,c):
        self.calls.append(p);return {'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':json.dumps({'answer':'可以考慮弱側傳球。'})}]}}]}
    def test_question(self):
        self.body['history']=[{'question':'前一題','answer':'前一答'}];r=ask(self.service,self.body);self.assertEqual(r['kind'],'video_tactical_qa');self.assertEqual(len(self.calls),1)
        context=json.loads(self.calls[0]['contents'][0]['parts'][0]['text']);self.assertEqual(context['cursor_ms'],2500);self.assertEqual(context['history'],self.body['history']);self.assertEqual(context['evidence']['clip_id'],'clip-local')
    def test_reject(self):
        for key,value in [('consent',False),('revision',2),('input_evidence_sha256','b'*64),('question',''),('history',[{}]*6)]:
            with self.subTest(key=key),self.assertRaises(ReviewError):ask(self.service,{**self.body,key:value})
        self.assertEqual(self.calls,[])
    def test_busy(self):
        with self.service.lock:
            with self.assertRaises(ReviewError):ask(self.service,self.body)
        self.assertEqual(self.calls,[])
    def test_failure(self):
        def fail(*args):raise ReviewError('upstream','unavailable',503)
        self.service.transport=fail
        with self.assertRaises(ReviewError):ask(self.service,self.body)
        self.assertFalse(self.service.lock.locked())
if __name__=='__main__':unittest.main()
