"""Process-local provider settings; fixed endpoints, one explicit request, no retries."""
from dataclasses import dataclass, field
import json
import re
import threading
from urllib import request, error
from basketball_tactics.llm import ReviewError, gemini_request, _NoRedirect, MAX_RESPONSE_BYTES, upstream_http_error

PROVIDERS={"offline":"本機戰術推演","openai":"OpenAI (ChatGPT)","gemini":"Google Gemini","claude":"Anthropic Claude","ollama":"Llama (Ollama 本機)","groq":"Llama (Groq API)"}
@dataclass(frozen=True)
class ProviderConfig:
    provider:str="offline"
    model:str=""
    api_key:str=field(default="",repr=False)
    revision:int=0
    @property
    def configured(self):return self.provider!="offline" and (self.provider=="ollama" or bool(self.api_key))

class Settings:
    def __init__(self):
        self._lock=threading.Lock();self._value=ProviderConfig()
    def get(self):
        with self._lock:return self._value
    def set(self,body):
        if not isinstance(body,dict) or set(body)!={"provider","model","api_key"}:
            raise ReviewError("config_invalid","設定格式不正確。",400)
        p,m,k=(body[x] for x in ("provider","model","api_key"))
        if not all(isinstance(x,str) for x in (p,m,k)) or p not in PROVIDERS:
            raise ReviewError("config_invalid","請選擇有效的 LLM 服務。",400)
        m=m.strip();k=k.strip()
        if p=="offline":m=k=""
        else:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}",m) or ".." in m:
                raise ReviewError("config_invalid","請輸入供應商提供的模型 ID。",400)
            if p=="gemini" and not re.fullmatch(r"gemini-[A-Za-z0-9][A-Za-z0-9.-]{0,99}",m):
                raise ReviewError("config_invalid","請輸入 Gemini 模型 ID。",400)
            if p=="ollama":k=""
            elif not re.fullmatch(r"[!-~]{1,1024}",k):
                raise ReviewError("config_invalid","請輸入有效 API Key。",400)
        with self._lock:
            self._value=ProviderConfig(p,m,k,self._value.revision+1)
            return public_status(self._value)

def configured(c):return getattr(c,"configured",bool(c.api_key))
def provider(c):return getattr(c,"provider","gemini")
def public_status(c):
    p=provider(c)
    return {"provider":p,"label":PROVIDERS[p],"model":c.model,"configured":configured(c),
            "revision":getattr(c,"revision",0),"reason":"" if configured(c) else "本機推演模式；未呼叫外部 API。"}

def check_revision(c,expected):
    if expected is not None and (type(expected) is not int or expected!=getattr(c,"revision",0)):
        raise ReviewError("config_changed","LLM 設定已變更，請確認後重新送出。",409)

def call(payload,c):
    p=provider(c)
    if p=="gemini":return gemini_request(payload,c)
    if not configured(c):raise ReviewError("not_configured","未設定 LLM；本機戰術推演仍可使用。",503)
    system=payload["systemInstruction"]["parts"][0]["text"]
    user=payload["contents"][0]["parts"][0]["text"]
    schema=payload["generationConfig"]["responseJsonSchema"]
    system+="\n只輸出一個完整 JSON 物件，符合以下 JSON Schema，不要 Markdown：\n"+json.dumps(schema,ensure_ascii=False)
    messages=[{"role":"system","content":system},{"role":"user","content":user}]
    headers={"Content-Type":"application/json"}
    if p in ("openai","groq"):
        url="https://api.openai.com/v1/chat/completions" if p=="openai" else "https://api.groq.com/openai/v1/chat/completions"
        headers["Authorization"]="Bearer "+c.api_key
        body={"model":c.model,"messages":messages,"max_completion_tokens":6000,"response_format":{"type":"json_object"}}
    elif p=="claude":
        url="https://api.anthropic.com/v1/messages"
        headers.update({"x-api-key":c.api_key,"anthropic-version":"2023-06-01"})
        body={"model":c.model,"system":system,"messages":[messages[1]],"max_tokens":6000}
    elif p=="ollama":
        url="http://127.0.0.1:11434/api/chat"
        body={"model":c.model,"messages":messages,"format":schema,"stream":False,"options":{"num_predict":6000,"num_ctx":16384}}
    else:raise ReviewError("not_configured","請選擇 LLM 供應商。",503)
    if "answer" in schema.get("properties", {}):
        if p in ("openai","groq"): body["max_completion_tokens"]=1500
        elif p=="claude": body["max_tokens"]=1500
        elif p=="ollama": body["options"]["num_predict"]=1500
    req=request.Request(url,data=json.dumps(body,ensure_ascii=False).encode(),headers=headers,method="POST")
    try:
        # Do not forward API credentials through configured HTTP proxies or redirects.
        with request.build_opener(request.ProxyHandler({}),_NoRedirect).open(req,timeout=180 if p=="ollama" else 90) as response:
            raw=response.read(MAX_RESPONSE_BYTES+1)
        if len(raw)>MAX_RESPONSE_BYTES:raise ValueError("size")
        data=json.loads(raw)
        return normalize(p,data)
    except error.HTTPError as exc:
        raise upstream_http_error(PROVIDERS[p], exc.code) from None
    except (TimeoutError,error.URLError,OSError):
        raise ReviewError("upstream_connection_error","連線失敗或逾時；未自動重試。") from None
    except (ValueError,TypeError,KeyError,IndexError,AttributeError):
        raise ReviewError("upstream_invalid","服務未回傳完整分析。") from None

