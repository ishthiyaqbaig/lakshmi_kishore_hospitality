import pytest

from apps.beds.models import BedType, RoomType, Ward
from apps.beds.tests import _setup_bed_env


@pytest.mark.django_db
def test_inactive_ward_rejects_new_rooms_and_beds():
    env = _setup_bed_env()
    Ward.objects.filter(id=env["ward_gen"].id).update(is_active=False)
    room = env["admin_client"].post("/api/v1/beds/rooms/", {
        "ward_id": str(env["ward_gen"].id), "room_number": "SYNTH-NEW",
        "room_type": RoomType.ICU_BAY, "bed_capacity": 1,
    }, format="json")
    assert room.status_code == 409
    bed = env["admin_client"].post("/api/v1/beds/", {
        "room_id": str(env["room_gen"].id), "bed_code": "SYNTH-NEW",
        "bed_label": "Synthetic bed", "bed_type": BedType.ICU_VENTILATOR,
    }, format="json")
    assert bed.status_code == 409
    assert bed.json()["error"]["code"] == "INACTIVE_ROOM_OR_WARD"
