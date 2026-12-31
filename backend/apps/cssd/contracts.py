"""Read-only contracts consumed by other clinical modules."""

from datetime import datetime, time, timedelta

from django.utils import timezone

from .models import (
    AssemblyStatus,
    CycleStatus,
    IndicatorResult,
    SterileDistribution,
    SterilizationBatch,
)


def validate_sterile_batch_for_ot(
    *, hospital_id, batch_number: str, instrument_pack_code: str, at=None
) -> dict:
    """Verify released CSSD evidence and hospital delivery for a specific OT pack."""
    now = at or timezone.now()
    batch = (
        SterilizationBatch.objects.select_related("equipment")
        .filter(batch_code=batch_number.strip())
        .first()
    )
    if batch is None:
        return {"status": "failed", "details": {"reason": "BATCH_NOT_FOUND"}}

    package = batch.packages.filter(package_code=instrument_pack_code.strip()).first()
    if package is None:
        return {"status": "failed", "details": {"reason": "PACK_NOT_IN_BATCH"}}

    distribution = SterileDistribution.objects.filter(
        batch=batch,
        package=package,
        destination_department__hospital_id=hospital_id,
        acknowledged_at__isnull=False,
    ).first()
    if distribution is None:
        return {"status": "failed", "details": {"reason": "HOSPITAL_DELIVERY_NOT_ACKNOWLEDGED"}}

    if batch.cycle_status == CycleStatus.RECALLED or package.assembly_status == AssemblyStatus.RECALLED:
        return {"status": "recalled", "details": {"reason": "BATCH_RECALLED"}}
    if (
        batch.cycle_status != CycleStatus.RELEASED
        or batch.released_by_id is None
        or batch.released_at is None
        or batch.completed_at is None
        or not (
            batch.physical_params_ok
            and batch.chemical_indicator_result == IndicatorResult.PASS
            and batch.biological_indicator_result
            in {IndicatorResult.PASS, IndicatorResult.NOT_REQUIRED}
            and package.assembly_status in {AssemblyStatus.STERILE_STORED, AssemblyStatus.ISSUED}
        )
    ):
        if package.assembly_status == AssemblyStatus.EXPIRED:
            return {
                "status": "expired",
                "sterilized_at": batch.completed_at,
                "details": {"reason": "PACK_EXPIRED"},
            }
        return {
            "status": "failed",
            "details": {"reason": "STERILIZATION_RELEASE_NOT_VERIFIED"},
        }

    expires_at = None
    if package.expiry_date:
        expires_at = timezone.make_aware(
            datetime.combine(package.expiry_date + timedelta(days=1), time.min),
            timezone.get_current_timezone(),
        ) - timedelta(microseconds=1)
        if expires_at <= now:
            return {
                "status": "expired",
                "sterilized_at": batch.completed_at,
                "expires_at": expires_at,
                "details": {"reason": "PACK_EXPIRED"},
            }
    else:
        return {
            "status": "failed",
            "details": {"reason": "PACK_EXPIRY_NOT_RECORDED"},
        }

    return {
        "status": "verified",
        "sterilized_at": batch.completed_at,
        "expires_at": expires_at,
        "details": {
            "batch_code": batch.batch_code,
            "package_code": package.package_code,
            "distribution_id": str(distribution.id),
        },
    }
