"""The mobile API's OpenAPI schema and Swagger docs must render."""

from django.test import TestCase


class MobileApiDocsTestCase(TestCase):
    """Docs, schema and health endpoints respond."""

    def test_openapi_json_renders(self):
        """The OpenAPI schema renders and lists the API paths."""
        response = self.client.get("/api/mobile/openapi.json")
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        self.assertIn("/api/mobile/health", schema["paths"])

    def test_swagger_docs_render(self):
        """The Swagger UI page renders and points at the schema."""
        response = self.client.get("/api/mobile/docs")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "/api/mobile/openapi.json")

    def test_health(self):
        """The health check responds."""
        response = self.client.get("/api/mobile/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
