import base64
import binascii
import json
import math
import re
import sqlite3
import time
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs

from .db import connect, initialize, utc_now
from .security import create_session_token, hash_password, verify_password

MAX_BODY_BYTES = 12 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
SESSION_DURATION_SECONDS = 7 * 24 * 60 * 60
ALLOWED_IMAGE_TYPES = {
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
}
STATIC_FILES = {
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/static/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def json_response(payload, status="200 OK", extra_headers=None):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
    ]
    if extra_headers:
        headers.extend(extra_headers)
    return status, headers, body


def html_response(body, status="200 OK"):
    encoded = body.encode("utf-8")
    return status, [
        ("Content-Type", "text/html; charset=utf-8"),
        ("Content-Length", str(len(encoded))),
        ("Cache-Control", "no-store"),
    ], encoded


def redirect(location):
    return "302 Found", [("Location", location), ("Content-Length", "0")], b""


def empty_response(status="204 No Content", extra_headers=None):
    headers = [("Content-Length", "0"), ("Cache-Control", "no-store")]
    if extra_headers:
        headers.extend(extra_headers)
    return status, headers, b""


def login_page():
    return """<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Connexion · Cas cliniques d’hématologie</title>
  <link rel="stylesheet" href="/static/styles.css">
</head>
<body class="login-body">
  <main class="login-card">
    <p class="eyebrow">Hématologie</p>
    <h1>Cas cliniques</h1>
    <p class="muted">Espace administrateur pour les lames, graphiques XN et compteurs cellulaires.</p>
    <form id="login-form" class="stack">
      <label>Identifiant
        <input name="username" autocomplete="username" required>
      </label>
      <label>Mot de passe
        <input name="password" type="password" autocomplete="current-password" required>
      </label>
      <p id="login-error" class="error" role="alert"></p>
      <button type="submit" class="primary">Se connecter</button>
    </form>
  </main>
  <script src="/static/app.js" defer></script>
</body>
</html>"""


def application_page(page, case_id=None):
    case_attribute = f' data-case-id="{case_id}"' if case_id is not None else ""
    return f"""<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Cas cliniques d’hématologie</title>
  <link rel="stylesheet" href="/static/styles.css">
</head>
<body data-page="{page}"{case_attribute}>
  <header class="topbar">
    <a class="brand" href="/cases">Hématologie · Cas cliniques</a>
    <nav aria-label="Navigation principale">
      <a href="/cases">Cas et lames</a>
      <a href="/counters">Modèles de compteur</a>
      <button id="logout-button" class="link-button" type="button">Déconnexion</button>
    </nav>
  </header>
  <main id="app" class="container">
    <p class="muted">Chargement…</p>
  </main>
  <script src="/static/app.js" defer></script>
</body>
</html>"""


