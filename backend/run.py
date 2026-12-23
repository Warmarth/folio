import os

from app import create_app

app = create_app()

if __name__ == '__main__':
    # Local development only; Docker runs gunicorn. The debugger lets anyone who can reach it
    # run code on this machine, so it is opt-in and only ever listens on this computer.
    debug = os.environ.get("FLASK_DEBUG", "").strip().lower() in ("1", "true", "on")
    app.run(host="127.0.0.1" if debug else "0.0.0.0", port=5000, debug=debug)
