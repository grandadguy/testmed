import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from testmed.web import create_app


class WsgiClient:
    def __init__(self, application):
        self.application = application
        self.cookie = None

    def request(self, method, target, payload=None):
        parsed = urlsplit(target)
        if payload is None:
            body = b""
        else:
            body = json.dumps(payload).encode("utf-8")
        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": parsed.path,
            "QUERY_STRING": parsed.query,
            "CONTENT_LENGTH": str(len(body)),
            "CONTENT_TYPE": "application/json",
            "SERVER_NAME": "testserver",
            "SERVER_PORT": "80",
            "SERVER_PROTOCOL": "HTTP/1.1",
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(body),
            "wsgi.errors": io.StringIO(),
            "wsgi.multithread": False,
            "wsgi.multiprocess": False,
            "wsgi.run_once": False,
        }
        if self.cookie:
            environ["HTTP_COOKIE"] = self.cookie
        captured = {}

        def start_response(status, headers):
            captured["status"] = status
            captured["headers"] = headers

        response_body = b"".join(self.application(environ, start_response))
        for key, value in captured["headers"]:
            if key.lower() == "set-cookie":
                cookie_pair = value.split(";", 1)[0]
                self.cookie = None if cookie_pair == "session=" else cookie_pair
        content_type = next(
            (
                value
                for key, value in captured["headers"]
                if key.lower() == "content-type"
            ),
            "",
        )
        is_json = "application/json" in content_type
        return {
            "status": int(captured["status"].split()[0]),
            "headers": captured["headers"],
            "body": response_body,
            "json": json.loads(response_body) if response_body and is_json else None,
        }

    def login(self):
        return self.request(
            "POST",
            "/api/login",
            {"username": "admin", "password": "test-password"},
        )


class ApplicationTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_directory.name) / "test.db"
        static_dir = Path(__file__).resolve().parents[1] / "static"
        application = create_app(
            database_path=database_path,
            admin_username="admin",
            admin_password="test-password",
            static_dir=static_dir,
        )
        self.client = WsgiClient(application)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def create_case(self, lame_number="L-001"):
        response = self.client.request(
            "POST",
            "/api/cases",
            {
                "lame_number": lame_number,
                "patient_reference": "PAT-042",
                "clinical_context": "Anémie à investiguer",
                "diagnosis": "Hypothèse à confirmer",
                "notes": "Frottis physique archivé",
            },
        )
        self.assertEqual(response["status"], 201)
        return response["json"]

    def test_admin_can_manage_case_images_and_counts(self):
        unauthorized = self.client.request("GET", "/api/cases")
        self.assertEqual(unauthorized["status"], 401)
        self.assertEqual(self.client.login()["status"], 200)
        self.assertEqual(self.client.request("GET", "/api/me")["status"], 200)

        case = self.create_case("  L-001  ")
        self.assertEqual(case["lame_number"], "L-001")
        duplicate = self.client.request(
            "POST", "/api/cases", {"lame_number": "l-001"}
        )
        self.assertEqual(duplicate["status"], 409)

        updated = self.client.request(
            "PATCH", f"/api/cases/{case['id']}", {"diagnosis": "Diagnostic confirmé"}
        )
        self.assertEqual(updated["status"], 200)
        self.assertEqual(updated["json"]["diagnosis"], "Diagnostic confirmé")

        png_data = base64.b64encode(b"\x89PNG\r\n\x1a\ntest-image").decode("ascii")
        image = self.client.request(
            "POST",
            f"/api/cases/{case['id']}/images",
            {
                "title": "Scattergramme WBC",
                "content_type": "image/png",
                "data_base64": png_data,
            },
        )
        self.assertEqual(image["status"], 201)
        served_image = self.client.request("GET", f"/api/images/{image['json']['id']}")
        self.assertEqual(served_image["status"], 200)
        self.assertTrue(served_image["body"].startswith(b"\x89PNG"))

        templates = self.client.request("GET", "/api/count-templates")
        self.assertEqual(templates["status"], 200)
        self.assertEqual(templates["json"][0]["name"], "Formule leucocytaire")
        template = self.client.request(
            "POST",
            "/api/count-templates",
            {"name": "Comptage personnalisé", "fields": ["Blastes", "Lymphocytes"]},
        )
        self.assertEqual(template["status"], 201)
        count = self.client.request(
            "POST",
            f"/api/cases/{case['id']}/counts",
            {
                "template_id": template["json"]["id"],
                "values": {"field_1": 10, "field_2": 20},
            },
        )
        self.assertEqual(count["status"], 201)
        invalid_count = self.client.request(
            "POST",
            f"/api/cases/{case['id']}/counts",
            {
                "template_id": template["json"]["id"],
                "values": {"field_1": -1, "field_2": 20},
            },
        )
        self.assertEqual(invalid_count["status"], 400)

        detail = self.client.request("GET", f"/api/cases/{case['id']}")
        self.assertEqual(len(detail["json"]["images"]), 1)
        self.assertEqual(len(detail["json"]["counts"]), 1)
        self.assertEqual(
            self.client.request(
                "DELETE", f"/api/counts/{count['json']['id']}"
            )["status"],
            204,
        )
        self.assertEqual(
            self.client.request(
                "DELETE", f"/api/images/{image['json']['id']}"
            )["status"],
            204,
        )
        self.assertEqual(
            self.client.request("DELETE", f"/api/cases/{case['id']}")["status"], 204
        )
        self.assertEqual(
            self.client.request("GET", f"/api/cases/{case['id']}")["status"], 404
        )

    def test_pages_and_static_assets(self):
        root = self.client.request("GET", "/")
        self.assertEqual(root["status"], 302)
        self.assertIn(("Location", "/login"), root["headers"])
        cases_page = self.client.request("GET", "/cases")
        self.assertEqual(cases_page["status"], 302)
        login_page = self.client.request("GET", "/login")
        self.assertEqual(login_page["status"], 200)
        self.assertIn(b"Cas cliniques", login_page["body"])
        static_asset = self.client.request("GET", "/static/app.js")
        self.assertEqual(static_asset["status"], 200)
        self.assertEqual(self.client.login()["status"], 200)
        self.assertEqual(self.client.request("GET", "/cases")["status"], 200)

    def test_image_validation_and_logout(self):
        self.client.login()
        case = self.create_case()
        invalid_type = self.client.request(
            "POST",
            f"/api/cases/{case['id']}/images",
            {
                "title": "Fichier invalide",
                "content_type": "text/plain",
                "data_base64": base64.b64encode(b"text").decode("ascii"),
            },
        )
        self.assertEqual(invalid_type["status"], 400)
        invalid_base64 = self.client.request(
            "POST",
            f"/api/cases/{case['id']}/images",
            {
                "title": "Base64 invalide",
                "content_type": "image/png",
                "data_base64": "not-base64!",
            },
        )
        self.assertEqual(invalid_base64["status"], 400)
        self.assertEqual(self.client.request("POST", "/api/logout")["status"], 204)
        self.assertEqual(self.client.request("GET", "/api/cases")["status"], 401)


if __name__ == "__main__":
    unittest.main()
