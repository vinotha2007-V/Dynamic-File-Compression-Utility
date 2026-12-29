"""Dashboard tests: upload, compress, download, decompress, verify, security."""
import io
import json
import time
from pathlib import Path

import pytest

flask = pytest.importorskip("flask")

from dfc.web.app import create_app  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DFC_WEB_DIR", str(tmp_path / "webroot"))
    monkeypatch.setenv("DFC_DATA_DIR", str(tmp_path / "data"))
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def _wait_job(client, job_id, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/jobs/{job_id}")
        j = r.get_json()["job"]
        if j["status"] in ("done", "error"):
            return j
        time.sleep(0.05)
    raise TimeoutError(f"job {job_id} did not finish")


def _upload(client, data: bytes, name="sample.txt", **extra):
    return {"file": (io.BytesIO(data), name)}


TEXT = ("the quick brown fox jumps over the lazy dog " * 20000).encode()


def test_index_loads(client):
    r = client.get("/")
    assert r.status_code == 200
    assert b"dfc" in r.data


def test_compress_download_roundtrip(client):
    r = client.post("/api/compress", data={
        **_upload(client, TEXT, "data.log"),
        "mode": "auto", "codec": "auto"},
        content_type="multipart/form-data")
    assert r.status_code == 202
    job_id = r.get_json()["job_id"]
    job = _wait_job(client, job_id)
    assert job["status"] == "done", job.get("error")
    res = job["result"]
    assert res["codec"] in ("gzip", "bz2", "lzma", "zstd", "brotli")
    assert res["compressed_size"] < res["original_size"]
    assert res["ratio"] < 1.0
    assert res["elapsed"] > 0

    # download compressed file
    dl = client.get(f"/api/files/{res['output_token']}/download")
    assert dl.status_code == 200
    assert len(dl.data) == res["compressed_size"]


def test_compress_forced_codec(client):
    r = client.post("/api/compress", data={
        **_upload(client, TEXT, "f.txt"), "mode": "auto", "codec": "gzip"},
        content_type="multipart/form-data")
    job = _wait_job(client, r.get_json()["job_id"])
    assert job["result"]["codec"] == "gzip"


def test_compress_invalid_codec_errors(client):
    r = client.post("/api/compress", data={
        **_upload(client, TEXT, "f.txt"), "mode": "auto", "codec": "rar"},
        content_type="multipart/form-data")
    job = _wait_job(client, r.get_json()["job_id"])
    assert job["status"] == "error"


def test_compress_missing_file(client):
    r = client.post("/api/compress", data={"mode": "auto"},
                    content_type="multipart/form-data")
    job = _wait_job(client, r.get_json()["job_id"])
    assert job["status"] == "error"


def test_compress_oversize_rejected(client, monkeypatch):
    monkeypatch.setenv("DFC_MAX_UPLOAD_MB", "1")
    big = b"x" * (2 * 1024 * 1024)  # 2 MiB > 1 MiB limit
    r = client.post("/api/compress", data={
        **_upload(client, big, "big.bin"), "mode": "auto"},
        content_type="multipart/form-data")
    job = _wait_job(client, r.get_json()["job_id"])
    assert job["status"] == "error"
    assert "too large" in job["error"]


def test_download_unknown_token_404(client):
    r = client.get("/api/files/../../etc/passwd/download")
    assert r.status_code == 404
    r = client.get("/api/files/nonexistent-token/download")
    assert r.status_code == 404


def test_decompress_roundtrip(client):
    # first compress via API
    r = client.post("/api/compress", data={
        **_upload(client, TEXT, "orig.txt"), "codec": "zstd"},
        content_type="multipart/form-data")
    comp_job = _wait_job(client, r.get_json()["job_id"])
    comp_bytes = client.get(
        f"/api/files/{comp_job['result']['output_token']}/download").data

    # now decompress those bytes
    r = client.post("/api/decompress", data={
        "file": (io.BytesIO(comp_bytes), "orig.txt.zst")},
        content_type="multipart/form-data")
    job = _wait_job(client, r.get_json()["job_id"])
    assert job["status"] == "done", job.get("error")
    res = job["result"]
    assert res["codec"] == "zstd"
    out = client.get(f"/api/files/{res['output_token']}/download")
    assert out.data == TEXT


def test_verify_endpoint(client):
    r = client.post("/api/compress", data={
        **_upload(client, TEXT, "v.txt"), "codec": "gzip"},
        content_type="multipart/form-data")
    comp_job = _wait_job(client, r.get_json()["job_id"])
    comp_bytes = client.get(
        f"/api/files/{comp_job['result']['output_token']}/download").data
    man_bytes = client.get(
        f"/api/files/{comp_job['result']['manifest_token']}/download").data

    r = client.post("/api/verify", data={
        "file": (io.BytesIO(comp_bytes), "v.txt.gz"),
        "manifest": (io.BytesIO(man_bytes), "v.txt.gz.dfc.json")},
        content_type="multipart/form-data")
    job = _wait_job(client, r.get_json()["job_id"])
    assert job["status"] == "done", job.get("error")
    assert job["result"]["ok"] is True


def test_verify_corrupted_file_fails(client):
    r = client.post("/api/compress", data={
        **_upload(client, TEXT, "c.txt"), "codec": "gzip"},
        content_type="multipart/form-data")
    comp_job = _wait_job(client, r.get_json()["job_id"])
    comp_bytes = bytearray(client.get(
        f"/api/files/{comp_job['result']['output_token']}/download").data)
    comp_bytes[len(comp_bytes) // 2] ^= 0xFF
    man_bytes = client.get(
        f"/api/files/{comp_job['result']['manifest_token']}/download").data

    r = client.post("/api/verify", data={
        "file": (io.BytesIO(bytes(comp_bytes)), "c.txt.gz"),
        "manifest": (io.BytesIO(man_bytes), "c.txt.gz.dfc.json")},
        content_type="multipart/form-data")
    job = _wait_job(client, r.get_json()["job_id"])
    assert job["status"] == "error"  # VerificationError surfaced
    assert "failed" in job["error"].lower() or "mismatch" in job["error"].lower() \
        or "error" in job["error"].lower()


def test_history_and_stats(client):
    r = client.post("/api/compress", data={
        **_upload(client, TEXT, "h.txt"), "codec": "zstd"},
        content_type="multipart/form-data")
    _wait_job(client, r.get_json()["job_id"])
    h = client.get("/api/history").get_json()
    assert h["ok"] and len(h["history"]) >= 1
    assert h["history"][0]["codec"] == "zstd"
    s = client.get("/api/stats").get_json()
    assert s["ok"]
    codecs = {c["codec"] for c in s["stats"]["codecs"]}
    assert "zstd" in codecs


def test_static_assets_served(client):
    r = client.get("/static/css/style.css")
    assert r.status_code == 200
    r = client.get("/static/js/app.js")
    assert r.status_code == 200
    r = client.get("/static/vendor/chart.umd.min.js")
    assert r.status_code == 200
    assert len(r.data) > 100000


def test_job_errors_do_not_leak_paths(client):
    """Fix 1: job.error must never contain absolute filesystem paths."""
    r = client.post("/api/compress", data={
        "file": (io.BytesIO(b"data"), "a.txt"), "mode": "auto",
        "codec": "zstd",
        "dictionary": (io.BytesIO(b"junk"), "bad.dict")},
        content_type="multipart/form-data")
    job = _wait_job(client, r.get_json()["job_id"])
    assert job["status"] == "error"
    err = job["error"] or ""
    assert "\\" not in err and "C:" not in err
    assert "<" in err  # path replaced by <basename> placeholder


def test_sanitize_error_unit():
    from dfc.web.security import sanitize_error

    out = sanitize_error(
        r"dictionary too small: C:\Users\x\Temp\jobs\abc\bad.dict",
        r"C:\Users\x\Temp\webroot")
    assert "C:\\" not in out and "Users" not in out
    assert "<bad.dict>" in out or "<workspace>" in out
    out2 = sanitize_error("fail at /home/user/proj/jobs/j1/file.bin")
    assert "/home/" not in out2 and "<file.bin>" in out2
    # benign text untouched
    assert sanitize_error("ratio 0.5, codec zstd") == "ratio 0.5, codec zstd"


def test_download_filename_is_friendly(client):
    """Fix 2: Content-Disposition uses sanitized original name + codec ext."""
    r = client.post("/api/compress", data={
        **_upload(client, TEXT, "report final.txt"), "codec": "zstd"},
        content_type="multipart/form-data")
    job = _wait_job(client, r.get_json()["job_id"])
    res = job["result"]
    assert res["filename"] == "report_final.txt.zst"
    dl = client.get(f"/api/files/{res['output_token']}/download")
    cd = dl.headers.get("Content-Disposition", "")
    assert "report_final.txt.zst" in cd
    assert "input_" not in cd
    # manifest too
    dl2 = client.get(f"/api/files/{res['manifest_token']}/download")
    assert "report_final.txt.zst.dfc.json" in \
        dl2.headers.get("Content-Disposition", "")


def test_decompress_download_filename(client):
    """Fix 2: decompressed download strips the codec suffix."""
    r = client.post("/api/compress", data={
        **_upload(client, TEXT, "orig.txt"), "codec": "gzip"},
        content_type="multipart/form-data")
    comp = _wait_job(client, r.get_json()["job_id"])["result"]
    comp_bytes = client.get(
        f"/api/files/{comp['output_token']}/download").data
    r = client.post("/api/decompress", data={
        "file": (io.BytesIO(comp_bytes), "orig.txt.gz")},
        content_type="multipart/form-data")
    job = _wait_job(client, r.get_json()["job_id"])
    res = job["result"]
    assert res["filename"] == "orig.txt"
    dl = client.get(f"/api/files/{res['output_token']}/download")
    assert "orig.txt" in dl.headers.get("Content-Disposition", "")


def test_history_table_scrollable(client):
    """Fix 3: tables wrapped in horizontal-scroll container."""
    html = client.get("/").data.decode()
    assert 'class="table-wrap"' in html
    css = client.get("/static/css/style.css").data.decode()
    assert "overflow-x" in css


def test_indeterminate_progress_for_decompress(client, monkeypatch):
    """Fix 4: decompress reports progress=-1 (indeterminate), not fake %."""
    import dfc.decompressor as dec

    r = client.post("/api/compress", data={
        **_upload(client, TEXT, "p.txt"), "codec": "zstd"},
        content_type="multipart/form-data")
    comp = _wait_job(client, r.get_json()["job_id"])["result"]
    comp_bytes = client.get(
        f"/api/files/{comp['output_token']}/download").data

    orig = dec.decompress_file
    seen = {}

    def slow(*a, **kw):
        # capture progress while the (patched-slow) job runs
        import time as _t
        _t.sleep(0.4)
        return orig(*a, **kw)

    monkeypatch.setattr(dec, "decompress_file", slow)
    r = client.post("/api/decompress", data={
        "file": (io.BytesIO(comp_bytes), "p.txt.zst")},
        content_type="multipart/form-data")
    jid = r.get_json()["job_id"]
    # poll while running
    for _ in range(60):
        j = client.get(f"/api/jobs/{jid}").get_json()["job"]
        if j["status"] == "running":
            seen["progress"] = j["progress"]
            break
        if j["status"] in ("done", "error"):
            break
        time.sleep(0.02)
    job = _wait_job(client, jid)
    assert job["status"] == "done"
    if "progress" in seen:
        assert seen["progress"] < 0  # indeterminate marker, not fake %


def test_benchmark_endpoint_small(client):
    r = client.post("/api/benchmark", data={
        "size_mb": "0.5", "iterations": "1", "datasets": "text"})
    assert r.status_code == 202
    job = _wait_job(client, r.get_json()["job_id"], timeout=60)
    assert job["status"] == "done", job.get("error")
    assert "SYNTHETIC" in job["result"]["label"]
    assert any(row["codec"] == "zstd" for row in job["result"]["rows"])
