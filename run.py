"""Development server entry point for the Research Paper Aggregator."""

from __future__ import annotations

import os

from dotenv import load_dotenv

from app import create_app

load_dotenv()
app = create_app()


if __name__ == "__main__":
    ssl_cert = os.getenv("FLASK_SSL_CERT")
    ssl_key = os.getenv("FLASK_SSL_KEY")
    ssl_context = (ssl_cert, ssl_key) if ssl_cert and ssl_key else None
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), ssl_context=ssl_context)
