"""NOEMA domain layer for CatfyUI: projects, aesthetic references, style
components/bibles, prompt versions, unified asset versions and experiments.

This module is the ONLY new business-data path. It operates on the existing
``data/studio.sqlite`` (same file the legacy server uses) and the existing
``assets``/``jobs`` tables; it never creates a second database, queue or
asset store. Legacy asset IDs (sha256 of absolute path, truncated) stay
resolvable through ``asset_versions.legacy_asset_id``.
"""
import hashlib
import json
import mimetypes
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

COMPILER_VERSION = "catfy-compiler/1.0"
STYLE_FIELDS = ["palette", "core", "material", "light", "lens",
                "composition", "motifs", "typography", "negative"]
FIELD_ALIASES = {"type": "typography", "motif": "motifs"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
MAX_IMPORT_BYTES = 80 * 1024 * 1024


class DomainError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _now():
    return datetime.now(timezone.utc).isoformat()


def _uid():
    return uuid.uuid4().hex


def _dumps(v):
    return json.dumps(v, ensure_ascii=False)


def _loads(v, default=None):
    if v is None:
        return default
    try:
        return json.loads(v)
    except (ValueError, TypeError):
        return default


def connect(db_path):
    conn = sqlite3.connect(str(db_path), timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=20000")
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    return conn


# ---------------------------------------------------------------- migrations
_LEGACY_DDL = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY,path TEXT UNIQUE,name TEXT);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,title TEXT,status TEXT,options TEXT,created REAL,updated REAL,progress REAL DEFAULT 0,stage TEXT,error TEXT DEFAULT '',output TEXT DEFAULT '',cancel INTEGER DEFAULT 0);
"""

_DOMAIN_DDL = """
CREATE TABLE IF NOT EXISTS projects(
  id TEXT PRIMARY KEY, slug TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  brief TEXT DEFAULT '', status TEXT DEFAULT 'active',
  cover_version_id TEXT, revision INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS blobs(
  id TEXT PRIMARY KEY, sha256 TEXT UNIQUE NOT NULL, size INTEGER NOT NULL,
  mime TEXT DEFAULT '', storage_kind TEXT NOT NULL DEFAULT 'managed',
  relative_path TEXT DEFAULT '', external_path TEXT DEFAULT '',
  availability TEXT NOT NULL DEFAULT 'present', metadata TEXT DEFAULT '{}',
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS asset_versions(
  id TEXT PRIMARY KEY, asset_id TEXT NOT NULL, version_no INTEGER NOT NULL,
  file_id TEXT REFERENCES blobs(id), prompt_version_id TEXT,
  job_id TEXT, manual_run_id TEXT, tool TEXT DEFAULT '',
  source TEXT DEFAULT '', status TEXT DEFAULT 'candidate',
  rating INTEGER, note TEXT DEFAULT '',
  legacy_asset_id TEXT, created_at TEXT NOT NULL,
  UNIQUE(asset_id, version_no));
CREATE TABLE IF NOT EXISTS domain_assets(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT DEFAULT 'image',
  archive_status TEXT DEFAULT 'active', current_version_id TEXT,
  revision INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reference_items(
  id TEXT PRIMARY KEY, asset_id TEXT NOT NULL, version_id TEXT,
  source_url TEXT DEFAULT '', creator TEXT DEFAULT '',
  rights_status TEXT NOT NULL DEFAULT 'unknown',
  learn_what TEXT DEFAULT '', annotation_status TEXT NOT NULL DEFAULT 'pending',
  category TEXT DEFAULT '', tags TEXT DEFAULT '[]', palette TEXT DEFAULT '[]',
  notes TEXT DEFAULT '', revision INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS project_assets(
  project_id TEXT NOT NULL REFERENCES projects(id), asset_id TEXT NOT NULL,
  role TEXT DEFAULT 'reference', created_at TEXT NOT NULL,
  PRIMARY KEY(project_id, asset_id, role));
CREATE TABLE IF NOT EXISTS style_components(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL,
  scope TEXT NOT NULL DEFAULT 'shared', current_version_id TEXT,
  revision INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS component_versions(
  id TEXT PRIMARY KEY, component_id TEXT NOT NULL REFERENCES style_components(id),
  version_no INTEGER NOT NULL, content TEXT NOT NULL DEFAULT '',
  source_reference_ids TEXT DEFAULT '[]', note TEXT DEFAULT '',
  created_at TEXT NOT NULL, UNIQUE(component_id, version_no));
CREATE TABLE IF NOT EXISTS style_versions(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
  version_no INTEGER NOT NULL, fields TEXT NOT NULL DEFAULT '{}',
  field_sources TEXT NOT NULL DEFAULT '{}', resolved TEXT NOT NULL DEFAULT '{}',
  note TEXT DEFAULT '', created_at TEXT NOT NULL,
  UNIQUE(project_id, version_no));
CREATE TABLE IF NOT EXISTS prompt_versions(
  id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(id),
  purpose TEXT NOT NULL DEFAULT 'kv', subject TEXT DEFAULT '',
  selected_fields TEXT DEFAULT '[]', style_version_id TEXT,
  template_version TEXT DEFAULT '', compiler_version TEXT DEFAULT '',
  positive TEXT DEFAULT '', negative TEXT DEFAULT '', final_payload TEXT DEFAULT '{}',
  source TEXT DEFAULT 'compiled', source_snapshot TEXT DEFAULT '{}',
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS shots(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
  shot_no TEXT DEFAULT '', seq INTEGER DEFAULT 0, target_seconds REAL,
  selected_version_id TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deliveries(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
  name TEXT DEFAULT '', kind TEXT DEFAULT '', spec TEXT DEFAULT '',
  version_id TEXT, external_url TEXT DEFAULT '', status TEXT DEFAULT 'planned',
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS asset_edges(
  id TEXT PRIMARY KEY, from_version_id TEXT NOT NULL, to_version_id TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'derived_from', created_at TEXT NOT NULL,
  UNIQUE(from_version_id, to_version_id, role));
CREATE TABLE IF NOT EXISTS experiments(
  id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(id),
  scene TEXT DEFAULT '', fixed_inputs TEXT DEFAULT '{}', criteria TEXT DEFAULT '',
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS experiment_cases(
  id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL REFERENCES experiments(id),
  label TEXT DEFAULT '', change_desc TEXT DEFAULT '',
  job_id TEXT, manual_run_id TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS manual_runs(
  id TEXT PRIMARY KEY, tool TEXT DEFAULT '', params TEXT DEFAULT '{}',
  note TEXT DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evaluations(
  id TEXT PRIMARY KEY, job_id TEXT, manual_run_id TEXT,
  clarity INTEGER, temporal INTEGER, material INTEGER, adherence INTEGER,
  elapsed TEXT DEFAULT '', peak_vram_mib INTEGER, note TEXT DEFAULT '',
  evaluator TEXT DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS presets(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, scene TEXT DEFAULT '',
  current_version_id TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS preset_versions(
  id TEXT PRIMARY KEY, preset_id TEXT NOT NULL REFERENCES presets(id),
  version_no INTEGER NOT NULL, engine TEXT DEFAULT '', params TEXT DEFAULT '{}',
  source_case_id TEXT, approval_status TEXT DEFAULT 'unverified',
  limits TEXT DEFAULT '', created_at TEXT NOT NULL,
  UNIQUE(preset_id, version_no));
"""


def _migrate_v1(conn):
    conn.executescript(_LEGACY_DDL)
    conn.executescript(_DOMAIN_DDL)


def _migrate_v2(conn):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(jobs)")]
    for col in ("project_id", "shot_id", "prompt_version_id", "experiment_case_id"):
        if col not in cols:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT")
    idx = [r[1] for r in conn.execute("PRAGMA index_list(asset_versions)")]
    if "idx_asset_versions_job" not in idx:
        conn.execute("CREATE UNIQUE INDEX idx_asset_versions_job "
                     "ON asset_versions(job_id) WHERE job_id IS NOT NULL")


def _migrate_v3(conn):
    seeds = [
        ("dream-archive", "梦境档案馆", "当前创作主项目（先行）"),
        ("liquid-moonlight", "液态月光", "后续项目；M03 验收用于跨项目组件引用"),
        ("archive", "历史归档", "承接合并前未归属的历史任务与资产"),
    ]
    for slug, name, brief in seeds:
        conn.execute(
            "INSERT OR IGNORE INTO projects(id,slug,name,brief,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?)", (_uid(), slug, name, brief, _now(), _now()))


MIGRATIONS = [(1, _migrate_v1), (2, _migrate_v2), (3, _migrate_v3)]


def migrate(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations("
                 "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    applied = []
    for version, fn in MIGRATIONS:
        if version in done:
            continue
        fn(conn)
        conn.execute("INSERT INTO schema_migrations VALUES(?,?)", (version, _now()))
        applied.append(version)
    conn.commit()
    return applied


def schema_version(conn):
    try:
        row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        return row[0] or 0
    except sqlite3.Error:
        return 0


# ------------------------------------------------------------------ projects
def create_project(conn, name, slug=None, brief=""):
    name = str(name or "").strip()
    if not name:
        raise DomainError("validation", "项目名不能为空")
    slug = (slug or "").strip().lower() or _uid()[:12]
    pid = _uid()
    try:
        conn.execute("INSERT INTO projects(id,slug,name,brief,created_at,updated_at) "
                     "VALUES(?,?,?,?,?,?)", (pid, slug, name, brief, _now(), _now()))
        conn.commit()
    except sqlite3.IntegrityError:
        raise DomainError("validation", f"项目 slug 已存在：{slug}")
    return get_project(conn, pid)


def get_project(conn, pid):
    row = conn.execute("SELECT * FROM projects WHERE id=? OR slug=?", (pid, pid)).fetchone()
    if not row:
        raise DomainError("file_missing", "项目不存在")
    return dict(row)


def list_projects(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY created_at,slug")]


# --------------------------------------------------------------------- blobs
def store_blob(conn, root, data, filename="", mime=""):
    if not data:
        raise DomainError("validation", "空文件")
    if len(data) > MAX_IMPORT_BYTES:
        raise DomainError("validation", "文件超过 80 MB 上限")
    sha = hashlib.sha256(data).hexdigest()
    row = conn.execute("SELECT * FROM blobs WHERE sha256=?", (sha,)).fetchone()
    if row:
        return dict(row), True
    ext = Path(filename or "").suffix.lower()
    rel = f"data/objects/{sha[:2]}/{sha}{ext}"
    dest = Path(root) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.with_suffix(dest.suffix + ".staging-" + _uid()[:8])
    staging.write_bytes(data)
    os.replace(staging, dest)
    bid = _uid()
    conn.execute("INSERT INTO blobs(id,sha256,size,mime,storage_kind,relative_path,created_at) "
                 "VALUES(?,?,?,?,?,?,?)",
                 (bid, sha, len(data), mime or mimetypes.guess_type(filename or "")[0] or "",
                  "managed", rel, _now()))
    conn.commit()
    return dict(conn.execute("SELECT * FROM blobs WHERE id=?", (bid,)).fetchone()), False


def link_blob(conn, path, storage_kind="linked"):
    p = Path(path)
    if not p.is_file():
        raise DomainError("file_missing", f"文件不存在：{path}")
    data_hash = hashlib.sha256(p.read_bytes()).hexdigest()
    row = conn.execute("SELECT * FROM blobs WHERE sha256=?", (data_hash,)).fetchone()
    if row:
        return dict(row), True
    bid = _uid()
    conn.execute("INSERT INTO blobs(id,sha256,size,mime,storage_kind,external_path,created_at) "
                 "VALUES(?,?,?,?,?,?,?)",
                 (bid, data_hash, p.stat().st_size,
                  mimetypes.guess_type(str(p))[0] or "", storage_kind, str(p), _now()))
    conn.commit()
    return dict(conn.execute("SELECT * FROM blobs WHERE id=?", (bid,)).fetchone()), False


def blob_abspath(root, blob):
    if blob.get("relative_path"):
        return Path(root) / blob["relative_path"]
    return Path(blob.get("external_path") or "")


# -------------------------------------------------------------------- assets
def create_asset(conn, title, kind="image"):
    aid = _uid()
    conn.execute("INSERT INTO domain_assets(id,title,kind,created_at,updated_at) VALUES(?,?,?,?,?)",
                 (aid, title, kind, _now(), _now()))
    conn.commit()
    return aid


def add_asset_version(conn, asset_id, file_id=None, tool="", source="",
                      status="candidate", job_id=None, prompt_version_id=None,
                      legacy_asset_id=None, note=""):
    row = conn.execute("SELECT COALESCE(MAX(version_no),0)+1 FROM asset_versions WHERE asset_id=?",
                       (asset_id,)).fetchone()
    vid = _uid()
    conn.execute("INSERT INTO asset_versions(id,asset_id,version_no,file_id,prompt_version_id,"
                 "job_id,tool,source,status,legacy_asset_id,note,created_at) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                 (vid, asset_id, row[0], file_id, prompt_version_id, job_id,
                  tool, source, status, legacy_asset_id, note, _now()))
    conn.execute("UPDATE domain_assets SET current_version_id=?,updated_at=? WHERE id=?",
                 (vid, _now(), asset_id))
    conn.commit()
    return dict(conn.execute("SELECT * FROM asset_versions WHERE id=?", (vid,)).fetchone())


def resolve_legacy_asset(conn, legacy_id):
    row = conn.execute("SELECT * FROM asset_versions WHERE legacy_asset_id=?", (legacy_id,)).fetchone()
    return dict(row) if row else None


def add_edge(conn, from_version_id, to_version_id, role="derived_from"):
    if from_version_id == to_version_id:
        raise DomainError("validation", "派生边不能自环")
    # cycle check: walk downstream from to_version_id; reaching from_version_id closes a loop
    seen, stack = set(), [to_version_id]
    while stack:
        cur = stack.pop()
        if cur == from_version_id:
            raise DomainError("validation", "派生边会形成循环")
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(r[0] for r in conn.execute(
            "SELECT to_version_id FROM asset_edges WHERE from_version_id=?", (cur,)))
    eid = _uid()
    try:
        conn.execute("INSERT INTO asset_edges(id,from_version_id,to_version_id,role,created_at) "
                     "VALUES(?,?,?,?,?)", (eid, from_version_id, to_version_id, role, _now()))
        conn.commit()
    except sqlite3.IntegrityError:
        raise DomainError("validation", "该派生边已存在")
    return eid


# ---------------------------------------------------------------- references
def _ref_dict(row):
    d = dict(row)
    d["tags"] = _loads(d.get("tags"), [])
    d["palette"] = _loads(d.get("palette"), [])
    return d


def _create_reference(conn, project_id, asset_id, version_id, meta):
    learn = str(meta.get("learn_what", "")).strip()
    rid = _uid()
    conn.execute(
        "INSERT INTO reference_items(id,asset_id,version_id,source_url,creator,rights_status,"
        "learn_what,annotation_status,category,tags,palette,notes,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, asset_id, version_id, str(meta.get("source_url", "")),
         str(meta.get("creator", "")), str(meta.get("rights_status", "unknown") or "unknown"),
         learn, "annotated" if learn else "pending", str(meta.get("category", "")),
         _dumps(meta.get("tags", [])), _dumps(meta.get("palette", [])),
         str(meta.get("notes", "")), _now(), _now()))
    if project_id:
        proj = get_project(conn, project_id)
        conn.execute("INSERT OR IGNORE INTO project_assets(project_id,asset_id,role,created_at) "
                     "VALUES(?,?,?,?)", (proj["id"], asset_id, "reference", _now()))
    conn.commit()
    return _ref_dict(conn.execute("SELECT * FROM reference_items WHERE id=?", (rid,)).fetchone())


def import_reference_bytes(conn, root, project_id, filename, data, meta=None):
    """Upload slice: bytes -> content-addressed blob (deduped) -> asset/version
    -> reference row -> project link. Same bytes never stored twice."""
    meta = meta or {}
    ext = Path(filename or "").suffix.lower()
    if ext not in IMAGE_EXTS:
        raise DomainError("validation", f"不支持的参考图格式：{ext or '(无扩展名)'}")
    blob, deduplicated = store_blob(conn, root, data, filename)
    title = str(meta.get("title", "")).strip() or Path(filename).stem or "未命名参考"
    asset_id = create_asset(conn, title, "image")
    version = add_asset_version(conn, asset_id, file_id=blob["id"], source="upload",
                                status="candidate")
    ref = _create_reference(conn, project_id, asset_id, version["id"], meta)
    return {"blob": blob, "deduplicated": deduplicated, "asset_id": asset_id,
            "version": version, "reference": ref}


def create_url_reference(conn, project_id, meta):
    """URL-only reference: no file is fabricated; asset has no file version."""
    url = str((meta or {}).get("source_url", "")).strip()
    if not url:
        raise DomainError("validation", "URL 参考必须提供 source_url")
    asset_id = create_asset(conn, str(meta.get("title", "")).strip() or url, "image")
    ref = _create_reference(conn, project_id, asset_id, None, meta)
    return {"asset_id": asset_id, "version": None, "reference": ref}


def update_reference(conn, ref_id, fields, revision):
    row = conn.execute("SELECT * FROM reference_items WHERE id=?", (ref_id,)).fetchone()
    if not row:
        raise DomainError("file_missing", "参考不存在")
    if int(revision) != int(row["revision"]):
        raise DomainError("revision_conflict",
                          f"版本冲突：当前 revision={row['revision']}，提交={revision}")
    allowed = {"source_url", "creator", "rights_status", "learn_what",
               "category", "tags", "palette", "notes", "title"}
    updates = {k: v for k, v in (fields or {}).items() if k in allowed}
    if "title" in updates:
        conn.execute("UPDATE domain_assets SET title=?,updated_at=? WHERE id=?",
                     (updates.pop("title"), _now(), row["asset_id"]))
    sets, vals = [], []
    for k, v in updates.items():
        sets.append(f"{k}=?")
        vals.append(_dumps(v) if k in ("tags", "palette") else v)
    if "learn_what" in updates:
        sets.append("annotation_status=?")
        vals.append("annotated" if str(updates["learn_what"]).strip() else "pending")
    sets.append("revision=revision+1")
    sets.append("updated_at=?")
    vals.append(_now())
    conn.execute(f"UPDATE reference_items SET {','.join(sets)} WHERE id=? AND revision=?",
                 (*vals, ref_id, revision))
    conn.commit()
    return _ref_dict(conn.execute("SELECT * FROM reference_items WHERE id=?", (ref_id,)).fetchone())


def list_references(conn, project_id=None, q=None, tag=None):
    sql = ("SELECT r.*, a.title AS asset_title, a.kind AS asset_kind, "
           "v.file_id AS file_id FROM reference_items r "
           "JOIN domain_assets a ON a.id=r.asset_id "
           "LEFT JOIN asset_versions v ON v.id=r.version_id")
    args, where = [], []
    if project_id:
        proj = get_project(conn, project_id)
        sql += " JOIN project_assets pa ON pa.asset_id=r.asset_id AND pa.project_id=?"
        args.append(proj["id"])
    if q:
        where.append("(a.title LIKE ? OR r.learn_what LIKE ? OR r.category LIKE ?)")
        args += [f"%{q}%"] * 3
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY r.created_at, r.id"
    out = []
    for row in conn.execute(sql, args):
        d = _ref_dict(row)
        if tag and tag not in d["tags"]:
            continue
        out.append(d)
    return out


def delete_reference(conn, ref_id):
    row = conn.execute("SELECT * FROM reference_items WHERE id=?", (ref_id,)).fetchone()
    if not row:
        raise DomainError("file_missing", "参考不存在")
    used = conn.execute("SELECT COUNT(*) FROM component_versions").fetchone()[0]
    if used:
        for (payload,) in conn.execute("SELECT source_reference_ids FROM component_versions"):
            if ref_id in _loads(payload, []):
                raise DomainError("dependency_exists", "该参考已被审美组件引用，不能删除；可先归档")
    conn.execute("DELETE FROM reference_items WHERE id=?", (ref_id,))
    conn.execute("DELETE FROM project_assets WHERE asset_id=? AND role='reference'",
                 (row["asset_id"],))
    conn.commit()
    return True


# ---------------------------------------------------------------- components
def _component_dict(conn, row):
    d = dict(row)
    cur = conn.execute("SELECT * FROM component_versions WHERE id=?",
                       (d.get("current_version_id") or "",)).fetchone()
    d["current_version"] = dict(cur) if cur else None
    if d["current_version"]:
        d["current_version"]["source_reference_ids"] = _loads(
            d["current_version"].get("source_reference_ids"), [])
    return d


def create_component(conn, kind, name, content, source_reference_ids=None, scope="shared"):
    kind = FIELD_ALIASES.get(kind, kind)
    if kind not in STYLE_FIELDS:
        raise DomainError("validation", f"组件类型必须是九字段之一：{kind}")
    cid = _uid()
    conn.execute("INSERT INTO style_components(id,kind,name,scope,created_at,updated_at) "
                 "VALUES(?,?,?,?,?,?)", (cid, kind, str(name).strip(), scope, _now(), _now()))
    conn.commit()
    add_component_version(conn, cid, content, source_reference_ids or [])
    return get_component(conn, cid)


def add_component_version(conn, component_id, content, source_reference_ids=None, note=""):
    row = conn.execute("SELECT COALESCE(MAX(version_no),0)+1 FROM component_versions "
                       "WHERE component_id=?", (component_id,)).fetchone()
    vid = _uid()
    conn.execute("INSERT INTO component_versions(id,component_id,version_no,content,"
                 "source_reference_ids,note,created_at) VALUES(?,?,?,?,?,?,?)",
                 (vid, component_id, row[0], str(content or ""),
                  _dumps(source_reference_ids or []), note, _now()))
    conn.execute("UPDATE style_components SET current_version_id=?,revision=revision+1,"
                 "updated_at=? WHERE id=?", (vid, _now(), component_id))
    conn.commit()
    return dict(conn.execute("SELECT * FROM component_versions WHERE id=?", (vid,)).fetchone())


def get_component(conn, cid):
    row = conn.execute("SELECT * FROM style_components WHERE id=?", (cid,)).fetchone()
    if not row:
        raise DomainError("file_missing", "组件不存在")
    return _component_dict(conn, row)


def list_components(conn, kind=None):
    sql, args = "SELECT * FROM style_components", []
    if kind:
        sql += " WHERE kind=?"
        args.append(FIELD_ALIASES.get(kind, kind))
    sql += " ORDER BY kind, created_at"
    return [_component_dict(conn, r) for r in conn.execute(sql, args)]


def component_version(conn, vid):
    row = conn.execute("SELECT * FROM component_versions WHERE id=?", (vid,)).fetchone()
    if not row:
        raise DomainError("file_missing", "组件版本不存在")
    d = dict(row)
    d["source_reference_ids"] = _loads(d.get("source_reference_ids"), [])
    return d


# --------------------------------------------------------------------- style
def normalize_fields(raw):
    out = {}
    for k, v in (raw or {}).items():
        out[FIELD_ALIASES.get(k, k)] = v
    return out


def resolve_style(fields):
    """Resolution order (stable): explicit override value > selected component
    version content > explicit clear ('') > inherit/empty. Returns
    (resolved, field_sources) so the UI can show where each field came from."""
    fields = normalize_fields(fields)
    resolved, sources = {}, {}
    for f in STYLE_FIELDS:
        spec = fields.get(f) or {}
        if isinstance(spec, str):
            spec = {"value": spec}
        if spec.get("cleared"):
            resolved[f], sources[f] = "", "cleared"
        elif spec.get("value") not in (None, ""):
            resolved[f], sources[f] = str(spec["value"]), "override"
        elif spec.get("component_content") not in (None, ""):
            resolved[f] = str(spec["component_content"])
            sources[f] = "component:" + str(spec.get("component_version_id", ""))
        else:
            resolved[f], sources[f] = "", "empty"
    return resolved, sources


def create_style_version(conn, project_id, fields, note=""):
    proj = get_project(conn, project_id)
    fields = normalize_fields(fields)
    # hydrate component content server-side so snapshots are self-contained
    hydrated = {}
    for f, spec in fields.items():
        spec = dict(spec) if isinstance(spec, dict) else {"value": spec}
        vid = spec.get("component_version_id")
        if vid:
            cv = component_version(conn, vid)
            spec["component_content"] = cv["content"]
        hydrated[f] = spec
    resolved, sources = resolve_style(hydrated)
    row = conn.execute("SELECT COALESCE(MAX(version_no),0)+1 FROM style_versions "
                       "WHERE project_id=?", (proj["id"],)).fetchone()
    sid = _uid()
    conn.execute("INSERT INTO style_versions(id,project_id,version_no,fields,field_sources,"
                 "resolved,note,created_at) VALUES(?,?,?,?,?,?,?,?)",
                 (sid, proj["id"], row[0], _dumps(hydrated), _dumps(sources),
                  _dumps(resolved), note, _now()))
    conn.execute("UPDATE projects SET revision=revision+1,updated_at=? WHERE id=?",
                 (_now(), proj["id"]))
    conn.commit()
    return get_style_version(conn, sid)


def get_style_version(conn, sid):
    row = conn.execute("SELECT * FROM style_versions WHERE id=?", (sid,)).fetchone()
    if not row:
        raise DomainError("file_missing", "风格版本不存在")
    d = dict(row)
    for k in ("fields", "field_sources", "resolved"):
        d[k] = _loads(d[k], {})
    return d


def list_style_versions(conn, project_id):
    proj = get_project(conn, project_id)
    return [get_style_version(conn, r[0]) for r in conn.execute(
        "SELECT id FROM style_versions WHERE project_id=? ORDER BY version_no", (proj["id"],))]


def current_style_version(conn, project_id):
    versions = list_style_versions(conn, project_id)
    return versions[-1] if versions else None


def diff_style_versions(conn, from_id, to_id):
    a, b = get_style_version(conn, from_id), get_style_version(conn, to_id)
    diff = {}
    for f in STYLE_FIELDS:
        if a["resolved"].get(f, "") != b["resolved"].get(f, "") or \
           a["field_sources"].get(f) != b["field_sources"].get(f):
            diff[f] = {"from": a["resolved"].get(f, ""), "to": b["resolved"].get(f, ""),
                       "source_from": a["field_sources"].get(f),
                       "source_to": b["field_sources"].get(f)}
    return {"from_version": a["version_no"], "to_version": b["version_no"], "fields": diff}


# ------------------------------------------------------------- prompt compile
TEMPLATES = {
    "kv": {"version": "kv/1", "label": "KV 主视觉"},
    "h3": {"version": "h3/1", "label": "H3 视频"},
    "wan": {"version": "wan/1", "label": "Wan 视频"},
    "3d": {"version": "3d/1", "label": "3D 多视图"},
    "flat": {"version": "flat/1", "label": "平面延展"},
}
# fields a template drops with an explicit warning instead of silently
# pretending they took effect (work order M04/M06 honesty rule)
TEMPLATE_DROPS = {"3d": ["lens"]}


def compile_prompt(conn, project_id, purpose="kv", subject="", selected_fields=None,
                   overrides=None, style_version_id=None, source="compiled"):
    """The single server-side prompt compiler. Preview/save/send all consume
    this exact result; history rows are immutable."""
    if purpose not in TEMPLATES:
        raise DomainError("validation", f"未知用途模板：{purpose}")
    proj = get_project(conn, project_id) if project_id else None
    style = None
    if style_version_id:
        style = get_style_version(conn, style_version_id)
    elif proj:
        style = current_style_version(conn, proj["id"])
    resolved = dict(style["resolved"]) if style else {f: "" for f in STYLE_FIELDS}
    for k, v in normalize_fields(overrides or {}).items():
        if k in STYLE_FIELDS:
            resolved[k] = str(v)
    selected = [FIELD_ALIASES.get(f, f) for f in
                (selected_fields if selected_fields is not None else STYLE_FIELDS)]
    warnings = []
    dropped = TEMPLATE_DROPS.get(purpose, [])
    parts, used = [], []
    if str(subject or "").strip():
        parts.append(str(subject).strip())
        used.append("subject")
    for f in STYLE_FIELDS:
        if f == "negative" or f not in selected:
            continue
        if f in dropped and resolved.get(f):
            warnings.append(f"{purpose} 模板不使用 {f} 字段（避免强景深/电影光误导 3D），已显式忽略")
            continue
        val = resolved.get(f, "")
        if val:
            parts.append(("Color palette: " + val) if f == "palette" else val)
            used.append(f)
    positive = ", ".join(parts)
    negative = resolved.get("negative", "") if "negative" in selected else ""
    if purpose in ("h3", "wan") and resolved.get("lens"):
        pass  # lens text is part of the prompt for video templates
    payload = {"positive": positive, "negative": negative, "purpose": purpose,
               "template_version": TEMPLATES[purpose]["version"]}
    pid = _uid()
    snapshot = {"style_version_id": style["id"] if style else None,
                "style_version_no": style["version_no"] if style else None,
                "resolved": resolved, "used_fields": used, "warnings": warnings}
    conn.execute("INSERT INTO prompt_versions(id,project_id,purpose,subject,selected_fields,"
                 "style_version_id,template_version,compiler_version,positive,negative,"
                 "final_payload,source,source_snapshot,created_at) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (pid, proj["id"] if proj else None, purpose, str(subject or ""),
                  _dumps(selected), style["id"] if style else None,
                  TEMPLATES[purpose]["version"], COMPILER_VERSION, positive, negative,
                  _dumps(payload), source, _dumps(snapshot), _now()))
    conn.commit()
    return get_prompt_version(conn, pid)


def get_prompt_version(conn, pid):
    row = conn.execute("SELECT * FROM prompt_versions WHERE id=?", (pid,)).fetchone()
    if not row:
        raise DomainError("file_missing", "提示词版本不存在")
    d = dict(row)
    d["selected_fields"] = _loads(d["selected_fields"], [])
    d["final_payload"] = _loads(d["final_payload"], {})
    d["source_snapshot"] = _loads(d["source_snapshot"], {})
    return d


def list_prompt_versions(conn, project_id=None):
    sql, args = "SELECT id FROM prompt_versions", []
    if project_id:
        proj = get_project(conn, project_id)
        sql += " WHERE project_id=?"
        args.append(proj["id"])
    sql += " ORDER BY created_at"
    return [get_prompt_version(conn, r[0]) for r in conn.execute(sql, args)]


# ------------------------------------------------------------ job integration
def register_job_output(conn, root, job_id, output_path, project_id=None,
                        prompt_version_id=None, tool=""):
    """Idempotent: one asset version per completed job (unique index on
    asset_versions.job_id). The output file is linked, never copied."""
    existing = conn.execute("SELECT * FROM asset_versions WHERE job_id=?", (job_id,)).fetchone()
    if existing:
        return dict(existing), False
    blob, _ = link_blob(conn, output_path, storage_kind="job_output")
    proj = get_project(conn, project_id) if project_id else None
    job_row = conn.execute("SELECT title FROM jobs WHERE id=?", (job_id,)).fetchone()
    title = (job_row["title"] if job_row else job_id) or job_id
    asset_id = create_asset(conn, title, "video")
    version = add_asset_version(conn, asset_id, file_id=blob["id"], tool=tool,
                                source="job", status="candidate", job_id=job_id,
                                prompt_version_id=prompt_version_id)
    if proj:
        conn.execute("INSERT OR IGNORE INTO project_assets(project_id,asset_id,role,created_at) "
                     "VALUES(?,?,?,?)", (proj["id"], asset_id, "output", _now()))
        conn.commit()
    return version, True


def link_job_context(conn, job_id, project_id=None, prompt_version_id=None,
                     shot_id=None, experiment_case_id=None):
    proj = get_project(conn, project_id) if project_id else None
    conn.execute("UPDATE jobs SET project_id=?,prompt_version_id=?,shot_id=?,"
                 "experiment_case_id=? WHERE id=?",
                 (proj["id"] if proj else project_id, prompt_version_id, shot_id,
                  experiment_case_id, job_id))
    conn.commit()


# ------------------------------------------------------- shots/deliveries/lab
def create_shot(conn, project_id, shot_no="", seq=0, target_seconds=None):
    proj = get_project(conn, project_id)
    sid = _uid()
    conn.execute("INSERT INTO shots(id,project_id,shot_no,seq,target_seconds,created_at) "
                 "VALUES(?,?,?,?,?,?)", (sid, proj["id"], shot_no, seq, target_seconds, _now()))
    conn.commit()
    return dict(conn.execute("SELECT * FROM shots WHERE id=?", (sid,)).fetchone())


def create_delivery(conn, project_id, name, kind="", spec="", version_id=None,
                    external_url="", status="planned"):
    proj = get_project(conn, project_id)
    did = _uid()
    conn.execute("INSERT INTO deliveries(id,project_id,name,kind,spec,version_id,"
                 "external_url,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (did, proj["id"], name, kind, spec, version_id, external_url, status, _now()))
    conn.commit()
    return dict(conn.execute("SELECT * FROM deliveries WHERE id=?", (did,)).fetchone())


def create_experiment(conn, project_id, scene, fixed_inputs=None, criteria=""):
    proj = get_project(conn, project_id) if project_id else None
    eid = _uid()
    conn.execute("INSERT INTO experiments(id,project_id,scene,fixed_inputs,criteria,created_at) "
                 "VALUES(?,?,?,?,?,?)", (eid, proj["id"] if proj else None, scene,
                                         _dumps(fixed_inputs or {}), criteria, _now()))
    conn.commit()
    return dict(conn.execute("SELECT * FROM experiments WHERE id=?", (eid,)).fetchone())


def create_preset(conn, name, scene, params, engine="", source_case_id=None,
                  approval_status="unverified", limits=""):
    pid = _uid()
    conn.execute("INSERT INTO presets(id,name,scene,created_at) VALUES(?,?,?,?)",
                 (pid, name, scene, _now()))
    vid = _uid()
    conn.execute("INSERT INTO preset_versions(id,preset_id,version_no,engine,params,"
                 "source_case_id,approval_status,limits,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (vid, pid, 1, engine, _dumps(params), source_case_id,
                  approval_status, limits, _now()))
    conn.execute("UPDATE presets SET current_version_id=? WHERE id=?", (vid, pid))
    conn.commit()
    return {"preset_id": pid, "version_id": vid}
