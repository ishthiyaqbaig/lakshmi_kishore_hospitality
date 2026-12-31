import pytest

from apps.administration.models import DocumentNumberSequence
from apps.administration.services import allocate_sequence_number


@pytest.mark.db
def test_allocator_uses_configured_prefix_and_padding(db):
    DocumentNumberSequence.objects.create(document_type="SYNTH-TEST", financial_year="2099-2100",
        prefix="DEMO", padding_length=4, current_value=41)
    first, _, value = allocate_sequence_number("SYNTH-TEST", financial_year="2099-2100")
    second, _, next_value = allocate_sequence_number("SYNTH-TEST", financial_year="2099-2100")
    assert value == 42 and next_value == 43
    assert first.endswith("0042") and second.endswith("0043")
    assert first.startswith("DEMO-") and second.startswith("DEMO-")
