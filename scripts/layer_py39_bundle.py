# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Combine the two dependency zips into one, as Python 3.9 Maya sees them, for the smoke test.

The plug-in searches deps-py3.9 before the shared bundle, so a top-level entry in the
3.9 zip hides the entry of the same name in the shared zip.
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path


def _top_level(name: str) -> str:
    return name.split("/", 1)[0]


def layer(root_zip: Path, py39_zip: Path, output_zip: Path) -> None:
    with zipfile.ZipFile(root_zip) as root, zipfile.ZipFile(py39_zip) as py39:
        hidden = {_top_level(name) for name in py39.namelist()}
        with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED) as output:
            for name in py39.namelist():
                output.writestr(py39.getinfo(name), py39.read(name))
            for name in root.namelist():
                if _top_level(name) not in hidden:
                    output.writestr(root.getinfo(name), root.read(name))


if __name__ == "__main__":
    bundle = Path("dependency_bundle")
    layer(
        bundle / "deadline_cloud_for_maya_submitter-deps.zip",
        bundle / "deadline_cloud_for_maya_submitter-deps-py3.9.zip",
        Path(sys.argv[1]) if len(sys.argv) > 1 else Path("py39_layered_bundle.zip"),
    )
