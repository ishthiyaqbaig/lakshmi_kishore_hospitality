"""Public-only PDF uploads. Never accepts references to private document storage."""
import io

from pypdf import PdfReader, PdfWriter
from pypdf.generic import IndirectObject, DictionaryObject, ArrayObject
from rest_framework import serializers

MAX_BYTES = 5 * 1024 * 1024
BLOCKED = {"/JavaScript", "/JS", "/OpenAction", "/AA", "/A", "/Launch", "/EmbeddedFiles",
           "/EmbeddedFile", "/Filespec", "/AcroForm", "/XFA", "/RichMedia", "/SubmitForm",
           "/GoToR", "/URI", "/Annots", "/Collection", "/Rendition", "/Movie", "/Sound"}


def clean_public_pdf(upload):
    if upload.size > MAX_BYTES:
        raise serializers.ValidationError("PDF must be at most 5 MB.")
    raw = upload.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not raw.startswith(b"%PDF-"):
        raise serializers.ValidationError("Upload a valid PDF.")
    try:
        reader = PdfReader(io.BytesIO(raw), strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 100:
            raise ValueError("Unsupported PDF")
        seen = set()
        count = 0
        def inspect(obj, depth=0):
            nonlocal count
            if depth > 80:
                raise ValueError("PDF nesting")
            if isinstance(obj, IndirectObject):
                ref = (obj.idnum, obj.generation)
                if ref in seen:
                    return
                seen.add(ref)
                obj = obj.get_object()
            count += 1
            if count > 100000:
                raise ValueError("PDF complexity")
            if isinstance(obj, DictionaryObject):
                if BLOCKED.intersection(str(k) for k in obj):
                    raise ValueError("Active PDF content")
                for value in obj.values():
                    inspect(value, depth + 1)
            elif isinstance(obj, ArrayObject):
                for value in obj:
                    inspect(value, depth + 1)
        inspect(reader.trailer["/Root"])
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        writer.add_metadata({"/Producer": "NextCare"})
        out = io.BytesIO()
        writer.write(out)
        if out.tell() > MAX_BYTES:
            raise ValueError("PDF size")
        return out.getvalue()
    except Exception as exc:
        raise serializers.ValidationError("PDF must be an unencrypted, static document without actions, links, forms or attachments.") from exc
