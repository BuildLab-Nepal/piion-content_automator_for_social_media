"""Run the first Social Studio workflow through the local Next.js API proxy."""

import argparse
import json
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4


def fixture_pdf():
    stream = b"BT /F1 14 Tf 60 740 Td (Students use a study plan to review progress.) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(pdf)


def request(api, route, data=None, pdf=None, *, method=None, expected_error=None):
    headers = {"Accept": "application/json"}
    body = None
    if pdf is not None:
        boundary = uuid4().hex
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        parts = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
            for name, value in data.items()
        ]
        parts.extend([
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="study-plan.pdf"\r\n'
            "Content-Type: application/pdf\r\n\r\n".encode(),
            pdf,
            f"\r\n--{boundary}--\r\n".encode(),
        ])
        body = b"".join(parts)
    elif data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode()
    if body is not None:
        url = urlsplit(api)
        headers["Origin"] = f"{url.scheme}://{url.netloc}"
    try:
        with urlopen(Request(f"{api}/{route}", data=body, headers=headers, method=method), timeout=12) as response:
            if expected_error:
                raise AssertionError(f"{route} accepted a request that should return HTTP {expected_error}")
            return json.load(response)
    except HTTPError as error:
        if error.code == expected_error:
            return None
        reason = error.read().decode(errors="replace")[:600]
        raise RuntimeError(f"{route} returned HTTP {error.code}: {reason}") from error


def activate_template(api, prefix, require_png):
    registry = request(api, prefix + "templates/")
    assert any(layout["key"] == "news-card" for layout in registry["catalog"])
    template = request(api, prefix + "templates/", {"catalog_key": "news-card"})
    template_path = prefix + f"templates/{template['id']}/"
    version = request(api, template_path + "versions/", {"format": "square", "primary_color": "#282EFE"})
    version_path = prefix + f"template-versions/{version['id']}/"
    validated = request(api, version_path + "validate/", {})
    assert validated["status"] == "validated"
    image_path = validated.get("image_url")
    if require_png:
        assert image_path and image_path.startswith("/api/"), validated
        origin = api.removesuffix("/api")
        with urlopen(origin + image_path, timeout=12) as response:
            assert response.headers.get_content_type() == "image/png"
            header = response.read(24)
        assert header.startswith(b"\x89PNG\r\n\x1a\n")
        assert [int.from_bytes(header[start:start + 4], "big") for start in (16, 20)] == [1080, 1080]
    request(api, version_path + "activate/", {})
    registry = request(api, prefix + "templates/")
    assert next(row for row in registry["templates"] if row["id"] == template["id"])["active_version_id"] == version["id"]
    return version["id"]


def run(api, *, verify_templates=False, require_png=False):
    slug = f"smoke-{uuid4().hex[:10]}"
    project = request(api, "workspaces/", {"name": "Smoke test project", "slug": slug, "timezone": "Asia/Kathmandu"})
    prefix = f"workspaces/{project['id']}/"
    template_version = activate_template(api, prefix, require_png) if verify_templates else None
    paper = request(api, prefix + "sources/", {"kind": "paper", "title": "Study plan paper"}, pdf=fixture_pdf())
    items = request(api, prefix + "items/")
    item = next(item for item in items if item["source_id"] == paper["id"])
    assert item["page"] == 1
    draft = request(api, prefix + f"items/{item['id']}/draft/", {})
    draft_route = prefix + f"drafts/{draft['id']}/"
    if verify_templates:
        assert draft["template_version_id"] == template_version
        assert draft.get("image_url") or not require_png
    due = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    destinations = ["facebook", "linkedin"]
    initial = {"revision": draft["revision"], "destinations": destinations}
    request(api, draft_route + "schedule/", {**initial, "scheduled_at": due}, expected_error=409)
    assert request(api, draft_route + "submit/", initial)["status"] == "in_review"
    returned = request(api, draft_route + "request-changes/", {"revision": draft["revision"], "reason": "Clarify the source."})
    assert returned["status"] == "changes_requested"
    edited = request(api, draft_route, {"caption": "Use a study plan to track your progress."}, method="PATCH")
    assert edited["revision"] > draft["revision"]
    current = {"revision": edited["revision"], "destinations": destinations}
    assert request(api, draft_route + "submit/", current)["status"] == "in_review"
    request(api, draft_route + "approve/", initial, expected_error=409)
    approved = request(api, draft_route + "approve/", current)
    assert approved["status"] == "approved"
    schedule = {**current, "scheduled_at": due}
    request(api, draft_route + "schedule/", schedule)
    request(api, draft_route + "schedule/", schedule)
    jobs = request(api, prefix + "deliveries/")
    assert len(jobs) == 2
    assert {job["destination"] for job in jobs} == {"facebook", "linkedin"}
    assert all(job["draft_id"] == draft["id"] and job["revision"] == approved["revision"] for job in jobs)
    assert len({job["id"] for job in jobs}) == 2
    if verify_templates:
        history = request(api, draft_route + "revisions/")
        original = next(entry for entry in history if entry["number"] == draft["revision"])
        updated = next(entry for entry in history if entry["number"] == edited["revision"])
        assert original["caption"] == draft["caption"] and updated["caption"] == edited["caption"]
        assert original["checksum"] != updated["checksum"]
        print("Passed: workspace template activation and preserved revision history.")
    print(f"Passed: {slug}, PDF provenance, change request, stale-approval rejection, and two deduplicated jobs.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:3000/api", help="Loopback API URL")
    parser.add_argument("--templates", action="store_true", help="Verify versioned templates and revision history")
    parser.add_argument("--png", action="store_true", help="Also require a real 1080 × 1080 PNG render")
    args = parser.parse_args()
    url = urlsplit(args.api)
    if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"} or url.username:
        parser.error("Use a loopback HTTP API on a disposable local development database.")
    run(args.api.rstrip("/"), verify_templates=args.templates or args.png, require_png=args.png)


if __name__ == "__main__":
    main()
