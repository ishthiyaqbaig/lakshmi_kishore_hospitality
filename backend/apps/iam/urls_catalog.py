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
