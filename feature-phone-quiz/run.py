"""
run.py
Entry point to launch the Feature-Phone Quiz & Revision Service locally.
Runs the Flask backend (with automatic fallback check if dependencies are missing).
"""

import os
import sys

BACKEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


def main():
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"

    try:
        from app import create_app
        app = create_app()
        print(f"Starting GraminSMS Quiz (Flask) on http://127.0.0.1:{port}")
        app.run(host="0.0.0.0", port=port, debug=debug)
    except ImportError as exc:
        print(f"Flask not installed ({exc}). Please run: pip install -r backend/requirements.txt")
        sys.exit(1)


if __name__ == "__main__":
    main()
