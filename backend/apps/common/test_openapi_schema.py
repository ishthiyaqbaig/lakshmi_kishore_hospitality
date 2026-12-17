from django.test import SimpleTestCase
from django.urls import path
from drf_spectacular.generators import SchemaGenerator

from apps.administration.views import ServiceCatalogDetailPatchView
from apps.iam.views import DemoPatientRegistrationView


class OpenApiSchemaContractTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        patterns = [
            path(
                "api/v1/admin/service-catalog/<uuid:pk>/",
                ServiceCatalogDetailPatchView.as_view(),
            ),
            path(
                "api/v1/auth/demo-patient-registration/",
                DemoPatientRegistrationView.as_view(),
            ),
        ]
        cls.schema = SchemaGenerator(patterns=patterns).get_schema(
            request=None, public=True
        )

    def test_service_catalog_detail_schema_documents_get_and_array_fields(self):
        path_schema = self.schema["paths"]["/api/v1/admin/service-catalog/{id}/"]
        self.assertIn("200", path_schema["get"]["responses"])

        properties = self.schema["components"]["schemas"]["ServiceCatalog"][
            "properties"
        ]
        for field in ("department_ids", "department_names"):
            self.assertEqual(properties[field]["type"], "array")
            self.assertEqual(properties[field]["items"]["type"], "string")

    def test_demo_patient_registration_schema_documents_request_and_response(self):
        operation = self.schema["paths"][
            "/api/v1/auth/demo-patient-registration/"
        ]["post"]
        request_schema = operation["requestBody"]["content"]["application/json"][
            "schema"
        ]
        request_component = request_schema["$ref"].split("/")[-1]

        self.assertEqual(
            set(self.schema["components"]["schemas"][request_component]["properties"]),
            {"otp", "full_name", "phone"},
        )
        self.assertIn("201", operation["responses"])