def normalize(p,data):
    """Normalize only complete text and bounded usage into existing review validator."""
    if p in ("openai","groq"):
        choice=data["choices"]; 
        if len(choice)!=1:raise ValueError("choices")
        item=choice[0];complete=item["finish_reason"]=="stop";content=item["message"]["content"]
        u=data.get("usage") or {};tokens={"promptTokenCount":u.get("prompt_tokens"),"candidatesTokenCount":u.get("completion_tokens"),"totalTokenCount":u.get("total_tokens")}
    elif p=="claude":
        complete=data["stop_reason"]=="end_turn"
        content="".join(x["text"] for x in data["content"] if x.get("type")=="text")
        u=data.get("usage") or {};tokens={"promptTokenCount":u.get("input_tokens"),"candidatesTokenCount":u.get("output_tokens")}
    else:
        complete=data.get("done") is True and data.get("done_reason")=="stop"
        content=data["message"]["content"];tokens={"promptTokenCount":data.get("prompt_eval_count"),"candidatesTokenCount":data.get("eval_count")}
    if not complete or not isinstance(content,str) or not content.strip():
        raise ReviewError("upstream_incomplete","模型未完成完整講評；不顯示部分結果，也不自動重試。")
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":content}]}}],
            "usageMetadata":{k:v for k,v in tokens.items() if type(v) is int and 0<=v<=100_000_000}}


def list_models(body):
    """Explicit metadata-only request; never generates text or changes settings."""
    if not isinstance(body,dict) or set(body)!={"provider","api_key"}:
        raise ReviewError("config_invalid","模型查詢格式錯誤。",400)
    p,k=body["provider"],body["api_key"]
    if not isinstance(p,str) or p not in PROVIDERS or p=="offline" or not isinstance(k,str):
        raise ReviewError("config_invalid","請選擇線上服務或 Ollama。",400)
    k=k.strip()
    if p!="ollama" and not re.fullmatch(r"[!-~]{1,1024}",k):
        raise ReviewError("config_invalid","請輸入 API Key 後查詢模型。",400)
    urls={"gemini":"https://generativelanguage.googleapis.com/v1beta/models?pageSize=100",
          "openai":"https://api.openai.com/v1/models","groq":"https://api.groq.com/openai/v1/models",
          "claude":"https://api.anthropic.com/v1/models?limit=100","ollama":"http://127.0.0.1:11434/api/tags"}
    headers={}
    if p=="gemini":headers["x-goog-api-key"]=k
    elif p=="claude":headers.update({"x-api-key":k,"anthropic-version":"2023-06-01"})
    elif p!="ollama":headers["Authorization"]="Bearer "+k
    try:
        req=request.Request(urls[p],headers=headers,method="GET")
        with request.build_opener(request.ProxyHandler({}),_NoRedirect).open(req,timeout=25) as response:
            raw=response.read(MAX_RESPONSE_BYTES+1)
        if len(raw)>MAX_RESPONSE_BYTES:raise ValueError("size")
        data=json.loads(raw); models=[]
        for item in data["models" if p in ("gemini","ollama") else "data"]:
            if p=="gemini" and "generateContent" not in item.get("supportedGenerationMethods",[]):continue
            name=item.get("name" if p in ("gemini","ollama") else "id", "")
            if not isinstance(name,str):continue
            if p=="gemini":name=name.removeprefix("models/")
            if p=="gemini" and not re.fullmatch(r"gemini-[A-Za-z0-9][A-Za-z0-9.-]{0,99}",name):continue
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}",name) and ".." not in name and (not k or k not in name):models.append(name)
        return {"models":sorted(set(models))[:500],"partial":bool(data.get("nextPageToken") or data.get("has_more") or len(set(models))>500)}
    except error.HTTPError as exc:raise upstream_http_error(PROVIDERS[p],exc.code) from None
    except (TimeoutError,error.URLError,OSError):raise ReviewError("upstream_connection_error","模型清單連線失敗或逾時；未重試。") from None
    except (ValueError,TypeError,KeyError,AttributeError):raise ReviewError("upstream_invalid","無法解析模型清單。") from None
