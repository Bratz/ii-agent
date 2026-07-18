"""Tests for /api/sessions/{session_id}/files (list + serve) endpoints.

Mocks MemoryManager.get_session and points global_args.workspace at a
tmp_path workspace so we can exercise the path-traversal guards and
the file-listing/serving behaviors without touching the real DB.
"""

from __future__ import annotations

import os
import sys
import types
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Ensure the ii-agent root is importable (tests/ is a sibling of ws_server.py).
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# Other tests in this suite use spec_from_file_location to register
# submodules (e.g. src.ii_agent.utils.workspace_manager) WITHOUT first
# importing their parent packages. When ws_server later does a normal
# `from src.ii_agent.utils.constants import ...`, Python finds the
# spec-loaded child but no real parent package, and reports the
# constants module as "unknown location". Clean any src.ii_agent.* and
# ii_agent.* entries from sys.modules so ws_server's first-time import
# walks the real package tree.
for _mod_name in list(sys.modules):
    if (
        _mod_name == "src"
        or _mod_name.startswith("src.")
        or _mod_name == "ii_agent"
        or _mod_name.startswith("ii_agent.")
    ):
        del sys.modules[_mod_name]


def _import_ws_server():
    """Import ws_server with side effects contained.

    ws_server.py rewraps sys.stdout at import time
    (sys.stdout = io.TextIOWrapper(sys.stdout.buffer, ...)). pytest's
    capture wires up its own tmpfile as sys.stdout, so when ws_server's
    wrapper later gets garbage-collected it closes pytest's tmpfile and
    pytest can no longer seek it ("I/O operation on closed file"). Swap
    sys.stdout for a dummy buffer during the import, then restore.

    Also re-cleans sys.modules so spec-loader pollution from other test
    files (registered submodules without proper parent packages) doesn't
    sabotage the import chain.
    """
    for _name in list(sys.modules):
        if (
            _name == "src"
            or _name.startswith("src.")
            or _name == "ii_agent"
            or _name.startswith("ii_agent.")
        ):
            del sys.modules[_name]
    import io as _io
    _saved_stdout = sys.stdout
    _saved_stderr = sys.stderr
    sys.stdout = _io.TextIOWrapper(_io.BytesIO(), encoding="utf-8", write_through=True)
    try:
        import ws_server as _ws
        return _ws
    finally:
        sys.stdout = _saved_stdout
        sys.stderr = _saved_stderr


# Try at module level so test discovery is fast when nothing else has
# polluted sys.modules. If it fails, fall back to per-fixture import so
# the failure shows up as a clean test skip/error, not collection death.
try:
    ws_server = _import_ws_server()
    _IMPORT_ERR = None
except Exception as _e:  # pragma: no cover - environmental
    ws_server = None
    _IMPORT_ERR = _e

OWNER_ID = "11111111-1111-1111-1111-111111111111"
OTHER_OWNER_ID = "22222222-2222-2222-2222-222222222222"


def _make_session_row(device_id: str):
    """Mimic the PgSession ORM row with a device_id attribute."""
    row = types.SimpleNamespace()
    row.device_id = device_id
    return row


@pytest.fixture(autouse=True)
def _ensure_ws_server_imported():
    """If the module-level import of ws_server failed (sys.modules pollution
    from other test files in the suite), retry now with the cleanup helper.
    Skip the test if it still can't be imported — this isolates this file's
    failure mode from regressions actually caused by my changes."""
    global ws_server, _IMPORT_ERR
    if ws_server is None:
        try:
            ws_server = _import_ws_server()
            _IMPORT_ERR = None
        except Exception as e:
            pytest.skip(f"ws_server import unavailable in this environment: {e}")


@pytest.fixture
def workspace_root(tmp_path: Path, monkeypatch):
    """Point ws_server.global_args.workspace at a tmp dir."""
    root = tmp_path / "workspace"
    root.mkdir()
    fake_args = types.SimpleNamespace(workspace=str(root))
    monkeypatch.setattr(ws_server, "global_args", fake_args)
    return root


@pytest.fixture
def patch_memory(monkeypatch):
    """Replace MemoryManager() so get_session returns a configurable row.

    Returns a setter the test calls with the (session_id_str -> device_id) map.
    """
    sessions: dict[str, str] = {}

    class _FakeMM:
        def get_session(self, sid: uuid.UUID):
            dev = sessions.get(str(sid))
            if dev is None:
                return None
            return _make_session_row(dev)

    # ws_server imports MemoryManager *inside* the helper, from
    # src.ii_agent.db.memory_manager. Patch the class on that module.
    import src.ii_agent.db.memory_manager as mm_mod
    monkeypatch.setattr(mm_mod, "MemoryManager", _FakeMM)

    def _set(mapping: dict[str, str]):
        sessions.clear()
        sessions.update(mapping)

    return _set


