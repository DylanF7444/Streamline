"""Package only source/assets and deployment instructions, never a local data root."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    root = Path(__file__).resolve().parents[1]
    output = root / "dist" / "cloud-relay"
    output.mkdir(parents=True, exist_ok=True)
    paths = [
        root / "pyproject.toml",
        root / "README.md",
        root / ".dockerignore",
        root / "docs/PERSONAL_HUB_CLOUD_RELAY.md",
        root / "docs/cloud-relay-v1.schema.json",
    ]
    paths.extend(
        root / "packaging/cloud-relay" / name
        for name in ("Dockerfile", "compose.yaml", "Caddyfile")
    )
    suffixes = {".py", ".js", ".json", ".html", ".css", ".svg", ".txt"}
    paths.extend(
        path
        for path in (root / "src/personal_hub").rglob("*")
        if path.is_file() and path.suffix in suffixes and "__pycache__" not in path.parts
    )
    archive = output / "PersonalHubRelay-source.zip"
    entries = {}
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
        for path in sorted(paths):
            if path.is_symlink():
                raise ValueError("Source bundle cannot include symlinks")
            data = path.read_bytes()
            relative = path.relative_to(root).as_posix()
            entries[relative] = hashlib.sha256(data).hexdigest()
            bundle.writestr(relative, data)
    manifest = {
        "artifact": archive.name,
        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "size_bytes": archive.stat().st_size,
        "files": entries,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Source-only relay deployment bundle: {archive}")
    print(f"SHA-256: {manifest['sha256']}")


if __name__ == "__main__":
    main()
