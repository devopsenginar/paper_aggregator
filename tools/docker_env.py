"""Create local Compose secrets once; never print or replace existing values."""
import os
import secrets
from pathlib import Path


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / ".env.docker"
    content = (
        f"POSTGRES_PASSWORD={secrets.token_hex(24)}\n"
        f"SECRET_KEY={secrets.token_hex(32)}\n"
        f"SCHEDULER_SECRET={secrets.token_hex(32)}\n"
        "APP_PORT=5100\nAPP_BIND=127.0.0.1\n"
        "PUBLIC_BASE_URL=http://localhost:5100\n"
        "NOTIFICATIONS_ENABLED=false\nSCHEDULER_POLL_SECONDS=300\n"
    )
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print("Keeping existing .env.docker.")
    else:
        with os.fdopen(fd, "w") as output:
            output.write(content)
        print("Created .env.docker with local deployment secrets (mode 0600).")
