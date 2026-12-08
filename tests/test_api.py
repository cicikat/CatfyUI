"""HTTP-level fixture tests: legacy API regression + /api/v1 NOEMA slice.

Runs the real server.py from a throwaway copy on a fixture port. No user
data, no engines: H3/Wan report not-ready, so generation itself is NOT
exercised here (marked unverified on real hardware in the baseline doc).
"""
import io
import os
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

REPO = Path(__file__).resolve().parent.parent
PORT = 8891
BASE = f"http://127.0.0.1:{PORT}"


def png_bytes(color=(180, 200, 190)):
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    work = tmp_path_factory.mktemp("catfy")
    for pat in ("*.py", "*.html", "*.js", "*.css", "*.csv"):
        for f in REPO.glob(pat):
            shutil.copy2(f, work / f.name)
    env = dict(os.environ, VIDEO_STUDIO_PORT=str(PORT), CATFYUI_H3_ROOT=str(work / "engines/H3"), CATFYUI_COMFY_ROOT=str(work / "engines/ComfyUI"), PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.Popen([sys.executable, str(work / "server.py")], cwd=work,
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        for _ in range(60):
            try:
                get("/api/state")
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("fixture server did not start")
        yield work
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def req(path, data=None, raw=None, headers=None):
    h = {"Content-Type": "application/json"}
    if headers:
        h.update(headers)
    body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    r = urllib.request.Request(BASE + path, data=body, headers=h,
                               method="POST" if (data is not None or raw is not None) else "GET")
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as resp:
        return json.loads(resp.read() or b"{}")


def test_legacy_surface_still_works(server):
    state = get("/api/state")
    assert "jobs" in state and "workflows" in state and "drafts" in state
    assert get("/api/assets") == []
    agent = get("/api/agent")
    assert "runs" in agent and "config" in agent
    # legacy upload -> legacy asset id contract unchanged
    status, out = req("/api/upload?name=legacy.png", raw=png_bytes(),
                      headers={"Content-Type": "application/octet-stream"})
    assert status == 200 and len(out["id"]) == 24 and out["url"].startswith("/media/asset/")
    with urllib.request.urlopen(BASE + out["url"], timeout=10) as resp:
        assert resp.status == 200


def test_v1_reference_slice_end_to_end(server):
    projects = get("/api/v1/projects")["projects"]
    slugs = {p["slug"] for p in projects}
    assert "dream-archive" in slugs

    q = urllib.parse.urlencode({"name": "pool.png", "project_id": "dream-archive",
                                "learn_what": "学习水面反射与建筑留白", "category": "空间",
                                "tags": "泳池,留白", "palette": "#B8C9C2,#E8DCD3"})
    status, out = req(f"/api/v1/references/upload?{q}", raw=png_bytes(),
                      headers={"Content-Type": "application/octet-stream"})
    assert status == 200 and out["deduplicated"] is False
    blob_id = out["blob"]["id"]

    status, out2 = req(f"/api/v1/references/upload?{q}", raw=png_bytes(),
                       headers={"Content-Type": "application/octet-stream"})
    assert status == 200 and out2["deduplicated"] is True

    refs = get("/api/v1/references?project_id=dream-archive")["references"]
    assert len(refs) == 2
    assert refs[0]["annotation_status"] == "annotated"
    assert refs[0]["tags"] == ["泳池", "留白"]

    with urllib.request.urlopen(BASE + f"/media/blob/{blob_id}", timeout=10) as resp:
        assert resp.status == 200 and resp.headers.get_content_type() == "image/png"

    # revision conflict surfaces as HTTP 409 with a stable code
    ref = refs[0]
    status, out3 = req("/api/v1/references/update",
                       {"id": ref["id"], "revision": ref["revision"] + 9,
                        "fields": {"learn_what": "x"}})
    assert status == 409 and out3["code"] == "revision_conflict"


def test_v1_style_component_prompt_flow(server):
    refs = get("/api/v1/references?project_id=dream-archive")["references"]
    status, comp = req("/api/v1/components",
                       {"kind": "light", "name": "粉雾漫射光",
                        "content": "diffused daylight, subtle volumetric haze",
                        "source_reference_ids": [refs[0]["id"]]})
    assert status == 200
    cv1 = comp["current_version"]["id"]

    status, v1 = req("/api/v1/styles",
                     {"project_id": "dream-archive",
                      "fields": {"core": {"value": "Surreal dreamcore"},
                                 "light": {"component_version_id": cv1},
                                 "negative": {"value": "oversaturated neon"}}})
    assert status == 200 and v1["version_no"] == 1
    assert v1["resolved"]["light"] == "diffused daylight, subtle volumetric haze"

    status, liquid = req("/api/v1/styles",
                         {"project_id": "liquid-moonlight",
                          "fields": {"light": {"component_version_id": cv1}}})
    assert status == 200 and liquid["resolved"]["light"] == v1["resolved"]["light"]

    status, cv2 = req("/api/v1/components/version",
                      {"component_id": comp["id"], "content": "low contrast dawn light"})
    assert status == 200 and cv2["version_no"] == 2
    status, v2 = req("/api/v1/styles",
                     {"project_id": "dream-archive",
                      "fields": {"core": {"value": "Surreal dreamcore"},
                                 "light": {"component_version_id": cv2["id"]},
                                 "negative": {"value": "oversaturated neon"}}})
    assert status == 200 and v2["version_no"] == 2
    old = get(f"/api/v1/styles/{v1['id']}")
    assert old["resolved"]["light"] == "diffused daylight, subtle volumetric haze"
    diff = get(f"/api/v1/styles/diff?from={v1['id']}&to={v2['id']}")
    assert diff["fields"]["light"]["to"] == "low contrast dawn light"

    status, prompt = req("/api/v1/prompts/compile",
                         {"project_id": "dream-archive", "purpose": "kv",
                          "subject": "An empty pool above clouds",
                          "style_version_id": v1["id"]})
    assert status == 200
    assert "An empty pool above clouds" in prompt["positive"]
    assert "diffused daylight" in prompt["positive"]
    assert prompt["negative"] == "oversaturated neon"
    assert prompt["source_snapshot"]["style_version_no"] == 1
