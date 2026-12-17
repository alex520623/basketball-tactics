import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from basketball_tactics.llm import gemini_request, ReviewError
from basketball_tactics.providers import Settings, list_models, call
from basketball_tactics.llm import gemini_payload

class Diagnostics(unittest.TestCase):
    def test_gemini_503(self):
        s=Settings();s.set(dict(provider='gemini',model='gemini-test',api_key='secret-fake'))
        with patch('basketball_tactics.llm.request.build_opener') as op:
            op.return_value.open.side_effect=HTTPError('https://example.invalid',503,'secret-fake',{},io.BytesIO(b'secret-fake'))
            with self.assertRaises(ReviewError) as e:gemini_request({},s.get())
            self.assertEqual(e.exception.status,503);self.assertIn('503',str(e.exception));self.assertNotIn('secret-fake',str(e.exception));self.assertEqual(op.return_value.open.call_count,1)
    def test_other_503(self):
        s=Settings();s.set(dict(provider='openai',model='mock-model',api_key='secret-fake'))
        with patch('basketball_tactics.providers.request.build_opener') as op:
            op.return_value.open.side_effect=HTTPError('https://example.invalid',503,'secret-fake',{},None)
            with self.assertRaises(ReviewError) as e:call(gemini_payload({'clip_id':'mock','actions':[{'evidence_id':'H-01'}]},'Coach'),s.get())
            self.assertEqual(e.exception.status,503);self.assertEqual(op.return_value.open.call_count,1)
    def test_model_metadata(self):
        cases=[('gemini',{'models':[{'name':'models/gemini-test','supportedGenerationMethods':['generateContent']},{'name':'models/gemini-embed','supportedGenerationMethods':['embedContent']}]},'gemini-test'),('openai',{'data':[{'id':'mock-model'}]},'mock-model'),('groq',{'data':[{'id':'mock-model'}]},'mock-model'),('claude',{'data':[{'id':'mock-model'}]},'mock-model'),('ollama',{'models':[{'name':'llama:8b'}]},'llama:8b')]
        for provider,data,name in cases:
            with self.subTest(provider=provider),patch('basketball_tactics.providers.request.build_opener') as op:
                op.return_value.open.return_value.__enter__.return_value.read.return_value=json.dumps(data).encode()
                out=list_models(dict(provider=provider,api_key='secret-fake'))
                self.assertEqual(out['models'],[name]);req=op.return_value.open.call_args.args[0];self.assertEqual(req.get_method(),'GET');self.assertIsNone(req.data);self.assertNotIn('secret-fake',req.full_url);self.assertEqual(op.return_value.open.call_count,1)
