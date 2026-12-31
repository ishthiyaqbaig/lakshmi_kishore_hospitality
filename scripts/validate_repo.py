"""Validate NextCare repository baseline artifacts and documentation links."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESIGN_BASELINE_PATH = ROOT / "frontend" / "src" / "styles" / "tokens.css"
OPENAPI_SCHEMA_PATH = ROOT / "contracts" / "openapi" / "nextcare-v1.yaml"

LINK_PATTERN = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def validate_module_register() -> list[str]:
    """Verify V4 design baseline and OpenAPI specification files exist."""
    errors: list[str] = []
    if not DESIGN_BASELINE_PATH.exists():
        errors.append(f"Missing frontend design tokens: {DESIGN_BASELINE_PATH}")
    if not OPENAPI_SCHEMA_PATH.exists():
        errors.append(f"Missing OpenAPI schema: {OPENAPI_SCHEMA_PATH}")
    return errors


def validate_markdown_links() -> list[str]:
    errors: list[str] = []
    md_files = [
        ROOT / "README.md",
    ]
    for md_path in md_files:
        if not md_path.exists():
            errors.append(f"Missing expected markdown file: {md_path.relative_to(ROOT)}")
            continue
        text = md_path.read_text(encoding="utf-8")
        for match in LINK_PATTERN.finditer(text):
            target = match.group(1).strip()
            if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target_no_anchor = target.split("#", 1)[0]
            resolved = (md_path.parent / target_no_anchor).resolve()
            if not resolved.exists():
                errors.append(
                    f"Broken link in {md_path.relative_to(ROOT)}: {target} -> {resolved}"
                )
    return errors


def main() -> int:
    errors = validate_module_register() + validate_markdown_links()
    if errors:
        print("VALIDATION FAILED:")
        for err in errors:
            print(f" - {err}")
        return 1
    print("VALIDATION PASSED: V4 design baseline, OpenAPI schema, and README links verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
