import os
from pathlib import Path
from wsgiref.simple_server import make_server

from testmed.web import create_app


def main():
    admin_password = os.environ.get("ADMIN_PASSWORD", "")
    if len(admin_password) < 8:
        raise SystemExit("Définissez ADMIN_PASSWORD avec au moins 8 caractères.")
    database_path = os.environ.get("DATABASE_PATH", "testmed.db")
    static_dir = Path(__file__).resolve().parent / "static"
    application = create_app(
        database_path=database_path,
        admin_username=os.environ.get("ADMIN_USERNAME", "admin"),
        admin_password=admin_password,
        static_dir=static_dir,
    )
    port = int(os.environ.get("PORT", "8000"))
    with make_server("127.0.0.1", port, application) as server:
        print(f"Application disponible sur http://127.0.0.1:{port}")
        server.serve_forever()


if __name__ == "__main__":
    main()
