"""
app.py
Main Flask application factory.
Initializes SQLite database, registers REST API blueprint,
and serves the separated frontend HTML/CSS/JS pages.
"""

import os
from flask import Flask, send_from_directory
from database import init_db
from routes import api_bp

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")


def create_app(db_path=None, seed_demo=True):
    """Create and configure the Flask application."""
    if db_path:
        os.environ["DATABASE_PATH"] = db_path

    app = Flask(__name__, static_folder=None)
    app.config["JSON_SORT_KEYS"] = False

    # Initialize SQLite tables and optional demo data
    init_db(db_path=db_path, seed_demo=seed_demo)

    # Register REST API routes (/api/*)
    app.register_blueprint(api_bp)

    # Serve separated frontend files
    @app.route("/")
    def serve_home():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.route("/<path:filename>")
    def serve_frontend(filename):
        full_path = os.path.join(FRONTEND_DIR, filename)
        if os.path.isfile(full_path):
            return send_from_directory(FRONTEND_DIR, filename)
        return send_from_directory(FRONTEND_DIR, "index.html")

    return app


if __name__ == "__main__":
    flask_app = create_app()
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    flask_app.run(host="0.0.0.0", port=port, debug=debug)
