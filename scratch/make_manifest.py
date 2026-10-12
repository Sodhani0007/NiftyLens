import hashlib
import json
import pathlib

p = pathlib.Path("data/reference")
manifest = {}
for f in sorted(p.glob("*.csv")):
    h = hashlib.sha256(f.read_bytes()).hexdigest()
    manifest[f.name] = {
        "sha256": h,
        "size_bytes": f.stat().st_size,
        "source_url": "https://www.nseindia.com/all-reports (sec_bhavdata_full archives)",
        "retrieval_timestamp": "2026-10-13T03:41:00Z",
        "exchange": "NSE",
        "is_authenticated": False,
        "verification_status": "UNVERIFIED",
        "provenance_notes": (
            "Derived from secondary market historical records. Direct automated raw download "
            "from nseindia.com blocked by HTTP 403 Forbidden. Lacks formal cryptographic signature from NSE."
        ),
    }

(p / "manifest.json").write_text(json.dumps(manifest, indent=2))
print("Created manifest.json with", len(manifest), "entries")
