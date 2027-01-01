import json
import mimetypes
import os
import subprocess
import threading
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

import pytest
from django.core.wsgi import get_wsgi_application
from django.db import connection


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "kind",
    ["hr", "att", "hrms", "insurance", "quality", "management", "gov", "billing", "adjustments", "split", "replacement"],
)
def test_browser(kind, settings):
    assert os.environ.get("DJANGO_SETTINGS_MODULE") == "config.settings.test"
    assert connection.settings_dict["HOST"] == "postgres-test"
    assert connection.settings_dict["USER"] == "nextcare_test_runner"
    assert connection.settings_dict["NAME"].startswith("nextcare_test_")
    assert os.environ.get("NEXTCARE_TEST_DB_HOSTADDR") == "127.0.0.1"
    settings.ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]
    settings.CELERY_BROKER_URL = "memory://"
    if kind == "replacement":
        from apps.billing.test_governed_adjustments import (
            exercise_replacement,
            prepare_draft,
        )

        context = prepare_draft()
        invoice_number = exercise_replacement(context, settings)
        client = context[0]
    elif kind == "split":
        from apps.billing.test_governed_adjustments import exercise_split, prepare_draft

        context = prepare_draft()
        invoice_number = json.dumps(exercise_split(context, settings))
        client = context[0]
    elif kind == "adjustments":
        from apps.billing.test_governed_adjustments import (
            exercise_adjustments,
            prepare_draft,
        )

        context = prepare_draft()
        exercise_adjustments(context, settings)
        client = context[0]
        invoice_number = context[1].invoice_number
    elif kind == "billing":
        from apps.payments.tests import (
            _create_finalized_invoice,
            _login_client,
            _seed_pay_fixtures,
        )

        client = _login_client("demo.billing", _seed_pay_fixtures(), "billing")
        _, invoice, _ = _create_finalized_invoice(client, quantity="1.000")
        response = client.post(
            "/api/v1/payments/",
            {"invoice_id": invoice["id"], "amount": "500.00", "payment_method": "cash"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="local-collection-check",
        )
        assert response.status_code == 201, response.status_code
    elif kind == "hr":
        from apps.hr.tests import _create_hr_context, _login_client

        _create_hr_context()
        client = _login_client("hr.manager.test", "hrms")
    elif kind == "att":
        from apps.attendance.tests import _create_att_context, _login_client

        _create_att_context()
        client = _login_client("att.hr.test", "hrms")
    elif kind == "hrms":
        from apps.payroll.tests import _create_prl_context, _login_client

        _create_prl_context()
        client = _login_client("prl_maker")
    elif kind == "insurance":
        from apps.insurance.tests import _setup_ins_env

        client = _setup_ins_env()["ins_client"]
    elif kind == "quality":
        from apps.quality.tests import _setup_qlt_env

        client = _setup_qlt_env()["admin_client"]
    elif kind == "gov":
        from apps.government_schemes.tests import _setup_gov_env

        client = _setup_gov_env()["gov_client"]
    else:
        from apps.reporting.tests import _setup_rpt_env

        env = _setup_rpt_env()
        client = env["client_for"](env["dir_user"], env["dir_grant"])
    app = get_wsgi_application()
    root = Path("../frontend/dist").resolve()

    def serve(e, start):
        path = e["PATH_INFO"]
        if path.startswith("/api/"):
            return app(e, start)
        file = (root / path.lstrip("/")).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            file = root / "index.html"
        start(
            "200 OK",
            [
                (
                    "Content-Type",
                    mimetypes.guess_type(file.name)[0] or "application/octet-stream",
                )
            ],
        )
        return [file.read_bytes()]

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    class TestServer(WSGIServer):
        request_queue_size = 64

    with make_server(
        "127.0.0.1", 0, serve, handler_class=Quiet, server_class=TestServer
    ) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(
                ["node", "e2e/intern3-isolated.mjs"],
                cwd="../frontend",
                check=True,
                timeout=90,
                env=dict(
                    os.environ,
                    KIND=kind,
                    TEST_INVOICE=invoice_number if kind in ("adjustments", "split", "replacement") else "",
                    PORT=str(server.server_port),
                    COOKIE=json.dumps(
                        [(k, m.value) for k, m in client.cookies.items()]
                    ),
                ),
            )
        finally:
            server.shutdown()
