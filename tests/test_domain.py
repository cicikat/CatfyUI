"""Fixture tests for the NOEMA domain layer (studio_domain).

All tests run on throwaway fixture databases/files. They prove migration and
business behaviour on fixtures only -- NOT on the user's real Windows data.
"""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import studio_domain as D

PNG = b"\x89PNG\r\n\x1a\n" + b"fixture-image-bytes" * 8


@pytest.fixture()
def conn(tmp_path):
    c = D.connect(tmp_path / "studio.sqlite")
    D.migrate(c)
    yield c
    c.close()


@pytest.fixture()
def root(tmp_path):
    return tmp_path


def test_migrate_from_legacy_schema_preserves_rows(tmp_path):
    dbp = tmp_path / "studio.sqlite"
    raw = sqlite3.connect(dbp)
    raw.executescript(
        "CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT);"
        "CREATE TABLE assets(id TEXT PRIMARY KEY,path TEXT UNIQUE,name TEXT);"
        "CREATE TABLE jobs(id TEXT PRIMARY KEY,title TEXT,status TEXT,options TEXT,"
        "created REAL,updated REAL,progress REAL DEFAULT 0,stage TEXT,"
        "error TEXT DEFAULT '',output TEXT DEFAULT '',cancel INTEGER DEFAULT 0);"
        "CREATE TABLE agent_runs(id TEXT PRIMARY KEY, updated REAL NOT NULL, value TEXT NOT NULL);")
    raw.execute("INSERT INTO settings VALUES('paused','false')")
    raw.execute("INSERT INTO assets VALUES('legacyid123', '/old/path/a.png', 'a.png')")
    raw.execute("INSERT INTO jobs(id,title,status,options,created,updated,stage) "
                "VALUES('j1','old job','completed','{}',1,2,'done')")
    raw.execute("INSERT INTO agent_runs VALUES('r1', 1.0, '{}')")
    raw.commit(); raw.close()

    c = D.connect(dbp)
    applied = D.migrate(c)
    assert applied == [1, 2, 3]
    assert D.schema_version(c) == 3
    assert D.migrate(c) == []  # idempotent
    assert c.execute("SELECT value FROM settings WHERE key='paused'").fetchone()[0] == "false"
    assert c.execute("SELECT name FROM assets WHERE id='legacyid123'").fetchone()[0] == "a.png"
    job = dict(c.execute("SELECT * FROM jobs WHERE id='j1'").fetchone())
    assert job["status"] == "completed" and job["project_id"] is None
    assert c.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0] == 1
    slugs = {p["slug"] for p in D.list_projects(c)}
    assert {"dream-archive", "liquid-moonlight", "archive"} <= slugs
    cols = [r[1] for r in c.execute("PRAGMA table_info(jobs)")]
    for col in ("project_id", "shot_id", "prompt_version_id", "experiment_case_id"):
        assert col in cols
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    c.close()


def test_import_dedupes_bytes_and_registers(conn, root):
    a = D.import_reference_bytes(conn, root, "dream-archive", "pool.png", PNG,
                                 {"title": "无人的泳池", "learn_what": "学习水面反射"})
    b = D.import_reference_bytes(conn, root, "dream-archive", "pool-copy.png", PNG,
                                 {"title": "泳池副本"})
    assert a["deduplicated"] is False and b["deduplicated"] is True
    assert a["blob"]["sha256"] == b["blob"]["sha256"]
    objects = list((root / "data" / "objects").rglob("*"))
    files = [p for p in objects if p.is_file()]
    assert len(files) == 1, "same bytes must be stored exactly once"
    refs = D.list_references(conn, "dream-archive")
    assert len(refs) == 2
    first = [r for r in refs if r["asset_title"] == "无人的泳池"][0]
    assert first["annotation_status"] == "annotated"
    assert first["file_id"] == a["blob"]["id"]
    pending = [r for r in refs if r["asset_title"] == "泳池副本"][0]
    assert pending["annotation_status"] == "pending"


def test_reference_revision_conflict_and_annotation(conn, root):
    r = D.import_reference_bytes(conn, root, "dream-archive", "x.png", PNG + b"1", {})
    ref = r["reference"]
    assert ref["annotation_status"] == "pending"
    updated = D.update_reference(conn, ref["id"], {"learn_what": "学习低对比光线"}, ref["revision"])
    assert updated["annotation_status"] == "annotated" and updated["revision"] == ref["revision"] + 1
    with pytest.raises(D.DomainError) as e:
        D.update_reference(conn, ref["id"], {"learn_what": "x"}, ref["revision"])
    assert e.value.code == "revision_conflict"


def test_url_only_reference_has_no_fake_file(conn):
    out = D.create_url_reference(conn, "dream-archive",
                                 {"source_url": "https://example.com/ref", "title": "外部参考"})
    assert out["version"] is None
    refs = D.list_references(conn, "dream-archive")
    assert refs[0]["file_id"] is None and refs[0]["source_url"].startswith("https://")


