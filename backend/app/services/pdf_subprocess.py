"""Isolated child-process PDF text extraction using pypdf.

Invoked as `python -m app.services.pdf_subprocess <pdf_path> <max_pages> <memory_mb>`
so pypdf imports and parsing memory stay isolated from the FastAPI web process.
"""

import json
import re
import sys
from dataclasses import dataclass
from typing import Any

MAX_TOTAL_EXTRACTED_CHARS = 5_000_000
_MULTISPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    """Single 1-based physical PDF page text."""

    page_number: int
    text: str


@dataclass(frozen=True, slots=True)
class PdfExtractionOutput:
    """Structured extraction result returned by subprocess worker."""

    ok: bool
    page_count: int
    pages: list[ExtractedPage]
    warning: str | None = None
    failure_code: str | None = None
    permanent: bool = True


def _normalize_page_text(raw_text: str) -> str:
    cleaned = raw_text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    lines = [_MULTISPACE_RE.sub(" ", line).strip() for line in cleaned.split("\n")]
    joined = "\n".join(lines)
    joined = _MULTI_NEWLINE_RE.sub("\n\n", joined).strip()
    return joined


def extract_pdf_file(path: str, *, max_pages: int) -> dict[str, Any]:
    """Parse PDF page-by-page with strict safety bounds."""
    from pypdf import PasswordType, PdfReader
    from pypdf.errors import FileNotDecryptedError, PdfReadError

    try:
        reader = PdfReader(path, strict=False)
    except PdfReadError:
        return {
            "ok": False,
            "page_count": 0,
            "pages": [],
            "failure_code": "corrupt_pdf",
            "permanent": True,
        }
    except Exception:
        return {
            "ok": False,
            "page_count": 0,
            "pages": [],
            "failure_code": "corrupt_pdf",
            "permanent": True,
        }

    if reader.is_encrypted:
        # Owner-only / permission-restricted PDFs use an empty user open password ("").
        # Attempt empty-password decryption and reject only if a password is still required
        # or the encryption scheme cannot be decrypted cleanly.
        try:
            decrypt_status = reader.decrypt("")
        except (FileNotDecryptedError, NotImplementedError):
            return {
                "ok": False,
                "page_count": 0,
                "pages": [],
                "failure_code": "encrypted_pdf",
                "permanent": True,
            }
        except (PdfReadError, Exception):
            return {
                "ok": False,
                "page_count": 0,
                "pages": [],
                "failure_code": "corrupt_pdf",
                "permanent": True,
            }

        if decrypt_status == PasswordType.NOT_DECRYPTED:
            return {
                "ok": False,
                "page_count": 0,
                "pages": [],
                "failure_code": "encrypted_pdf",
                "permanent": True,
            }

    try:
        page_count = len(reader.pages)
    except FileNotDecryptedError:
        return {
            "ok": False,
            "page_count": 0,
            "pages": [],
            "failure_code": "encrypted_pdf",
            "permanent": True,
        }
    except Exception:
        return {
            "ok": False,
            "page_count": 0,
            "pages": [],
            "failure_code": "corrupt_pdf",
            "permanent": True,
        }

    if page_count == 0:
        return {
            "ok": False,
            "page_count": 0,
            "pages": [],
            "failure_code": "empty_pdf",
            "permanent": True,
        }

    if page_count > max_pages:
        return {
            "ok": False,
            "page_count": page_count,
            "pages": [],
            "failure_code": "page_limit_exceeded",
            "permanent": True,
        }

    pages: list[dict[str, Any]] = []
    unreadable_pages = 0
    encrypted_page_errors = 0
    total_chars = 0

    for idx, page in enumerate(reader.pages):
        page_number = idx + 1
        try:
            raw_text = page.extract_text() or ""
        except FileNotDecryptedError:
            encrypted_page_errors += 1
            unreadable_pages += 1
            continue
        except Exception:
            unreadable_pages += 1
            continue

        normalized = _normalize_page_text(raw_text)
        if not normalized:
            unreadable_pages += 1
            continue

        total_chars += len(normalized)
        if total_chars > MAX_TOTAL_EXTRACTED_CHARS:
            return {
                "ok": False,
                "page_count": page_count,
                "pages": [],
                "failure_code": "extracted_text_too_large",
                "permanent": True,
            }
        pages.append({"page_number": page_number, "text": normalized})

    if not pages:
        failure_code = (
            "encrypted_pdf"
            if encrypted_page_errors == page_count
            else "scanned_or_empty_pdf"
        )
        return {
            "ok": False,
            "page_count": page_count,
            "pages": [],
            "failure_code": failure_code,
            "permanent": True,
        }

    warning: str | None = None
    if unreadable_pages > 0:
        warning = (
            f"{unreadable_pages} of {page_count} pages had no extractable text "
            "and were skipped."
        )

    return {
        "ok": True,
        "page_count": page_count,
        "pages": pages,
        "warning": warning,
        "failure_code": None,
        "permanent": False,
    }


def _apply_memory_limit(memory_mb: int) -> None:
    """Apply soft address-space cap on POSIX systems where resource.RLIMIT_AS exists."""
    try:
        import resource

        rlimit_as = getattr(resource, "RLIMIT_AS", None)
        setrlimit = getattr(resource, "setrlimit", None)
        if rlimit_as is not None and setrlimit is not None:
            limit_bytes = memory_mb * 1024 * 1024
            setrlimit(rlimit_as, (limit_bytes, limit_bytes))
    except (ImportError, OSError, ValueError):
        pass


def main(argv: list[str]) -> int:
    if len(argv) < 4:
        print(json.dumps({"ok": False, "failure_code": "invalid_worker_args", "permanent": True}))
        return 2

    pdf_path = argv[1]
    max_pages = int(argv[2])
    memory_mb = int(argv[3])
    _apply_memory_limit(memory_mb)
    result = extract_pdf_file(pdf_path, max_pages=max_pages)
    sys.stdout.write(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
