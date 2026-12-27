"""Production entry point: Waitress, a threaded WSGI server that runs on Linux and Windows."""

import logging
import os

from waitress import serve

from backend.app import app

if __name__ == "__main__":
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "5000"))
    logging.getLogger("retractguard.backend").info("Serving on %s:%s", host, port)
    serve(app, host=host, port=port, threads=int(os.environ.get("WEB_THREADS", "8")),
          max_request_body_size=app.config["MAX_CONTENT_LENGTH"], ident="retractguard")
