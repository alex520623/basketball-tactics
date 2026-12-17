"""Loopback import API. Tests never download or run GPU inference."""
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import threading
import time

import pytest

from basketball_tactics.preview import create_server
from basketball_tactics.web_import import ImportManager, ImportErrorHTTP, verify_result, MAX_UPLOAD

URL="https://www.youtube.com/shorts/E_xample123"
HEADERS={"Content-Type":"application/json","X-Requested-With":"basketball-tactics"}


def make_manager(tmp_path, runner=None):
    legacy=tmp_path/"legacy"
    legacy.mkdir(exist_ok=True)
    return ImportManager(tmp_path/"imports",legacy,**({"runner":runner} if runner else {}))


def wait_finished(m, timeout=8):
    until=time.monotonic()+timeout
    while m.status()["busy"] and time.monotonic()<until:
        time.sleep(.02)
    assert not m.status()["busy"]
    return m.status()["jobs"][0]


def request(server,path,method="GET",body=None,headers=None):
    c=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=6)
    try:
        c.request(method,path,body=body,headers=headers or {})
        res=c.getresponse()
        return res.status,dict(res.getheaders()),res.read()
    finally:
        c.close()


@pytest.fixture
def web_server():
    instances=[]
    def start(m,base=None):
        server=create_server(base,port=0,import_manager=m)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start();instances.append((server,thread))
        return server
    yield start
    for server,thread in instances:
        server.shutdown();server.server_close();thread.join(timeout=5)


def test_permission_and_no_arbitrary_path(tmp_path,web_server):
    def forbidden(**_):
        pytest.fail("invalid request started worker")
    m=make_manager(tmp_path,forbidden)
    server=web_server(m)
    for payload in ({"url":URL,"permission":False},
                    {"url":"https://example.com/shorts/E_xample123","permission":True},
                    {"url":URL,"permission":True,"local_path":"C:/private.mp4"}):
        assert request(server,"/api/import/jobs","POST",json.dumps(payload),HEADERS)[0]==400
    assert request(server,"/api/import/jobs","POST",json.dumps({"url":URL,"permission":True}),
                   {**HEADERS,"Origin":"https://example.com"})[0]==403
    assert request(server,"/api/import/jobs","POST",json.dumps({"url":URL,"permission":True}),
                   {"Content-Type":"application/json"})[0]==403
    assert m.status()["jobs"]==[]
    assert request(server,"/api/import/jobs",headers={"Host":"evil.example"})[0]==403
    assert request(server,"/data/../.env")[0]==404
    assert request(server,"/api/import/jobs/"+"a"*32+"/../../.env")[0]==404
    manifest=json.loads(request(server,"/data/manifest.json")[2])
    assert manifest["web_import_enabled"] and manifest["clips"]==[]
    assert request(server,"/video-import.mjs")[0]==200


def test_failure_busy_and_restart(tmp_path,web_server):
    release=threading.Event()
    def fail(**_):
        release.wait(5)
        raise RuntimeError("mock failure")
    m=make_manager(tmp_path,fail)
    server=web_server(m)
    try:
        code,_,body=request(server,"/api/import/jobs","POST",json.dumps({"url":URL,"permission":True}),HEADERS)
        assert code==202
        jid=json.loads(body)["job_id"]
        assert m.status()["busy"]
        assert request(server,"/api/import/jobs","POST",json.dumps({"url":URL,"permission":True}),HEADERS)[0]==409
        assert request(server,f"/api/import/jobs/{jid}/tracking.json")[0]==404
    finally:
        release.set()
    assert wait_finished(m)["state"]=="failed"
    recovered=ImportManager(m.root,m.legacy_root,runner=fail)
    assert recovered.status()["jobs"][0]["state"]=="failed"
    assert recovered.catalog()==[]


