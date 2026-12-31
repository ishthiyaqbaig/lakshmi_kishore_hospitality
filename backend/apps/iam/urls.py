from django.urls import path

from .contact_views import RecoveryContactVerifyView, RecoveryContactView
from .mfa_views import (
    MfaDeviceView,
    MfaLoginView,
    MfaRecoveryCodesView,
    MfaVerifyEnrollmentView,
)
from .password_change import PasswordChangeView
from .role_policy import RoleDashboardCatalogView, RolePolicyView
from .views import (
    CsrfBootstrapView,
    DemoPatientRegistrationView,
    LoginView,
    LogoutView,
    MeView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    PasswordResetVerifyView,
    PatientEnrollmentCompleteView,
    PatientEnrollmentOtpRequestView,
    PatientEnrollmentOtpResendView,
    PatientEnrollmentOtpVerifyView,
    PatientEnrollmentStatusView,
    PatientPortalActivationView,
    PublicPortalCatalogView,
    UnifiedLoginView,
    WorkspaceListView,
    WorkspaceSelectView,
)

urlpatterns = [
    path("password/change/", PasswordChangeView.as_view(), name="auth-password-change"),
    path("role-dashboards/", RoleDashboardCatalogView.as_view(), name="iam-role-dashboards"),
    path("role-policy/", RolePolicyView.as_view(), name="iam-role-policy"),
    path("recovery/contact/", RecoveryContactView.as_view(), name="recovery-contact"),
    path("recovery/contact/verify/", RecoveryContactVerifyView.as_view(), name="recovery-contact-verify"),
    path("mfa/login/", MfaLoginView.as_view(), name="mfa-login"),
    path("mfa/device/", MfaDeviceView.as_view(), name="mfa-device"),
    path("mfa/enrollment/verify/", MfaVerifyEnrollmentView.as_view(), name="mfa-verify"),
    path("mfa/recovery-codes/", MfaRecoveryCodesView.as_view(), name="mfa-recovery-codes"),
    path("csrf/", CsrfBootstrapView.as_view(), name="auth-csrf"),
    path("portals/", PublicPortalCatalogView.as_view(), name="auth-portals"),
    path("login/", LoginView.as_view(), name="auth-login"),
    path("demo-patient-registration/", DemoPatientRegistrationView.as_view(), name="auth-demo-patient-registration"),
    path("unified-login/", UnifiedLoginView.as_view(), name="auth-unified-login"),
    path("patient/enrollment/otp/request/", PatientEnrollmentOtpRequestView.as_view(), name="auth-patient-enrollment-otp-request"),
    path("patient/enrollment/otp/resend/", PatientEnrollmentOtpResendView.as_view(), name="auth-patient-enrollment-otp-resend"),
    path("patient/enrollment/otp/verify/", PatientEnrollmentOtpVerifyView.as_view(), name="auth-patient-enrollment-otp-verify"),
    path("patient/enrollment/complete/", PatientEnrollmentCompleteView.as_view(), name="auth-patient-enrollment-complete"),
    path("patient/enrollment/activate/", PatientPortalActivationView.as_view(), name="auth-patient-enrollment-activate"),
    path("password/reset/request/", PasswordResetRequestView.as_view(), name="auth-password-reset-request"),
    path("password/reset/verify/", PasswordResetVerifyView.as_view(), name="auth-password-reset-verify"),
    path("password/reset/confirm/", PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("logout/", LogoutView.as_view(), name="auth-logout"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("patient/enrollment-status/", PatientEnrollmentStatusView.as_view(), name="auth-patient-enrollment-status"),
    path("workspaces/", WorkspaceListView.as_view(), name="auth-workspaces"),
    path("workspaces/select/", WorkspaceSelectView.as_view(), name="auth-workspaces-select"),
]