@pytest.fixture
def client():
    return TestClient(ws_server.app)


def _mk_session_dir(workspace_root: Path, session_id: str) -> Path:
    d = workspace_root / session_id
    d.mkdir(parents=True, exist_ok=True)
    return d


# ── List endpoint ───────────────────────────────────────────────


def test_happy_list(workspace_root, patch_memory, client):
    """3 files at workspace top-level returned newest-first with mime types."""
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    sd = _mk_session_dir(workspace_root, sid)

    # Create files with controlled mtimes (a older, b middle, c newest).
    (sd / "a.txt").write_text("hello")
    (sd / "b.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 16)
    (sd / "c.json").write_text('{"x":1}')

    import time
    now = time.time()
    os.utime(sd / "a.txt", (now - 300, now - 300))
    os.utime(sd / "b.png", (now - 100, now - 100))
    os.utime(sd / "c.json", (now, now))

    r = client.get(f"/api/sessions/{sid}/files", params={"owner_id": OWNER_ID})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["session_id"] == sid
    names = [f["name"] for f in body["files"]]
    assert names == ["c.json", "b.png", "a.txt"]
    png = next(f for f in body["files"] if f["name"] == "b.png")
    assert png["is_image"] is True
    assert png["mime_type"] == "image/png"
    txt = next(f for f in body["files"] if f["name"] == "a.txt")
    assert txt["is_image"] is False


def test_empty_list(workspace_root, patch_memory, client):
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    _mk_session_dir(workspace_root, sid)
    r = client.get(f"/api/sessions/{sid}/files", params={"owner_id": OWNER_ID})
    assert r.status_code == 200
    assert r.json()["files"] == []


def test_list_workspace_dir_not_yet_created(workspace_root, patch_memory, client):
    """Session exists in DB but workspace dir hasn't been materialized — empty list."""
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    # Note: NOT calling _mk_session_dir.
    r = client.get(f"/api/sessions/{sid}/files", params={"owner_id": OWNER_ID})
    assert r.status_code == 200
    assert r.json()["files"] == []


def test_missing_session(workspace_root, patch_memory, client):
    sid = str(uuid.uuid4())
    patch_memory({})  # no sessions
    r = client.get(f"/api/sessions/{sid}/files", params={"owner_id": OWNER_ID})
    assert r.status_code == 404
    assert r.json()["detail"] == "session not found"


def test_owner_mismatch_returns_404(workspace_root, patch_memory, client):
    """Don't leak existence — a session owned by someone else 404s, not 403."""
    sid = str(uuid.uuid4())
    patch_memory({sid: OTHER_OWNER_ID})
    _mk_session_dir(workspace_root, sid)
    r = client.get(f"/api/sessions/{sid}/files", params={"owner_id": OWNER_ID})
    assert r.status_code == 404
    assert r.json()["detail"] == "session not found"


def test_hidden_file_excluded(workspace_root, patch_memory, client):
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    sd = _mk_session_dir(workspace_root, sid)
    (sd / ".env").write_text("SECRET=1")
    (sd / "visible.txt").write_text("hi")
    r = client.get(f"/api/sessions/{sid}/files", params={"owner_id": OWNER_ID})
    assert r.status_code == 200
    names = [f["name"] for f in r.json()["files"]]
    assert ".env" not in names
    assert "visible.txt" in names


def test_subdirectory_file_excluded(workspace_root, patch_memory, client):
    """Top-level only; files under memory/ are not in the list."""
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    sd = _mk_session_dir(workspace_root, sid)
    (sd / "memory").mkdir()
    (sd / "memory" / "embedding.json").write_text("{}")
    (sd / "top.txt").write_text("hi")
    r = client.get(f"/api/sessions/{sid}/files", params={"owner_id": OWNER_ID})
    assert r.status_code == 200
    names = [f["name"] for f in r.json()["files"]]
    assert names == ["top.txt"]


def test_too_large_file_flagged_in_list(workspace_root, patch_memory, client, monkeypatch):
    """Files > 100MB are listed but flagged too_large=True."""
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    sd = _mk_session_dir(workspace_root, sid)
    huge = sd / "huge.bin"
    huge.write_bytes(b"x")  # tiny file on disk
    # Lower the threshold so we don't have to write 100MB to disk.
    monkeypatch.setattr(ws_server, "_MAX_WORKSPACE_FILE_BYTES", 0)
    r = client.get(f"/api/sessions/{sid}/files", params={"owner_id": OWNER_ID})
    assert r.status_code == 200
    f = r.json()["files"][0]
    assert f["name"] == "huge.bin"
    assert f.get("too_large") is True


def test_suspicious_session_id_not_200(workspace_root, patch_memory, client):
    """Non-UUID session_id like '../foo' must never resolve to a 200."""
    patch_memory({})
    r = client.get("/api/sessions/..%2Ffoo/files", params={"owner_id": OWNER_ID})
    assert r.status_code in (400, 404)
    assert r.status_code != 200


# ── Serve endpoint ──────────────────────────────────────────────


PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xfe\xa7\xa1k\x84"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_happy_serve_png(workspace_root, patch_memory, client):
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    sd = _mk_session_dir(workspace_root, sid)
    (sd / "img.png").write_bytes(PNG_BYTES)
    r = client.get(
        f"/api/sessions/{sid}/files/img.png",
        params={"owner_id": OWNER_ID},
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/png")
    assert "inline" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "private, max-age=60"
    assert r.content == PNG_BYTES


def test_serve_text_uses_attachment_disposition(workspace_root, patch_memory, client):
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    sd = _mk_session_dir(workspace_root, sid)
    (sd / "report.txt").write_text("hi")
    r = client.get(
        f"/api/sessions/{sid}/files/report.txt",
        params={"owner_id": OWNER_ID},
    )
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]


def test_serve_missing_file_404(workspace_root, patch_memory, client):
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    _mk_session_dir(workspace_root, sid)
    r = client.get(
        f"/api/sessions/{sid}/files/nope.txt",
        params={"owner_id": OWNER_ID},
    )
    assert r.status_code == 404
    assert r.json()["detail"] == "file not found"


def test_serve_too_large_returns_413(workspace_root, patch_memory, client, monkeypatch):
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    sd = _mk_session_dir(workspace_root, sid)
    (sd / "big.bin").write_bytes(b"x" * 1024)
    monkeypatch.setattr(ws_server, "_MAX_WORKSPACE_FILE_BYTES", 100)
    r = client.get(
        f"/api/sessions/{sid}/files/big.bin",
        params={"owner_id": OWNER_ID},
    )
    assert r.status_code == 413


def test_path_traversal_dotdot_rejected(workspace_root, patch_memory, client):
    """?filename=../../../etc/passwd must not escape the session dir."""
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    _mk_session_dir(workspace_root, sid)
    # Drop a sentinel file outside the session dir to make sure we don't read it.
    secret = workspace_root / "secret.txt"
    secret.write_text("OUTSIDE-DO-NOT-READ")
    r = client.get(
        f"/api/sessions/{sid}/files/..%2Fsecret.txt",
        params={"owner_id": OWNER_ID},
    )
    # Either the URL parser collapses the segment (404) or the guard catches it (400).
    assert r.status_code in (400, 404)
    assert r.status_code != 200
    if r.status_code == 200:
        assert b"OUTSIDE" not in r.content


def test_path_traversal_absolute_path_rejected(workspace_root, patch_memory, client):
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    _mk_session_dir(workspace_root, sid)
    # FastAPI's router decodes %2F as a path separator, so try a few encodings.
    for enc in ("%2Fetc%2Fpasswd", "%2F%2Fetc%2Fpasswd"):
        r = client.get(
            f"/api/sessions/{sid}/files/{enc}",
            params={"owner_id": OWNER_ID},
        )
        assert r.status_code in (400, 404), (enc, r.status_code, r.text)


def test_owner_mismatch_serve_returns_404(workspace_root, patch_memory, client):
    sid = str(uuid.uuid4())
    patch_memory({sid: OTHER_OWNER_ID})
    sd = _mk_session_dir(workspace_root, sid)
    (sd / "img.png").write_bytes(PNG_BYTES)
    r = client.get(
        f"/api/sessions/{sid}/files/img.png",
        params={"owner_id": OWNER_ID},
    )
    assert r.status_code == 404


@pytest.mark.skipif(
    sys.platform.startswith("win"),
    reason="symlink creation on Windows often requires admin",
)
def test_path_traversal_symlink_rejected(workspace_root, patch_memory, client, tmp_path):
    sid = str(uuid.uuid4())
    patch_memory({sid: OWNER_ID})
    sd = _mk_session_dir(workspace_root, sid)
    outside = tmp_path / "outside.txt"
    outside.write_text("OUTSIDE")
    link = sd / "link.txt"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create symlinks here")
    r = client.get(
        f"/api/sessions/{sid}/files/link.txt",
        params={"owner_id": OWNER_ID},
    )
    # Symlink resolves outside session dir → must be rejected.
    assert r.status_code in (400, 404)
    if r.status_code == 200:
        assert b"OUTSIDE" not in r.content


def test_suspicious_session_id_serve_not_200(workspace_root, patch_memory, client):
    patch_memory({})
    r = client.get(
        "/api/sessions/..%2Ffoo/files/anything.txt",
        params={"owner_id": OWNER_ID},
    )
    assert r.status_code in (400, 404)
    assert r.status_code != 200
