"""Production entry point: Waitress, a threaded WSGI server that runs on Linux and Windows."""

import logging
import os

from waitress import serve

from backend.app import app
from src.retraction_watch import get_retraction_watch_index

if __name__ == "__main__":
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "5000"))
    logging.getLogger("retractguard.backend").info("Serving on %s:%s", host, port)
    get_retraction_watch_index()  # load now, so the first request and health check are not slow
    serve(app, host=host, port=port, threads=int(os.environ.get("WEB_THREADS", "8")),
          max_request_body_size=app.config["MAX_CONTENT_LENGTH"], ident="retractguard")
