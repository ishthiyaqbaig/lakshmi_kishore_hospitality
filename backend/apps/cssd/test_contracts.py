from unittest.mock import patch

from apps.cssd.contracts import validate_sterile_batch_for_ot


def test_ot_sterile_batch_contract_fails_closed_for_unknown_batch():
    with patch("apps.cssd.contracts.SterilizationBatch.objects") as batches:
        batches.select_related.return_value.filter.return_value.first.return_value = None
        result = validate_sterile_batch_for_ot(
            hospital_id="hospital-id",
            batch_number="unknown",
            instrument_pack_code="pack-1",
        )

    assert result["status"] == "failed"
    assert result["details"]["reason"] == "BATCH_NOT_FOUND"


def test_ot_sterile_batch_contract_accepts_issued_and_blocks_recalled_pack():
    from datetime import timedelta
    from types import SimpleNamespace

    from django.utils import timezone

    now = timezone.now()
    pkg_issued = SimpleNamespace(
        package_code="pack-1",
        assembly_status="issued",
        expiry_date=now.date() + timedelta(days=5),
    )
    batch_ok = SimpleNamespace(
        batch_code="BAT-1",
        cycle_status="released",
        released_by_id="u-1",
        released_at=now - timedelta(hours=1),
        completed_at=now - timedelta(hours=2),
        physical_params_ok=True,
        chemical_indicator_result="pass",
        biological_indicator_result="pass",
        packages=SimpleNamespace(filter=lambda **kwargs: SimpleNamespace(first=lambda: pkg_issued)),
    )
    dist_ok = SimpleNamespace(id="dist-1")

    with (
        patch("apps.cssd.contracts.SterilizationBatch.objects") as batches,
        patch("apps.cssd.contracts.SterileDistribution.objects") as dists,
    ):
        batches.select_related.return_value.filter.return_value.first.return_value = batch_ok
        dists.filter.return_value.first.return_value = dist_ok
        verified = validate_sterile_batch_for_ot(
            hospital_id="hospital-id",
            batch_number="BAT-1",
            instrument_pack_code="pack-1",
            at=now,
        )
    assert verified["status"] == "verified"

    pkg_recalled = SimpleNamespace(
        package_code="pack-1",
        assembly_status="recalled",
        expiry_date=now.date() + timedelta(days=5),
    )
    batch_ok.packages = SimpleNamespace(
        filter=lambda **kwargs: SimpleNamespace(first=lambda: pkg_recalled)
    )
    with (
        patch("apps.cssd.contracts.SterilizationBatch.objects") as batches,
        patch("apps.cssd.contracts.SterileDistribution.objects") as dists,
    ):
        batches.select_related.return_value.filter.return_value.first.return_value = batch_ok
        dists.filter.return_value.first.return_value = dist_ok
        recalled = validate_sterile_batch_for_ot(
            hospital_id="hospital-id",
            batch_number="BAT-1",
            instrument_pack_code="pack-1",
            at=now,
        )
    assert recalled["status"] == "recalled"
