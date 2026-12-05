# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

SUPPORTED_PYTHON_VERSIONS = ["3.9", "3.10", "3.11", "3.12", "3.13"]
SUPPORTED_PLATFORMS = ["win_amd64", "manylinux2014_x86_64", "macosx_10_9_x86_64"]
# Python 3.9 needs older SDK, Click and PyYAML releases than Python 3.10+.
# Resolve its complete graph independently, including environment markers.
COMPATIBILITY_PYTHON_VERSIONS = ["3.9"]
COMPATIBILITY_DIRECTORY = "_python_compat"
# Packages with compiled extension modules, fetched once per supported Python version so the
# bundle carries a loadable artifact for each interpreter.
#
# awscrt is here because its wheels are not uniformly abi3: Python 3.9 and 3.10 get
# _awscrt.cpython-<tag>-<platform>.so while 3.11+ get _awscrt.abi3.so. Resolving it only in
# the base environment would ship whichever the build host produced, so any Maya whose
# interpreter that single artifact does not cover would fail to import awscrt and AWS
# Console sign-in would break there.
# pyyaml is here because it ships a version-specific `_yaml` extension module: resolved only
# in the base environment it lands built for a single interpreter, and pyyaml hides that by
# falling back to its pure-Python parser on the other four.
#
# Listing a package here requires the single version the base environment resolves to have
# wheels for every shared-tree Python version: _download_native_dependencies pins that
# one version and installs it per version under --only-binary=:all:. A release that drops
# (or has not yet added) a wheel for one end of the range fails the bundle build loudly at
# that pip step (check=True) -- deliberate, since the alternative is shipping a bundle that
# silently cannot serve that interpreter.
#
# The macosx_10_9_x86_64 constraint pyproject.toml documents for awscrt does not apply
# here: that tag only restricts resolution when passed explicitly via --platform (the
# adaptor build, and install_dev_submitter.py's Maya 2023 leg). This script resolves
# against the build host's full tag set, and any supported macOS host -- x86_64 or arm64,
# 10.15+ -- accepts awscrt's cp39 macosx_10_15_universal2 wheel.
NATIVE_DEPENDENCIES = ["xxhash", "psutil", "awscrt", "pyyaml"]


def _get_project_dict() -> dict[str, Any]:
    if sys.version_info < (3, 11):
        with TemporaryDirectory() as toml_env:
            toml_install_pip_args = ["pip", "install", "--target", toml_env, "toml"]
            subprocess.run(toml_install_pip_args, check=True)
            sys.path.insert(0, toml_env)
            import toml
        mode = "r"
    else:
        import tomllib as toml

        mode = "rb"

    with open("pyproject.toml", mode) as pyproject_toml:
        return toml.load(pyproject_toml)


def _get_dependencies(pyproject_dict: dict[str, Any]) -> list[str]:
    if "project" not in pyproject_dict:
        raise Exception("pyproject.toml is missing project section")
    if "dependencies" not in pyproject_dict["project"]:
        raise Exception("pyproject.toml is missing dependencies section")

    dependencies = pyproject_dict["project"]["dependencies"]
    deps_noopenjd = filter(lambda dep: not dep.startswith("openjd"), dependencies)
    return list(map(lambda dep: dep.replace(" ", ""), deps_noopenjd))


def _canonical_name(name: str) -> str:
    """PEP 503 name normalization: case-insensitive, [-_.] runs equivalent to '-'.

    Vendored (two lines of packaging.utils.canonicalize_name) because this script
    runs under a bare python3 at bundle-build time, where packaging is not a given.
    """
    return re.sub(r"[-_.]+", "-", name).lower()


_PIP_LIST_LINE_REGEX = re.compile(r"^(\S+)\s+(\S+)\s*$")


def _get_package_version(package: str, install_path: Path) -> str:
    # Compared canonically because `pip list` prints the distribution's own spelling
    # of the whole name, not just its capitalization: `pyyaml` is reported as
    # `PyYAML`, and a `ruamel-yaml` entry would be reported as `ruamel.yaml`.
    # Whole-field comparison also keeps a prefix sibling like `pyyaml-env-tag`
    # from matching.
    wanted = _canonical_name(package)
    pip_args = ["pip", "list", "--path", str(install_path)]
    output = subprocess.run(pip_args, check=True, capture_output=True).stdout.decode("utf-8")
    for line in output.split("\n"):
        match = _PIP_LIST_LINE_REGEX.match(line)
        if match and _canonical_name(match.group(1)) == wanted:
            return match.group(2)
    raise Exception(f"Could not find version for package {package}")


