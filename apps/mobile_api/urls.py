"""URL configuration for mobile_api app.

Uses django-ninja for all API endpoints.
API documentation is automatically available at /api/mobile/docs
"""

from django.urls import path

from .api import api

# No ``app_name`` here: ``api.urls`` already carries its own namespace
# ("api-1.0.0"), and django-ninja reverses ``api-1.0.0:openapi-json`` as a
# top-level namespace when rendering /docs and /openapi.json. Wrapping it in an
# app namespace turns that into ``mobile_api:api-1.0.0`` and both pages 500
# with NoReverseMatch.

urlpatterns = [
    # django-ninja handles all routes defined in api.py
    # Includes automatic OpenAPI/Swagger documentation
    path("", api.urls),
]