def test_component_style_cross_project_and_versions(conn, root):
    r = D.import_reference_bytes(conn, root, "dream-archive", "light.png", PNG + b"L",
                                 {"learn_what": "学习粉雾层次", "category": "光线"})
    comp = D.create_component(conn, "light", "粉雾漫射光", "diffused daylight, volumetric haze",
                              [r["reference"]["id"]])
    cv1 = comp["current_version"]
    assert cv1["source_reference_ids"] == [r["reference"]["id"]]

    dream_v1 = D.create_style_version(conn, "dream-archive", {
        "core": {"value": "Surreal dreamcore, liminal spaces"},
        "light": {"component_version_id": cv1["id"]},
        "type": {"value": "editorial serif"},  # legacy key must map to typography
    })
    assert dream_v1["version_no"] == 1
    assert dream_v1["resolved"]["light"] == "diffused daylight, volumetric haze"
    assert dream_v1["field_sources"]["light"].startswith("component:")
    assert dream_v1["resolved"]["typography"] == "editorial serif"

    liquid_v1 = D.create_style_version(conn, "liquid-moonlight", {
        "light": {"component_version_id": cv1["id"]}})
    assert liquid_v1["resolved"]["light"] == dream_v1["resolved"]["light"]

    # component evolves -> new immutable version; old style versions unchanged
    cv2 = D.add_component_version(conn, comp["id"], "low contrast dawn light, pink haze")
    assert cv2["version_no"] == 2
    dream_v2 = D.create_style_version(conn, "dream-archive", {
        "core": {"value": "Surreal dreamcore, liminal spaces"},
        "light": {"component_version_id": cv2["id"]},
        "typography": {"value": "editorial serif"},
    })
    assert dream_v2["version_no"] == 2
    again_v1 = D.get_style_version(conn, dream_v1["id"])
    assert again_v1["resolved"]["light"] == "diffused daylight, volumetric haze"
    diff = D.diff_style_versions(conn, dream_v1["id"], dream_v2["id"])
    assert diff["fields"]["light"]["from"] == "diffused daylight, volumetric haze"
    assert diff["fields"]["light"]["to"] == "low contrast dawn light, pink haze"

    # delete protection: reference is a component source
    with pytest.raises(D.DomainError) as e:
        D.delete_reference(conn, r["reference"]["id"])
    assert e.value.code == "dependency_exists"


def test_style_resolution_priority(conn):
    v = D.create_style_version(conn, "dream-archive", {
        "material": {"value": "override wins", "component_version_id": None},
        "lens": {"cleared": True},
        "core": {"value": ""},
    })
    assert v["resolved"]["material"] == "override wins"
    assert v["field_sources"]["material"] == "override"
    assert v["resolved"]["lens"] == "" and v["field_sources"]["lens"] == "cleared"
    assert v["field_sources"]["core"] == "empty"


def test_compile_prompt_single_compiler(conn, root):
    D.create_style_version(conn, "dream-archive", {
        "core": {"value": "Surreal dreamcore"},
        "light": {"value": "diffused daylight"},
        "lens": {"value": "24mm wide angle"},
        "negative": {"value": "oversaturated neon"},
        "palette": {"value": "#B8C9C2, #E8DCD3"},
    })
    p = D.compile_prompt(conn, "dream-archive", purpose="kv",
                         subject="An empty pool above clouds")
    assert "An empty pool above clouds" in p["positive"]
    assert "Surreal dreamcore" in p["positive"] and "diffused daylight" in p["positive"]
    assert "Color palette: #B8C9C2" in p["positive"]
    assert p["negative"] == "oversaturated neon"
    assert p["final_payload"]["positive"] == p["positive"]
    assert p["source_snapshot"]["style_version_no"] == 1

    p3d = D.compile_prompt(conn, "dream-archive", purpose="3d", subject="A door")
    assert "24mm" not in p3d["positive"]
    assert any("lens" in w for w in p3d["source_snapshot"]["warnings"])

    # style v2 must not mutate the already-saved prompt version
    D.create_style_version(conn, "dream-archive", {"core": {"value": "Changed core"}})
    old = D.get_prompt_version(conn, p["id"])
    assert "Surreal dreamcore" in old["positive"]


def test_edges_prevent_cycles(conn, root):
    a = D.import_reference_bytes(conn, root, "dream-archive", "a.png", PNG + b"a", {})
    b = D.import_reference_bytes(conn, root, "dream-archive", "b.png", PNG + b"b", {})
    va, vb = a["version"]["id"], b["version"]["id"]
    D.add_edge(conn, va, vb, "derived_from")
    with pytest.raises(D.DomainError):
        D.add_edge(conn, vb, va, "derived_from")
    with pytest.raises(D.DomainError):
        D.add_edge(conn, va, va, "derived_from")


def test_link_job_context_and_prompt_snapshot(conn):
    conn.execute("INSERT INTO jobs(id,title,status,options,created,updated,stage) "
                 "VALUES('jobctx','t','queued','{}',1,2,'q')")
    conn.commit()
    p = D.compile_prompt(conn, "dream-archive", purpose="h3", subject="corridor dolly")
    D.link_job_context(conn, "jobctx", project_id="dream-archive", prompt_version_id=p["id"])
    row = dict(conn.execute("SELECT project_id,prompt_version_id FROM jobs WHERE id='jobctx'").fetchone())
    proj = D.get_project(conn, "dream-archive")
    assert row["project_id"] == proj["id"] and row["prompt_version_id"] == p["id"]
    # later style changes must not rewrite the enqueued prompt snapshot
    D.create_style_version(conn, "dream-archive", {"core": {"value": "unrelated later style"}})
    assert D.get_prompt_version(conn, p["id"])["positive"] == p["positive"]


def test_register_job_output_idempotent(conn, root, tmp_path):
    out = tmp_path / "video.mp4"
    out.write_bytes(b"fake-mp4-bytes")
    conn.execute("INSERT INTO jobs(id,title,status,options,created,updated,stage) "
                 "VALUES('job1','走廊漫游','completed','{}',1,2,'done')")
    conn.commit()
    v1, created1 = D.register_job_output(conn, root, "job1", out,
                                         project_id="dream-archive", tool="h3-light")
    v2, created2 = D.register_job_output(conn, root, "job1", out,
                                         project_id="dream-archive", tool="h3-light")
    assert created1 is True and created2 is False and v1["id"] == v2["id"]
    assert not list((root / "data" / "objects").rglob("*.mp4")), \
        "job outputs are linked, never copied into the object store"
