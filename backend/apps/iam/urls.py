from django.urls import path

from .views import (
    CsrfBootstrapView,
    BreakGlassActivateView,
    BreakGlassActiveView,
    BreakGlassEndView,
    BreakGlassReviewView,
    DemoPatientRegistrationView,
    LoginView,
    LogoutView,
    MeView,
    PublicPortalCatalogView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    PasswordResetVerifyView,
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
    path("emergency-access/activate/", BreakGlassActivateView.as_view(), name="break-glass-activate"),
    path("emergency-access/active/", BreakGlassActiveView.as_view(), name="break-glass-active"),
    path("emergency-access/<uuid:event_id>/end/", BreakGlassEndView.as_view(), name="break-glass-end"),
    path("emergency-access/<uuid:event_id>/review/", BreakGlassReviewView.as_view(), name="break-glass-review"),
    path("password/reset/request/", PasswordResetRequestView.as_view(), name="auth-password-reset-request"),
    path("password/reset/verify/", PasswordResetVerifyView.as_view(), name="auth-password-reset-verify"),
    path("password/reset/confirm/", PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("logout/", LogoutView.as_view(), name="auth-logout"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("workspaces/", WorkspaceListView.as_view(), name="auth-workspaces"),
    path("workspaces/select/", WorkspaceSelectView.as_view(), name="auth-workspaces-select"),
]
