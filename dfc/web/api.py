"""REST API blueprint for the dfc web dashboard."""

from __future__ import annotations

import os
from pathlib import Path

from flask import (Blueprint, jsonify, render_template, request,
                   send_file)

from dfc import compressor, decompressor, verify as verify_mod
from dfc.errors import DfcError
from dfc.web import history
from dfc.web.jobs import JobManager
from dfc.web.security import (check_size, safe_filename, sanitize_error)
from dfc.web.storage import Workspace

bp = Blueprint("dfc_web", __name__)

def _sanitize(text: str) -> str:
    return sanitize_error(text, get_workspace().root)


jobs = JobManager(error_filter=_sanitize)
_workspace: Workspace | None = None


def get_workspace() -> Workspace:
    global _workspace
    if _workspace is None:
        _workspace = Workspace()
    return _workspace


def _err(msg: str, code: int = 400):
    return jsonify({"ok": False, "error": msg}), code


def _save_upload(fs, job_id: str, role: str = "input"):
    """Validate + persist an uploaded file NOW (request context alive).

    Returns (path, token, original_name).
    """
    if fs is None or not getattr(fs, "filename", None):
        raise DfcError("missing file upload")
    orig_name = safe_filename(fs.filename)
    fs.stream.seek(0, os.SEEK_END)
    size = fs.stream.tell()
    fs.stream.seek(0)
    check_size(size)
    path, token = get_workspace().save_upload(fs, job_id, role)
    return path, token, orig_name


def _maybe_save(fs, job_id: str, role: str):
    """Save an optional upload; returns path or None."""
    if fs is None or not getattr(fs, "filename", None):
        return None
    path, _, _ = _save_upload(fs, job_id, role)
    return path


# ---------------------------------------------------------------- pages

@bp.get("/")
def index():
    return render_template("index.html")


# ---------------------------------------------------------------- jobs

