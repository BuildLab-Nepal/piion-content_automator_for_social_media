import json
import resource
import sys
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_PAGES = 24
MAX_EXCERPT_CHARS = 1200


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (5, 6))
    if sys.platform.startswith("linux"):
        memory_cap = 384 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory_cap, memory_cap))

    upload = sys.stdin.buffer.read(MAX_FILE_BYTES + 1)
    if len(upload) > MAX_FILE_BYTES or not upload.startswith(b"%PDF-"):
        print(json.dumps({"error": "Upload a valid PDF up to 8 MB."}))
        return

    try:
        pdf = PdfReader(BytesIO(upload))
        if pdf.is_encrypted:
            print(json.dumps({"error": "Upload an unlocked copy of this PDF."}))
            return
        if len(pdf.pages) > MAX_PAGES:
            print(json.dumps({"error": "Upload a PDF with at most 24 pages."}))
            return
        pages = []
        for index, page in enumerate(pdf.pages, start=1):
            excerpt = " ".join((page.extract_text() or "").replace("\x00", "").split())
            if excerpt:
                pages.append({"page": index, "excerpt": excerpt[:MAX_EXCERPT_CHARS]})
        print(json.dumps({"pages": pages}))
    except (PyPdfError, ValueError, OSError, RecursionError, MemoryError):
        print(json.dumps({"error": "This PDF could not be read. Try a different export."}))


if __name__ == "__main__":
    main()
