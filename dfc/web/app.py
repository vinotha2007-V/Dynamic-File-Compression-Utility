"""Flask application factory for the dfc dashboard."""

from __future__ import annotations

import os

from flask import Flask, jsonify

from dfc.errors import DfcError
from dfc.web.api import bp


def create_app() -> Flask:
    here = os.path.dirname(os.path.abspath(__file__))
    app = Flask(
        __name__,
        template_folder=os.path.join(here, "templates"),
        static_folder=os.path.join(here, "static"),
    )
    app.config["MAX_CONTENT_LENGTH"] = int(
        os.environ.get("DFC_MAX_UPLOAD_MB", "200")) * 1024 * 1024
    app.register_blueprint(bp)

    @app.errorhandler(DfcError)
    def _dfc_error(exc):
        return jsonify({"ok": False, "error": str(exc)}), 400

    @app.errorhandler(413)
    def _too_large(exc):
        return jsonify({"ok": False,
                        "error": "upload exceeds maximum size"}), 413

    @app.errorhandler(404)
    def _nf(exc):
        return jsonify({"ok": False, "error": "not found"}), 404

    return app


app = create_app()
