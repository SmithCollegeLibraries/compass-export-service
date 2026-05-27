from __future__ import annotations

import tarfile
from pathlib import Path
from typing import Iterable


def create_tarball(tarball_path: Path, download_dir: Path, extra_files: Iterable[Path] = ()) -> Path:
    tarball_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tarball_path, "w:gz") as handle:
        if download_dir.exists():
            for path in sorted(download_dir.rglob("*")):
                if path.is_file():
                    handle.add(path, arcname=download_dir.name + "/" + str(path.relative_to(download_dir)))
        for path in extra_files:
            if path.exists():
                handle.add(path, arcname=path.name)
    return tarball_path