@bp.get("/api/jobs/<job_id>")
def job_status(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        return _err("unknown job", 404)
    return jsonify({"ok": True, "job": jobs.to_dict(job)})


@bp.get("/api/files/<token>/download")
def download(token: str):
    path = get_workspace().resolve(token)
    if path is None:
        return _err("file not found or expired", 404)
    name = get_workspace().download_name(token) or path.name
    return send_file(path, as_attachment=True, download_name=name)


# ---------------------------------------------------------------- compress

@bp.post("/api/compress")
def api_compress():
    mode = request.form.get("mode", "auto")
    codec = request.form.get("codec") or None
    if codec == "auto":
        codec = None

    job = jobs.create("compress", {"mode": mode, "codec": codec})
    jid = job.id

    # save uploads synchronously - request streams close after response
    try:
        in_path, _, orig_name = _save_upload(request.files.get("file"),
                                             jid, "input")
        dict_path = _maybe_save(request.files.get("dictionary"),
                                jid, "dict")
    except DfcError as exc:
        jobs.set(jid, status="error", error=_sanitize(str(exc)))
        return jsonify({"ok": True, "job_id": jid}), 202

    ws = get_workspace()

    def work() -> dict:
        size = in_path.stat().st_size
        cb = jobs.progress_cb(jid, size)
        res = compressor.compress_file(
            in_path, mode=mode, codec=codec,
            dictionary=str(dict_path) if dict_path else None,
            progress_cb=cb, force=True,
        )
        out_path = Path(res["output"])
        from dfc.codecs import get_codec

        suffix = get_codec(res["codec"]).suffix
        friendly = orig_name + suffix
        _, out_token = ws.register(out_path, jid, "output",
                                   download_name=friendly)
        man_path = Path(res["manifest"])
        man_token = None
        if man_path.is_file():
            _, man_token = ws.register(man_path, jid, "manifest",
                                       download_name=friendly + ".dfc.json")
        history.record(
            "compress", orig_name,
            codec=res["codec"], mode=mode,
            original_size=res["original_size"],
            compressed_size=res["compressed_size"], ratio=res["ratio"],
            elapsed=res["elapsed"], status="ok")
        return {
            "output_token": out_token,
            "manifest_token": man_token,
            "filename": friendly,
            "codec": res["codec"], "level": res["level"], "mode": mode,
            "original_size": res["original_size"],
            "compressed_size": res["compressed_size"],
            "ratio": res["ratio"], "elapsed": res["elapsed"],
            "warnings": res.get("warnings", []),
            "reasons": res.get("reasons", []),
        }

    jobs.run(jid, work)
    return jsonify({"ok": True, "job_id": jid}), 202


# ------------------------------------------------------------- decompress

@bp.post("/api/decompress")
def api_decompress():
    job = jobs.create("decompress")
    jid = job.id

    try:
        in_path, _, orig_name = _save_upload(request.files.get("file"),
                                             jid, "input")
        dict_path = _maybe_save(request.files.get("dictionary"),
                                jid, "dict")
        man_path = _maybe_save(request.files.get("manifest"),
                               jid, "manifest")
    except DfcError as exc:
        jobs.set(jid, status="error", error=_sanitize(str(exc)))
        return jsonify({"ok": True, "job_id": jid}), 202

    ws = get_workspace()

    # place optional manifest where decompressor expects it
    if man_path is not None:
        target = Path(str(in_path) + ".dfc.json")
        if man_path != target:
            try:
                man_path.replace(target)
            except OSError:
                pass

    def work() -> dict:
        jobs.set(jid, progress=-1.0, progress_label="working")
        res = decompressor.decompress_file(
            in_path,
            dictionary=str(dict_path) if dict_path else None,
            force=True, verify=True)
        out_path = Path(res["output"])
        from dfc.codecs import get_codec

        suffix = get_codec(res["codec"]).suffix
        friendly = orig_name
        if friendly.lower().endswith(suffix):
            friendly = friendly[: -len(suffix)]
        _, out_token = ws.register(out_path, jid, "output",
                                   download_name=friendly)
        history.record("decompress", orig_name, codec=res["codec"],
                       original_size=out_path.stat().st_size,
                       elapsed=res["elapsed"], status="ok")
        return {
            "output_token": out_token,
            "filename": friendly,
            "codec": res["codec"], "elapsed": res["elapsed"],
            "verified": res.get("verified"),
        }

    jobs.run(jid, work)
    return jsonify({"ok": True, "job_id": jid}), 202


# ----------------------------------------------------------------- verify

@bp.post("/api/verify")
def api_verify():
    job = jobs.create("verify")
    jid = job.id

    try:
        in_path, _, orig_name = _save_upload(request.files.get("file"),
                                             jid, "input")
        man_path = _maybe_save(request.files.get("manifest"),
                               jid, "manifest")
    except DfcError as exc:
        jobs.set(jid, status="error", error=_sanitize(str(exc)))
        return jsonify({"ok": True, "job_id": jid}), 202

    # place uploaded manifest next to the compressed input so
    # verify_file resolves it as <input>.dfc.json
    if man_path is not None:
        target = Path(str(in_path) + ".dfc.json")
        if man_path != target:
            try:
                man_path.replace(target)
            except OSError:
                pass
    verify_target = in_path

    def work() -> dict:
        jobs.set(jid, progress=-1.0, progress_label="working")
        report = verify_mod.verify_file(str(verify_target), roundtrip=True)
        history.record("verify", orig_name, status="ok")
        return {"ok": report["ok"], "checks": report["checks"],
                "codec": report["codec"]}

    jobs.run(jid, work)
    return jsonify({"ok": True, "job_id": jid}), 202


# --------------------------------------------------------------- benchmark

@bp.post("/api/benchmark")
def api_benchmark():
    from dfc import benchmark as bench

    try:
        size_mb = float(request.form.get("size_mb", "2"))
        iterations = int(request.form.get("iterations", "1"))
        datasets = request.form.get("datasets") or None
    except ValueError:
        return _err("invalid benchmark parameters")
    size_mb = max(0.1, min(size_mb, 16.0))
    iterations = max(1, min(iterations, 3))
    names = datasets.split(",") if datasets else None

    job = jobs.create("benchmark", {"size_mb": size_mb,
                                    "iterations": iterations})
    jid = job.id

    def work() -> dict:
        jobs.set(jid, progress=-1.0, progress_label="benchmarking")
        rows = bench.run_benchmark(size_mb, iterations, names)
        return {"label": bench.SYNTHETIC_LABEL, "rows": rows,
                "size_mb": size_mb, "iterations": iterations}

    jobs.run(jid, work)
    return jsonify({"ok": True, "job_id": jid}), 202


# --------------------------------------------------------------- history

@bp.get("/api/history")
def api_history():
    limit = min(int(request.args.get("limit", "100")), 500)
    return jsonify({"ok": True, "history": history.list_history(limit)})


@bp.get("/api/stats")
def api_stats():
    return jsonify({"ok": True, "stats": history.stats()})
