from django.urls import path

from .views import (
    AdminWorkspaceCatalogView,
    PermissionListView,
    RoleListView,
    UserDetailView,
    UserListView,
    UserRoleAssignmentDetailView,
    UserRoleAssignmentsView,
    BreakGlassActivateView, BreakGlassActiveView, BreakGlassEndView,
    BreakGlassPolicyActiveView, BreakGlassPolicyListView, BreakGlassPolicyDetailView,
    BreakGlassPolicySubmitView, BreakGlassPolicyApproveView, BreakGlassPolicyPublishView,
    UserSessionRevokeView,
    UserSessionsView,
    UserWorkspaceGrantDetailView,
    UserWorkspaceGrantsView,
)

urlpatterns = [
    path("roles/", RoleListView.as_view(), name="iam-roles-list"),
    path("permissions/", PermissionListView.as_view(), name="iam-permissions-list"),
    path("workspaces/", AdminWorkspaceCatalogView.as_view(), name="iam-workspaces-list"),
    path("users/", UserListView.as_view(), name="iam-users-list"),
    path("users/<uuid:user_id>/", UserDetailView.as_view(), name="iam-user-detail"),
    path("users/<uuid:user_id>/roles/", UserRoleAssignmentsView.as_view(), name="iam-user-roles"),
    path(
        "users/<uuid:user_id>/roles/<uuid:user_role_id>/",
        UserRoleAssignmentDetailView.as_view(),
        name="iam-user-role-detail",
    ),
    path("break-glass/grants/", BreakGlassActivateView.as_view(), name="break-glass-grants-create"),
    path("break-glass/grants/mine/", BreakGlassActiveView.as_view(), name="break-glass-grants-mine"),
    path("break-glass/grants/<uuid:event_id>/end/", BreakGlassEndView.as_view(), name="break-glass-grants-end"),
    path("break-glass/policies/active/", BreakGlassPolicyActiveView.as_view(), name="break-glass-policies-active"),
    path("break-glass/policies/", BreakGlassPolicyListView.as_view(), name="break-glass-policies"),
    path("break-glass/policies/<uuid:policy_id>/", BreakGlassPolicyDetailView.as_view(), name="break-glass-policy-detail"),
    path("break-glass/policies/<uuid:policy_id>/submit/", BreakGlassPolicySubmitView.as_view(), name="break-glass-policy-submit"),
    path("break-glass/policies/<uuid:policy_id>/approve/", BreakGlassPolicyApproveView.as_view(), name="break-glass-policy-approve"),
    path("break-glass/policies/<uuid:policy_id>/publish/", BreakGlassPolicyPublishView.as_view(), name="break-glass-policy-publish"),
    path(
        "users/<uuid:user_id>/roles/<uuid:user_role_id>/workspaces/",
        UserWorkspaceGrantsView.as_view(),
        name="iam-user-workspace-grants",
    ),
    path(
        "users/<uuid:user_id>/roles/<uuid:user_role_id>/workspaces/<uuid:grant_id>/",
        UserWorkspaceGrantDetailView.as_view(),
        name="iam-user-workspace-grant-detail",
    ),
    path("users/<uuid:user_id>/sessions/", UserSessionsView.as_view(), name="iam-user-sessions"),
    path(
        "users/<uuid:user_id>/sessions/<uuid:session_id>/revoke/",
        UserSessionRevokeView.as_view(),
        name="iam-user-session-revoke",
    ),
]