def _add_console_extra(requirement: str) -> str:
    """Add deadline's `console` extra to a requirement string, preserving its specifier.

    Tolerates whitespace around the name so callers can pass pyproject.toml's
    spacing ("deadline >= 0.60.4") verbatim; the specifier -- environment marker
    included -- is carried over byte-for-byte. Anything not named deadline is
    returned untouched.
    """
    match = re.fullmatch(
        r"\s*(?P<name>[A-Za-z0-9._-]+)(?:\s*\[(?P<extras>[^\]]*)\])?(?P<spec>.*)", requirement
    )
    if not match:
        # Not a requirement at all (a multi-line string, leading junk) rather than
        # "not deadline". Returning it untouched here would fail open: pip exits 0
        # and the bundle ships without console sign-in support.
        raise ValueError(f"Cannot parse a requirement: {requirement!r}")
    if match.group("name").lower() != "deadline":
        return requirement
    # Stripped while splitting: "gui, console" must not slip past the dedupe as " console".
    extras = [extra.strip() for extra in (match.group("extras") or "").split(",") if extra.strip()]
    if "console" not in extras:
        extras.append("console")
    return f"{match.group('name')}[{','.join(extras)}]{match.group('spec')}"


def _install_dependencies(destination: Path, dependencies: list[str], python_version: str) -> None:
    """Resolve wheel compatibility AND dependency markers for the target Python.

    pip's --python-version only changes wheel/Requires-Python checks; its
    environment markers still describe the build host. uv evaluates both for the
    target, so a Python 3.13 builder cannot select Python 3.10-only SDKs for 3.9.
    """
    env = dict(os.environ)
    # CodeBuild configures its authenticated CodeArtifact index through pip.
    # uv does not read pip.conf or PIP_INDEX_URL. Carry the index through an
    # environment variable so it is preserved without appearing in command args.
    if not env.get("UV_DEFAULT_INDEX") and not env.get("UV_INDEX_URL"):
        index = env.get("PIP_INDEX_URL")
        if not index:
            configured = subprocess.run(
                ["pip", "config", "get", "global.index-url"],
                capture_output=True,
                text=True,
                check=False,
            )
            if configured.returncode == 0:
                index = configured.stdout.strip()
        if index:
            env["UV_DEFAULT_INDEX"] = index
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--target",
            str(destination),
            "--python-version",
            python_version,
            "--only-binary=:all:",
            *[_add_console_extra(dependency) for dependency in dependencies],
        ],
        check=True,
        env=env,
    )
    # uv creates this writable coordination file for --target installs. It is
    # build state, not a runtime dependency, and must not enter the installer.
    (destination / ".lock").unlink(missing_ok=True)


def _build_base_environment(working_directory: Path, dependencies: list[str]) -> Path:
    base_env_path = working_directory / "base_env"
    # The bundle is the submitter, which needs AWS Console sign-in. The console extra is
    # requested here rather than declared in project.dependencies, because those are also
    # resolved into the adaptor package by scripts/create_adaptor_packaging_artifact.sh,
    # where a compiled awscrt wheel is both unusable and unavailable for one of the
    # platform tags that build targets (see pyproject.toml).
    #
    # Requesting the extra rather than installing awscrt directly means the bundle tracks
    # whatever the extra actually requires -- notably a botocore floor, since the console
    # login provider lives in botocore, not in deadline -- and takes awscrt from the exact
    # version botocore's crt extra pins, rather than resolving it independently and drifting.
    shared_versions = [
        version
        for version in SUPPORTED_PYTHON_VERSIONS
        if version not in COMPATIBILITY_PYTHON_VERSIONS
    ]
    _install_dependencies(
        base_env_path, dependencies, min(shared_versions, key=_python_version_key)
    )
    return base_env_path


def _python_version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _download_native_dependencies(
    working_directory: Path, base_env: Path, versions: list[str] | None = None
) -> list[Path]:
    versioned_native_dependencies = [
        f"{package_name}=={_get_package_version(package_name, base_env)}"
        for package_name in NATIVE_DEPENDENCIES
    ]
    native_dependency_paths = []
    # Ascending order is load-bearing: _copy_native_to_base_env resolves a filename
    # collision in favour of the tree it sees first. Sorted numerically, not as strings:
    # this list includes "3.9", which a plain string sort would place after "3.10".
    for version in sorted(
        SUPPORTED_PYTHON_VERSIONS if versions is None else versions, key=_python_version_key
    ):
        native_dependency_path = working_directory / "native" / f"{version.replace('.', '_')}"
        native_dependency_paths.append(native_dependency_path)
        native_dependency_path.mkdir(parents=True)
        native_dependency_pip_args = [
            "pip",
            "install",
            "--target",
            str(native_dependency_path),
            "--python-version",
            version,
            "--only-binary=:all:",
            # These trees exist only for their compiled artifacts, and they overwrite the
            # base environment during the merge. Without --no-deps each tree would carry the
            # packages' full transitive closures, resolved independently of the base
            # environment's, and clobber whatever it had resolved for anything they share.
            # Today none of NATIVE_DEPENDENCIES has runtime dependencies, but that is a
            # property of the current graph, not of this code.
            "--no-deps",
            *versioned_native_dependencies,
        ]
        subprocess.run(native_dependency_pip_args, check=True)
    return native_dependency_paths


