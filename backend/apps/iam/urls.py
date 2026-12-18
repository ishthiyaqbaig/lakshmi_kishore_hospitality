from django.urls import path

from .views import (
    CsrfBootstrapView,
    DemoPatientRegistrationView,
    LoginView,
    LogoutView,
    MeView,
    PublicPortalCatalogView,
    UnifiedLoginView,
    WorkspaceListView,
    WorkspaceSelectView,
)

urlpatterns = [
    path("csrf/", CsrfBootstrapView.as_view(), name="auth-csrf"),
    path("portals/", PublicPortalCatalogView.as_view(), name="auth-portals"),
    path("login/", LoginView.as_view(), name="auth-login"),
    path("demo-patient-registration/", DemoPatientRegistrationView.as_view(), name="auth-demo-patient-registration"),
    path("unified-login/", UnifiedLoginView.as_view(), name="auth-unified-login"),
    path("logout/", LogoutView.as_view(), name="auth-logout"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("workspaces/", WorkspaceListView.as_view(), name="auth-workspaces"),
    path("workspaces/select/", WorkspaceSelectView.as_view(), name="auth-workspaces-select"),
]
