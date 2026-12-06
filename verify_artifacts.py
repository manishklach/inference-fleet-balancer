"""Verify cross-platform checksums of frozen fleet inputs and result artifacts."""
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def checksum(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


if __name__ == "__main__":
    manifest = json.loads((ROOT / "docs/artifact-sha256.json").read_text())
    for filename, digest in manifest.items():
        if checksum(ROOT / filename) != digest:
            raise SystemExit(f"Checksum mismatch: {filename}")
    print(f"Verified {len(manifest)} artifacts")
