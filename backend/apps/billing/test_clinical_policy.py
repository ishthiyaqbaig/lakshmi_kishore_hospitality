from datetime import UTC, datetime

from .clinical import nursing_binding_valid


def test_nursing_binding_requires_documented_effective_window():
    completed = datetime(2026, 4, 1, 19, tzinfo=UTC)
    valid = {"approved": True, "approval": "Synthetic", "service": "SYN",
             "from": "2026-04-02", "until": "2026-04-02"}
    assert nursing_binding_valid(valid, completed)
    for invalid in [None, {"approved": False}, {"approval": " "}, {"service": ""},
                    {"from": ""}, {"until": "2026-04-31"}, {"until": "2026-04-01"}]:
        assert not nursing_binding_valid(None if invalid is None else valid | invalid, completed)