def test_upload_uses_fixed_file_and_explicit_consent(tmp_path,web_server):
    observed=[]
    def fail(**kw):
        path=kw["local_video"]
        observed.append((path.name,path.read_bytes(),kw["authorized_download"],kw["permission_attested"]))
        raise RuntimeError("mock intentionally stops before model")
    m=make_manager(tmp_path,fail);server=web_server(m)
    headers={"Content-Type":"video/mp4","X-Requested-With":"basketball-tactics","X-Shorts-URL":URL,
             "X-Import-Permission":"false"}
    assert request(server,"/api/import/local","POST",b"mock",headers)[0]==400
    headers["X-Import-Permission"]="true"
    assert request(server,"/api/import/local","POST",b"mock",headers)[0]==202
    assert wait_finished(m)["state"]=="failed"
    assert observed==[("source.mp4",b"mock",False,True)]
    with pytest.raises(ImportErrorHTTP) as exc:
        m.submit(URL,True,stream=io.BytesIO(b""),size=MAX_UPLOAD+1)
    assert exc.value.status==413


@pytest.fixture
def real_seeds():
    roots=[os.environ.get(f"VIDEO_I5C_SEED_{i}") for i in (1,2)]
    if not all(roots):
        pytest.skip("Provide both real I5B receipts via VIDEO_I5C_SEED_1 and VIDEO_I5C_SEED_2")
    return [Path(p) for p in roots]


def test_real_seed_catalog_and_downloads(tmp_path,web_server,real_seeds):
    # Keep one base viewer dataset exactly intact; append a different real import.
    r1,e1=verify_result(real_seeds[0])
    r2,e2=verify_result(real_seeds[1])
    base=real_seeds[0]/"screened/export"
    legacy=tmp_path/"legacy";legacy.mkdir()
    m=ImportManager(tmp_path/"jobs",legacy,reserved_ids=[e1["clip_id"]])
    m.seed(real_seeds[1]);m.seed(real_seeds[1])
    server=web_server(m,base)
    code,_,raw=request(server,"/data/manifest.json")
    assert code==200
    data=json.loads(raw)
    assert [e["clip_id"] for e in data["clips"]]==[e1["clip_id"],e2["clip_id"]]
    assert data["clips"][0]==e1
    assert request(server,"/data/"+e1["path"])[2]==(base/e1["path"]).read_bytes()
    assert request(server,"/data/"+e2["path"])[2]==(real_seeds[1]/r2["outputs"]["viewer_clip"]["path"]).read_bytes()
    jobs=json.loads(request(server,"/api/import/jobs")[2])["jobs"]
    assert len(jobs)==1 and jobs[0]["state"]=="passed"
    for name,k in (("tracking.json","tracking"),("quality.json","quality_report"),("ball-pixels.json","ball_image_observations")):
        code,headers,raw=request(server,jobs[0]["downloads"][name])
        assert code==200 and "attachment" in headers["Content-Disposition"]
        assert raw==(real_seeds[1]/r2["outputs"][k]["path"]).read_bytes()
    # Imported data may not activate the legacy S2-backed cloud LLM route.
    assert request(server,"/api/llm/input/"+e2["clip_id"])[0]==422
    restarted=ImportManager(m.root,m.legacy_root,reserved_ids=[e1["clip_id"]])
    assert restarted.catalog()==[e2]


def test_mocked_fresh_web_job_publishes_real_result(tmp_path,web_server,real_seeds):
    r,e=verify_result(real_seeds[0])
    def prepared(**kw):
        assert kw["url"]==r["source"]["canonical_url"] and kw["authorized_download"]
        assert kw["permission_attested"]
        shutil.copytree(real_seeds[0],kw["output_dir"])
    m=make_manager(tmp_path,prepared);server=web_server(m)
    assert json.loads(request(server,"/data/manifest.json")[2])["clips"]==[]
    code,_,_=request(server,"/api/import/jobs","POST",json.dumps({"url":r["source"]["canonical_url"],"permission":True}),HEADERS)
    assert code==202
    assert wait_finished(m)["state"]=="passed"
    manifest=json.loads(request(server,"/data/manifest.json")[2])
    assert manifest["clips"]==[e]
    assert request(server,"/data/"+e["path"])[0]==200
    # A changed published file cannot be downloaded/served as a verified import.
    j=m.status()["jobs"][0]
    f=m.root/j["job_id"]/"result"/r["outputs"]["tracking"]["path"]
    f.write_bytes(b"tampered")
    assert request(server,j["downloads"]["tracking.json"])[0]==409


