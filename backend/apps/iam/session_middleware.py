class SessionDeadlineMiddleware:
    """Expose the authenticated session's server-calculated deadline to the UI."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        deadline = getattr(request, "_nc_session_deadline", None)
        if deadline is not None and response.status_code < 400:
            response["X-NextCare-Session-Deadline"] = deadline.isoformat()
        return response
