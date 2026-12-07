# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Build the submitter dependency bundle, then check it in each supported Python."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.append(str(SCRIPTS))
import deps_bundle  # noqa: E402

# Run in the target interpreter with site-packages disabled, so host-installed
# dependencies cannot hide missing or incompatible files in the shipped bundle.
SMOKE_TEST = """
import importlib.metadata as metadata
import json
from pathlib import Path
import sys

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

distributions = {}
for directory in sys.argv[1:]:
    for dist in metadata.distributions(path=[directory]):
        distributions.setdefault(canonicalize_name(dist.metadata["Name"]), dist)

pending = [Requirement("deadline[console]>=0.61.0,<0.62")]
checked = set()
while pending:
    requirement = pending.pop()
    name = canonicalize_name(requirement.name)
    key = (name, tuple(sorted(requirement.extras)))
    if key in checked:
        continue
    checked.add(key)
    assert name in distributions, f"Missing dependency: {requirement}"
    dist = distributions[name]
    assert dist.version in requirement.specifier, f"{requirement}: found {dist.version}"
    supported = dist.metadata.get("Requires-Python", "")
    assert ".".join(map(str, sys.version_info[:3])) in SpecifierSet(supported), (
        f"{name} {dist.version} does not support this Python: {supported}"
    )
    for text in dist.requires or []:
        dependency = Requirement(text)
        if dependency.marker is None or any(
            dependency.marker.evaluate({"extra": extra})
            for extra in requirement.extras | {""}
        ):
            pending.append(dependency)

import boto3
import botocore.crt.auth
import click
import deadline.client
import deadline.job_attachments
import psutil
import xxhash
import yaml
from awscrt import crypto

assert yaml.__with_libyaml__, "PyYAML is missing its compiled extension"
assert yaml.load("answer: 42", Loader=yaml.CSafeLoader) == {"answer": 42}
assert psutil.Process().pid > 0
assert xxhash.xxh64(b"bundle").hexdigest()
assert crypto.Hash.sha256_new().digest()
assert "deadline" in boto3.Session().get_available_services()
print(json.dumps({
    "python": sys.version.split()[0],
    "deadline": distributions["deadline"].version,
    "boto3": boto3.__version__,
    "pyyaml": yaml.__version__,
    "dependencies_checked": len(checked),
}))
"""


def _validate_archive_permissions(archive: zipfile.ZipFile) -> None:
    # Windows stat modes do not represent Unix group/other permissions. Check
    # only entries whose creator system identifies their metadata as Unix.
    writable = [
        entry.filename
        for entry in archive.infolist()
        if entry.create_system == 3 and not entry.is_dir() and (entry.external_attr >> 16) & 0o022
    ]
    if writable:
        raise ValueError(f"Group/other-writable files in dependency archive: {writable}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--python",
        action="append",
        choices=deps_bundle.SUPPORTED_PYTHON_VERSIONS,
        help="Python minor version to check (repeatable; defaults to every supported version)",
    )
    parser.add_argument(
        "--export-compatibility-bundle",
        choices=deps_bundle.COMPATIBILITY_PYTHON_VERSIONS,
        help="Export the installed compatibility payload for the shared smoke workflow",
    )
    args = parser.parse_args()
    versions = args.python or deps_bundle.SUPPORTED_PYTHON_VERSIONS
    deps_bundle.build_deps_bundle()
    project = deps_bundle._get_project_dict()
    bundle = Path.cwd() / "dependency_bundle" / deps_bundle._get_zip_path(Path(), project).name
    with zipfile.ZipFile(bundle) as archive:
        _validate_archive_permissions(archive)
    if args.export_compatibility_bundle:
        version = args.export_compatibility_bundle.replace(".", "_")
        prefix = f"{deps_bundle.COMPATIBILITY_DIRECTORY}/{version}/"
        destination = bundle.with_name(f"{bundle.stem}-{version}.zip")
        with (
            zipfile.ZipFile(bundle) as archive,
            zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as exported,
        ):
            for entry in archive.infolist():
                if entry.filename.startswith(prefix) and not entry.is_dir():
                    exported.writestr(entry.filename[len(prefix) :], archive.read(entry))
            if not exported.namelist():
                raise ValueError(f"No compatibility payload for {version} in {bundle}")
        print(f"Exported installed compatibility payload: {destination}")
        return
    with TemporaryDirectory() as temp:
        root = Path(temp) / "bundle"
        working_directory = Path(temp) / "working"
        working_directory.mkdir()
        with zipfile.ZipFile(bundle) as archive:
            archive.extractall(root)
        for version in versions:
            interpreter = subprocess.check_output(
                ["uv", "python", "find", version], text=True
            ).strip()
            compatibility = root / deps_bundle.COMPATIBILITY_DIRECTORY / version.replace(".", "_")
            paths = ([compatibility] if compatibility.is_dir() else []) + [root]
            env = dict(os.environ)
            env["PYTHONPATH"] = os.pathsep.join(map(str, paths))
            subprocess.run(
                [interpreter, "-S", "-c", SMOKE_TEST, *map(str, paths)],
                env=env,
                cwd=working_directory,
                check=True,
            )


if __name__ == "__main__":
    main()