def _copy_native_to_base_env(base_env: Path, native_dependency_paths: list[Path]) -> None:
    """Flatten the per-version native trees into the bundle, lowest version first.

    ``native_dependency_paths`` is ordered by ascending Python version and the first tree
    to supply a path wins, overwriting the base environment. The base environment resolved
    these packages for whatever interpreter the build host happens to run, which need not
    be a version the bundle targets, so it must not decide which artifact ships.

    Which artifacts survive follows from how the wheels name their extension modules, so no
    rule is needed per package. A version-specific name is unique per version and so cannot
    collide: ``xxhash`` ships one wheel per version and every interpreter keeps its own
    ``_xxhash.cpython-<tag>-<platform>.so``, and ``pyyaml`` is the same case, one wheel per
    version installing ``yaml/_yaml.cpython-<tag>-<platform>.so``. An abi3 name is the same
    for every version and so collides, and there the two cases differ. ``psutil`` publishes
    a single abi3 wheel that serves all of them, so every tree holds identical bytes and the
    collision is a no-op. ``awscrt`` publishes version-specific wheels for Python 3.9 and
    3.10 and a separate abi3 wheel per Python from 3.11, each abi3 wheel installing
    ``_awscrt.abi3.so``, so those copies differ and only one can ship; abi3 is forward
    compatible, which makes the one built for the lowest supported Python the only copy
    that loads on all of them, and taking the first tree is what keeps it.
    """
    copied: set[Path] = set()
    for native_dependency_path in native_dependency_paths:
        for file in native_dependency_path.rglob("*"):
            if file.is_file():
                relative = file.relative_to(native_dependency_path)
                if relative in copied:
                    continue
                in_base_env = base_env / relative
                in_base_env.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(str(file), str(in_base_env))
                copied.add(relative)


def _get_zip_path(working_directory: Path, project_dict: dict[str, Any]) -> Path:
    if "project" not in project_dict:
        raise Exception("pyproject.toml is missing project section")
    if "name" not in project_dict["project"]:
        raise Exception("pyproject.toml is missing name section")
    transformed_project_name = (
        f"{project_dict['project']['name'].replace('-', '_')}_submitter-deps.zip"
    )
    return working_directory / transformed_project_name


def _zip_bundle(base_env: Path, zip_path: Path) -> None:
    shutil.make_archive(str(zip_path.with_suffix("")), "zip", str(base_env))


def _copy_zip_to_destination(zip_path: Path) -> Path:
    dependency_bundle_dir = Path.cwd() / "dependency_bundle"
    dependency_bundle_dir.mkdir(exist_ok=True)
    zip_destination = dependency_bundle_dir / zip_path.name
    if zip_destination.exists():
        zip_destination.unlink()
    shutil.copy(str(zip_path), str(zip_destination))

    return zip_destination


def build_deps_bundle() -> None:
    with TemporaryDirectory() as temp:
        working_directory = Path(temp)
        project_dict = _get_project_dict()
        dependencies = _get_dependencies(project_dict)
        base_env = _build_base_environment(working_directory, dependencies)
        shared_versions = [
            version
            for version in SUPPORTED_PYTHON_VERSIONS
            if version not in COMPATIBILITY_PYTHON_VERSIONS
        ]
        native_dependency_paths = _download_native_dependencies(
            working_directory, base_env, shared_versions
        )
        _copy_native_to_base_env(base_env, native_dependency_paths)
        for version in COMPATIBILITY_PYTHON_VERSIONS:
            _install_dependencies(
                base_env / COMPATIBILITY_DIRECTORY / version.replace(".", "_"),
                dependencies,
                version,
            )
        zip_path = _get_zip_path(working_directory, project_dict)
        _zip_bundle(base_env, zip_path)
        print(list(working_directory.glob("*")))
        _copy_zip_to_destination(zip_path)


if __name__ == "__main__":
    build_deps_bundle()