def test_repair_route_allowlist_and_origin(tmp_path,web_server):
    m=make_manager(tmp_path)
    server=web_server(m)
    header={"X-Requested-With":"basketball-tactics"}
    cid="video-shorts-E_xample123"
    assert request(server,"/video-repair.mjs")[0]==200
    assert request(server,f"/api/video-repair/{cid}")[0]==403
    assert request(server,f"/api/video-repair/{cid}",headers={**header,"Origin":"https://evil.example"})[0]==403
    assert request(server,f"/api/video-repair/{cid}",headers=header)[0]==404
    assert request(server,"/api/video-repair/../../.env",headers=header)[0]==404


@pytest.mark.parametrize(("env_key","expected"),[
    ("VIDEO_I5C_SEED_1",(27,55,65)),
    ("VIDEO_I5C_SEED_2",(16,24,24)),
    ("VIDEO_I9B_SEGMENT",(38,61,73)),
])
def test_repair_real_import_read_only(tmp_path,web_server,env_key,expected):
    source=os.environ.get(env_key)
    if not source:
        pytest.skip(f"{env_key} complete I5B result and original I3 required")
    m=make_manager(tmp_path)
    m.seed(source)
    server=web_server(m)
    cid=m.catalog()[0]["clip_id"]
    job=m.status()["jobs"][0]
    jid=job["job_id"]
    header={"X-Requested-With":"basketball-tactics"}
    tracking_url=f"/api/import/jobs/{jid}/tracking.json"
    clip_url=f"/data/clips/{cid}.json"
    evidence_url=f"/api/video-analysis/evidence/{cid}"
    def snapshot():
        track=request(server,tracking_url)
        clip=request(server,clip_url)
        evidence=request(server,evidence_url)
        assert track[0]==clip[0]==evidence[0]==200
        d=json.loads(evidence[2])
        return track[2],clip[2],d["packet"],d["input_evidence_sha256"]
    before=snapshot()
    code,_,raw=request(server,f"/api/video-repair/{cid}",headers=header)
    assert code==200,raw[:500]
    doc=json.loads(raw)
    import hashlib
    assert doc["classification"]=="experimental_imputed_hypotheses_not_observations"
    assert doc["viewer_clip_sha256"]==hashlib.sha256(before[1]).hexdigest()
    assert doc["tracking_sha256"]==hashlib.sha256(before[0]).hexdigest()
    assert doc["default_preview"]=={"method":"linear","endpoint_span_ms":120}
    r=doc["real_gap_hypotheses"]
    for h,count in zip(("120","200","400"),expected):
        assert r["accepted_candidate_points_by_horizon"][h]==dict.fromkeys(("linear","kalman_rts"),count)
    original=json.loads(before[0])
    for g in r["gaps"]:
        for choice in g["methods"].values():
            for point in choice["points"]:
                idx=point["frame_index"]
                assert point["observation_status"]=="imputed_hypothesis"
                assert point["t_ms"]==original["frames"][idx]["t_ms"]
                assert not any(p["player_id"]==g["player_id"] for p in original["frames"][idx]["players"])
                assert 0<=point["x"]<=94 and 0<=point["y"]<=50
    assert before==snapshot()
    # A verified seed remains readable; repair must fail closed if its input changes.
    path=m.root/jid/"result/screened/candidate_tracking.json"
    path.write_bytes(path.read_bytes()+b" ")
    assert request(server,f"/api/video-repair/{cid}",headers=header)[0]==409