class Application:
    def __init__(self, database_path, admin_username, admin_password, static_dir):
        self.database_path = str(database_path)
        self.admin_username = admin_username
        self.static_dir = Path(static_dir)
        connection = connect(self.database_path)
        try:
            initialize(connection)
            connection.execute(
                """
                INSERT INTO metadata (key, value) VALUES ('admin_password_hash', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (hash_password(admin_password),),
            )
            connection.execute(
                "DELETE FROM sessions WHERE expires_at <= ?", (int(time.time()),)
            )
            connection.commit()
        finally:
            connection.close()

    def __call__(self, environ, start_response):
        try:
            status, headers, body = self.dispatch(environ)
        except ApiError as error:
            if environ.get("PATH_INFO", "").startswith("/api/"):
                status, headers, body = json_response(
                    {"error": error.message},
                    status=f"{error.status} {self.status_text(error.status)}",
                )
            else:
                status, headers, body = html_response(
                    f"<!doctype html><html lang=\"fr\"><meta charset=\"utf-8\"><title>Erreur</title><body><h1>{error.status}</h1><p>{error.message}</p></body></html>",
                    status=f"{error.status} {self.status_text(error.status)}",
                )
        except Exception:
            status, headers, body = json_response(
                {"error": "Erreur interne du serveur."}, status="500 Internal Server Error"
            )
        start_response(status, headers)
        return [body]

    @staticmethod
    def status_text(status):
        return {
            400: "Bad Request",
            401: "Unauthorized",
            404: "Not Found",
            405: "Method Not Allowed",
            409: "Conflict",
            413: "Payload Too Large",
            500: "Internal Server Error",
        }.get(status, "Error")

    def dispatch(self, environ):
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "") or "/"
        if path in STATIC_FILES and method == "GET":
            return self.serve_static(path)
        connection = connect(self.database_path)
        try:
            session_token = self.get_session_token(connection, environ)
            if path == "/api/login":
                if method != "POST":
                    raise ApiError(405, "Méthode non autorisée.")
                return self.login(connection, environ)
            if path == "/api/logout":
                if method != "POST":
                    raise ApiError(405, "Méthode non autorisée.")
                if session_token:
                    connection.execute("DELETE FROM sessions WHERE token = ?", (session_token,))
                    connection.commit()
                return empty_response(
                    extra_headers=[("Set-Cookie", self.session_cookie("", 0))]
                )
            if path.startswith("/api/"):
                if not session_token:
                    raise ApiError(401, "Authentification requise.")
                return self.api(connection, method, path, environ)
            return self.page(method, path, session_token)
        finally:
            connection.close()

    def serve_static(self, path):
        file_name, content_type = STATIC_FILES[path]
        body = (self.static_dir / file_name).read_bytes()
        return "200 OK", [
            ("Content-Type", content_type),
            ("Content-Length", str(len(body))),
            ("X-Content-Type-Options", "nosniff"),
        ], body

    def get_session_token(self, connection, environ):
        cookie = SimpleCookie()
        try:
            cookie.load(environ.get("HTTP_COOKIE", ""))
        except CookieError:
            return None
        morsel = cookie.get("session")
        if not morsel:
            return None
        token = morsel.value
        row = connection.execute(
            "SELECT expires_at FROM sessions WHERE token = ?", (token,)
        ).fetchone()
        if row is None or row["expires_at"] <= int(time.time()):
            return None
        return token

    @staticmethod
    def session_cookie(token, max_age):
        return f"session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}"

    def login(self, connection, environ):
        data = self.read_json(environ)
        username = data.get("username", "")
        password = data.get("password", "")
        row = connection.execute(
            "SELECT value FROM metadata WHERE key = 'admin_password_hash'"
        ).fetchone()
        valid = (
            isinstance(username, str)
            and isinstance(password, str)
            and username == self.admin_username
            and row is not None
            and verify_password(password, row["value"])
        )
        if not valid:
            raise ApiError(401, "Identifiants invalides.")
        connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (int(time.time()),))
        token = create_session_token()
        expires_at = int(time.time()) + SESSION_DURATION_SECONDS
        connection.execute(
            "INSERT INTO sessions (token, expires_at) VALUES (?, ?)",
            (token, expires_at),
        )
        connection.commit()
        return json_response(
            {"username": self.admin_username},
            extra_headers=[
                ("Set-Cookie", self.session_cookie(token, SESSION_DURATION_SECONDS))
            ],
        )

    def page(self, method, path, session_token):
        if method != "GET":
            raise ApiError(405, "Méthode non autorisée.")
        if path == "/login":
            if session_token:
                return redirect("/cases")
            return html_response(login_page())
        if path == "/":
            return redirect("/cases" if session_token else "/login")
        if not session_token:
            return redirect("/login")
        if path == "/cases":
            return html_response(application_page("cases"))
        match = re.fullmatch(r"/cases/(\d+)", path)
        if match:
            return html_response(application_page("case", int(match.group(1))))
        if path == "/counters":
            return html_response(application_page("counters"))
        raise ApiError(404, "Page introuvable.")

    def api(self, connection, method, path, environ):
        if path == "/api/me" and method == "GET":
            return json_response({"username": self.admin_username})
        if path == "/api/cases":
            if method == "GET":
                return self.list_cases(connection, environ)
            if method == "POST":
                return self.create_case(connection, environ)
        match = re.fullmatch(r"/api/cases/(\d+)", path)
        if match:
            case_id = int(match.group(1))
            if method == "GET":
                return json_response(self.case_detail(connection, case_id))
            if method == "PATCH":
                return self.update_case(connection, case_id, environ)
            if method == "DELETE":
                self.get_case(connection, case_id)
                connection.execute("DELETE FROM cases WHERE id = ?", (case_id,))
                connection.commit()
                return empty_response()
        match = re.fullmatch(r"/api/cases/(\d+)/images", path)
        if match and method == "POST":
            return self.create_image(connection, int(match.group(1)), environ)
        match = re.fullmatch(r"/api/cases/(\d+)/counts", path)
        if match and method == "POST":
            return self.create_count(connection, int(match.group(1)), environ)
        match = re.fullmatch(r"/api/images/(\d+)", path)
        if match:
            image_id = int(match.group(1))
            if method == "GET":
                return self.serve_image(connection, image_id)
            if method == "DELETE":
                connection.execute("DELETE FROM images WHERE id = ?", (image_id,))
                connection.commit()
                return empty_response()
        if path == "/api/count-templates":
            if method == "GET":
                return json_response(self.list_count_templates(connection))
            if method == "POST":
                return self.create_count_template(connection, environ)
        match = re.fullmatch(r"/api/counts/(\d+)", path)
        if match and method == "DELETE":
            connection.execute("DELETE FROM cell_counts WHERE id = ?", (int(match.group(1)),))
            connection.commit()
            return empty_response()
        raise ApiError(404, "Ressource introuvable.")

    def read_json(self, environ):
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError as error:
            raise ApiError(400, "Longueur de requête invalide.") from error
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise ApiError(413, "Requête trop volumineuse.")
        raw = environ["wsgi.input"].read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ApiError(400, "Corps JSON invalide.") from error
        if not isinstance(data, dict):
            raise ApiError(400, "Un objet JSON est attendu.")
        return data

    @staticmethod
    def text_field(data, name, required=False, max_length=5000, default=""):
        value = data.get(name, default)
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ApiError(400, f"Le champ {name} doit être une chaîne de caractères.")
        value = value.strip()
        if required and not value:
            raise ApiError(400, f"Le champ {name} est obligatoire.")
        if len(value) > max_length:
            raise ApiError(400, f"Le champ {name} est trop long.")
        return value

    def list_cases(self, connection, environ):
        query = parse_qs(environ.get("QUERY_STRING", "")).get("q", [""])[0].strip()
        pattern = f"%{query}%"
        rows = connection.execute(
            """
            SELECT c.*,
                   (SELECT COUNT(*) FROM images i WHERE i.case_id = c.id) AS image_count,
                   (SELECT COUNT(*) FROM cell_counts cc WHERE cc.case_id = c.id) AS count_count
            FROM cases c
            WHERE ? = '' OR c.lame_number LIKE ? OR c.patient_reference LIKE ? OR c.diagnosis LIKE ?
            ORDER BY c.created_at DESC, c.id DESC
            """,
            (query, pattern, pattern, pattern),
        ).fetchall()
        return json_response([self.case_summary(row) for row in rows])

    @staticmethod
    def case_summary(row):
        return {
            "id": row["id"],
            "lame_number": row["lame_number"],
            "patient_reference": row["patient_reference"],
            "clinical_context": row["clinical_context"],
            "diagnosis": row["diagnosis"],
            "notes": row["notes"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "image_count": row["image_count"],
            "count_count": row["count_count"],
        }

    def get_case(self, connection, case_id):
        row = connection.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
        if row is None:
            raise ApiError(404, "Cas clinique introuvable.")
        return row

    def create_case(self, connection, environ):
        data = self.read_json(environ)
        now = utc_now()
        try:
            cursor = connection.execute(
                """
                INSERT INTO cases (
                    lame_number, patient_reference, clinical_context, diagnosis, notes,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.text_field(data, "lame_number", required=True, max_length=80),
                    self.text_field(data, "patient_reference", max_length=120),
                    self.text_field(data, "clinical_context"),
                    self.text_field(data, "diagnosis"),
                    self.text_field(data, "notes"),
                    now,
                    now,
                ),
            )
            connection.commit()
        except sqlite3.IntegrityError as error:
            connection.rollback()
            raise ApiError(409, "Ce numéro de lame existe déjà.") from error
        return json_response(
            self.case_detail(connection, cursor.lastrowid), status="201 Created"
        )

    def update_case(self, connection, case_id, environ):
        current = self.get_case(connection, case_id)
        data = self.read_json(environ)
        values = {}
        for field in (
            "lame_number",
            "patient_reference",
            "clinical_context",
            "diagnosis",
            "notes",
        ):
            if field in data:
                values[field] = self.text_field(
                    data,
                    field,
                    required=field == "lame_number",
                    max_length=(
                        80 if field == "lame_number"
                        else 120 if field == "patient_reference"
                        else 5000
                    ),
                )
            else:
                values[field] = current[field]
        try:
            connection.execute(
                """
                UPDATE cases
                SET lame_number = ?, patient_reference = ?, clinical_context = ?,
                    diagnosis = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    values["lame_number"],
                    values["patient_reference"],
                    values["clinical_context"],
                    values["diagnosis"],
                    values["notes"],
                    utc_now(),
                    case_id,
                ),
            )
            connection.commit()
        except sqlite3.IntegrityError as error:
            connection.rollback()
            raise ApiError(409, "Ce numéro de lame existe déjà.") from error
        return json_response(self.case_detail(connection, case_id))

    def case_detail(self, connection, case_id):
        row = self.get_case(connection, case_id)
        result = self.case_summary(
            connection.execute(
                """
                SELECT c.*,
                       (SELECT COUNT(*) FROM images i WHERE i.case_id = c.id) AS image_count,
                       (SELECT COUNT(*) FROM cell_counts cc WHERE cc.case_id = c.id) AS count_count
                FROM cases c WHERE c.id = ?
                """,
                (case_id,),
            ).fetchone()
        )
        result["images"] = [
            {
                "id": image["id"],
                "title": image["title"],
                "content_type": image["content_type"],
                "created_at": image["created_at"],
                "url": f"/api/images/{image['id']}",
            }
            for image in connection.execute(
                "SELECT * FROM images WHERE case_id = ? ORDER BY created_at DESC, id DESC",
                (case_id,),
            ).fetchall()
        ]
        result["counts"] = [
            self.count_dict(count)
            for count in connection.execute(
                """
                SELECT cc.*, ct.name AS template_name, ct.fields AS template_fields
                FROM cell_counts cc
                JOIN count_templates ct ON ct.id = cc.template_id
                WHERE cc.case_id = ?
                ORDER BY cc.created_at DESC, cc.id DESC
                """,
                (case_id,),
            ).fetchall()
        ]
        return result

    def create_image(self, connection, case_id, environ):
        self.get_case(connection, case_id)
        data = self.read_json(environ)
        title = self.text_field(data, "title", max_length=160) or "Graphique XN"
        content_type = self.text_field(data, "content_type", max_length=80)
        if content_type not in ALLOWED_IMAGE_TYPES:
            raise ApiError(400, "Format image non pris en charge.")
        encoded = data.get("data_base64")
        if not isinstance(encoded, str) or not encoded:
            raise ApiError(400, "Données image manquantes.")
        if encoded.startswith("data:"):
            encoded = encoded.split(",", 1)[-1]
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ApiError(400, "Image encodée en base64 invalide.") from error
        if not raw or len(raw) > MAX_IMAGE_BYTES:
            raise ApiError(413, "L’image doit faire moins de 5 Mo.")
        if not self.valid_image_signature(raw, content_type):
            raise ApiError(400, "Le contenu de l’image ne correspond pas à son format.")
        cursor = connection.execute(
            """
            INSERT INTO images (case_id, title, content_type, data, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (case_id, title, content_type, raw, utc_now()),
        )
        connection.commit()
        return json_response(
            {
                "id": cursor.lastrowid,
                "title": title,
                "content_type": content_type,
                "url": f"/api/images/{cursor.lastrowid}",
            },
            status="201 Created",
        )

    @staticmethod
    def valid_image_signature(raw, content_type):
        if content_type == "image/png":
            return raw.startswith(b"\x89PNG\r\n\x1a\n")
        if content_type == "image/jpeg":
            return raw.startswith(b"\xff\xd8\xff")
        if content_type == "image/gif":
            return raw.startswith((b"GIF87a", b"GIF89a"))
        if content_type == "image/webp":
            return len(raw) >= 12 and raw.startswith(b"RIFF") and raw[8:12] == b"WEBP"
        return False

    def serve_image(self, connection, image_id):
        row = connection.execute(
            "SELECT content_type, data FROM images WHERE id = ?", (image_id,)
        ).fetchone()
        if row is None:
            raise ApiError(404, "Image introuvable.")
        body = bytes(row["data"])
        return "200 OK", [
            ("Content-Type", row["content_type"]),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "private, max-age=3600"),
            ("X-Content-Type-Options", "nosniff"),
            ("Content-Security-Policy", "default-src 'none'; sandbox"),
        ], body

    @staticmethod
    def template_dict(row):
        return {
            "id": row["id"],
            "name": row["name"],
            "fields": json.loads(row["fields"]),
            "created_at": row["created_at"],
        }

    def list_count_templates(self, connection):
        rows = connection.execute(
            "SELECT * FROM count_templates ORDER BY name COLLATE NOCASE"
        ).fetchall()
        return [self.template_dict(row) for row in rows]

    def create_count_template(self, connection, environ):
        data = self.read_json(environ)
        name = self.text_field(data, "name", required=True, max_length=120)
        raw_fields = data.get("fields")
        if not isinstance(raw_fields, list) or not 1 <= len(raw_fields) <= 30:
            raise ApiError(400, "Définissez entre 1 et 30 cellules.")
        labels = []
        for field in raw_fields:
            label = field.get("label") if isinstance(field, dict) else field
            if not isinstance(label, str) or not label.strip():
                raise ApiError(400, "Chaque cellule doit avoir un libellé.")
            label = label.strip()
            if len(label) > 80:
                raise ApiError(400, "Un libellé de cellule est trop long.")
            labels.append(label)
        fields = [
            {"key": f"field_{index}", "label": label}
            for index, label in enumerate(labels, start=1)
        ]
        try:
            cursor = connection.execute(
                "INSERT INTO count_templates (name, fields, created_at) VALUES (?, ?, ?)",
                (name, json.dumps(fields, ensure_ascii=False), utc_now()),
            )
            connection.commit()
        except sqlite3.IntegrityError as error:
            connection.rollback()
            raise ApiError(409, "Ce modèle de compteur existe déjà.") from error
        row = connection.execute(
            "SELECT * FROM count_templates WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return json_response(self.template_dict(row), status="201 Created")

    def create_count(self, connection, case_id, environ):
        self.get_case(connection, case_id)
        data = self.read_json(environ)
        template_id = data.get("template_id")
        if isinstance(template_id, bool) or not isinstance(template_id, int):
            raise ApiError(400, "Modèle de compteur invalide.")
        template = connection.execute(
            "SELECT * FROM count_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if template is None:
            raise ApiError(404, "Modèle de compteur introuvable.")
        fields = json.loads(template["fields"])
        values = data.get("values")
        if not isinstance(values, dict):
            raise ApiError(400, "Valeurs cellulaires invalides.")
        expected_keys = {field["key"] for field in fields}
        if set(values) != expected_keys:
            raise ApiError(400, "Renseignez toutes les cellules du modèle.")
        clean_values = {}
        for field in fields:
            value = values[field["key"]]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ApiError(400, "Les compteurs cellulaires doivent être numériques.")
            if not math.isfinite(value) or value < 0:
                raise ApiError(400, "Les compteurs cellulaires doivent être positifs.")
            clean_values[field["key"]] = value
        cursor = connection.execute(
            """
            INSERT INTO cell_counts (case_id, template_id, cell_values, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (case_id, template_id, json.dumps(clean_values), utc_now()),
        )
        connection.commit()
        row = connection.execute(
            """
            SELECT cc.*, ct.name AS template_name, ct.fields AS template_fields
            FROM cell_counts cc
            JOIN count_templates ct ON ct.id = cc.template_id
            WHERE cc.id = ?
            """,
            (cursor.lastrowid,),
        ).fetchone()
        return json_response(self.count_dict(row), status="201 Created")

    @staticmethod
    def count_dict(row):
        fields = json.loads(row["template_fields"])
        values = json.loads(row["cell_values"])
        return {
            "id": row["id"],
            "template_id": row["template_id"],
            "template_name": row["template_name"],
            "fields": fields,
            "values": values,
            "created_at": row["created_at"],
        }


def create_app(database_path, admin_username, admin_password, static_dir):
    return Application(database_path, admin_username, admin_password, static_dir)
