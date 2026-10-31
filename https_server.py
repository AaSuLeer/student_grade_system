import os
from pathlib import Path

from cheroot.ssl.builtin import BuiltinSSLAdapter
from cheroot.wsgi import Server as WSGIServer


WEAK_SECRET_KEYS = {
    "",
    "dev-secret-change-me",
    "local-dev-secret",
    "<generate-a-strong-random-secret>",
}


def _project_path(value):
    path = Path(value)
    if not path.is_absolute():
        path = Path(__file__).resolve().parent / path
    return path.resolve()


def serve_https(app):
    host = os.getenv("HTTPS_HOST", "0.0.0.0").strip() or "0.0.0.0"
    port = int(os.getenv("HTTPS_PORT", "8443"))
    cert_path = _project_path(
        os.getenv("HTTPS_CERT_FILE", "certs/server.crt")
    )
    key_path = _project_path(
        os.getenv("HTTPS_KEY_FILE", "certs/server.key")
    )
    secret_key = str(app.config.get("SECRET_KEY") or "")

    if secret_key in WEAK_SECRET_KEYS or len(secret_key) < 32:
        raise RuntimeError(
            "SECRET_KEY is missing or weak. Run scripts/setup_lan_https.py first."
        )
    if not cert_path.is_file():
        raise RuntimeError(f"HTTPS certificate not found: {cert_path}")
    if not key_path.is_file():
        raise RuntimeError(f"HTTPS private key not found: {key_path}")

    server = WSGIServer((host, port), app)
    server.ssl_adapter = BuiltinSSLAdapter(str(cert_path), str(key_path))
    print(f"HTTPS server listening on https://{host}:{port}")
    try:
        server.start()
    except KeyboardInterrupt:
        server.stop()
