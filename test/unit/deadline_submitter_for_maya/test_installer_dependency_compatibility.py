# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Regression checks for the builder Python leaking into shipped dependencies."""

import ast
import importlib.util
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

from .test_deps_bundle_native_merge import deps_bundle


def test_shared_graph_targets_oldest_shared_python(monkeypatch, tmp_path):
    install = Mock()
    monkeypatch.setattr(deps_bundle, "_install_dependencies", install)
    monkeypatch.setattr(deps_bundle, "SUPPORTED_PYTHON_VERSIONS", ["3.13", "3.9", "3.11", "3.10"])

    result = deps_bundle._build_base_environment(tmp_path, ["deadline>=0.61.0,<0.62"])

    install.assert_called_once_with(result, ["deadline>=0.61.0,<0.62"], "3.10")


def test_target_resolution_includes_markers_and_console_extra(monkeypatch, tmp_path):
    monkeypatch.setenv("UV_DEFAULT_INDEX", "https://packages.example/simple")
    run = Mock()
    monkeypatch.setattr(deps_bundle, "subprocess", SimpleNamespace(run=run))

    deps_bundle._install_dependencies(tmp_path, ["deadline>=0.61.0,<0.62"], "3.9")

    command = run.call_args.args[0]
    # pip --python-version leaves markers tied to the builder interpreter.
    assert command[:3] == ["uv", "pip", "install"]
    assert command[command.index("--python-version") + 1] == "3.9"
    assert "--only-binary=:all:" in command
    assert "deadline[console]>=0.61.0,<0.62" in command
    assert run.call_args.kwargs["check"] is True


def test_resolution_preserves_pip_index_without_putting_it_in_arguments(monkeypatch, tmp_path):
    monkeypatch.delenv("UV_DEFAULT_INDEX", raising=False)
    monkeypatch.delenv("UV_INDEX_URL", raising=False)
    index = "https://build-user:example-token@packages.example/simple"
    monkeypatch.setenv("PIP_INDEX_URL", index)
    run = Mock()
    monkeypatch.setattr(deps_bundle, "subprocess", SimpleNamespace(run=run))

    deps_bundle._install_dependencies(tmp_path, ["deadline>=0.61.0,<0.62"], "3.9")

    assert run.call_args.kwargs["env"]["UV_DEFAULT_INDEX"] == index
    assert index not in repr(run.call_args.args)


def test_resolution_preserves_codeartifact_pip_configuration(monkeypatch, tmp_path):
    for variable in ("UV_DEFAULT_INDEX", "UV_INDEX_URL", "PIP_INDEX_URL"):
        monkeypatch.delenv(variable, raising=False)
    index = "https://build-user:example-token@packages.example/simple"
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout=index + "\n"))
    monkeypatch.setattr(deps_bundle, "subprocess", SimpleNamespace(run=run))

    deps_bundle._install_dependencies(tmp_path, ["deadline>=0.61.0,<0.62"], "3.9")

    assert run.call_args_list[0].args[0] == ["pip", "config", "get", "global.index-url"]
    assert run.call_args.kwargs["env"]["UV_DEFAULT_INDEX"] == index


def test_resolution_removes_uv_target_lock_from_the_shipped_tree(monkeypatch, tmp_path):
    monkeypatch.setenv("UV_DEFAULT_INDEX", "https://packages.example/simple")
    lock = tmp_path / ".lock"

    def install(*args, **kwargs):
        lock.write_text("")
        lock.chmod(0o666)

    monkeypatch.setattr(deps_bundle, "subprocess", SimpleNamespace(run=install))

    deps_bundle._install_dependencies(tmp_path, ["deadline>=0.61.0,<0.62"], "3.9")

    assert not lock.exists()


@pytest.mark.parametrize(
    "minor,has_compatibility,expected",
    [(9, True, True), (10, False, False), (13, False, False), (9, False, False)],
)
def test_plugin_selects_compatibility_tree_without_changing_dev_installs(
    tmp_path, minor, has_compatibility, expected
):
    source = (
        Path(__file__).parents[3] / "maya_submitter_plugin" / "plug-ins" / "DeadlineCloudForMaya.py"
    )
    # Compile the real helper without importing Maya's unavailable application API.
    function = next(
        node
        for node in ast.parse(source.read_text()).body
        if isinstance(node, ast.FunctionDef) and node.name == "_configure_bundled_dependencies"
    )
    script = tmp_path / "plug-ins/DeadlineCloudForMaya.py"
    compatibility = tmp_path / "scripts/_python_compat" / f"3_{minor}"
    if has_compatibility:
        compatibility.mkdir(parents=True)
    interpreter = SimpleNamespace(
        path=["existing path"], version_info=SimpleNamespace(major=3, minor=minor)
    )
    namespace: dict[str, Any] = {"Path": Path, "sys": interpreter, "__file__": str(script)}
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)

    namespace["_configure_bundled_dependencies"]()
    namespace["_configure_bundled_dependencies"]()

    assert interpreter.path == (
        [str(compatibility), "existing path"] if expected else ["existing path"]
    )


@pytest.mark.parametrize(
    "creator,mode,rejected",
    [
        (0, 0o100666, False),
        (3, 0o100644, False),
        (3, 0o100755, False),
        (3, 0o100666, True),
        (3, 0o100664, True),
        (3, 0o100646, True),
    ],
)
def test_archive_permission_validation_respects_creator_system(tmp_path, creator, mode, rejected):
    source = Path(__file__).parents[3] / "pipeline/validate-dependency-bundle.py"
    spec = importlib.util.spec_from_file_location("validate_dependency_bundle", source)
    assert spec is not None and spec.loader is not None
    validator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)

    bundle = tmp_path / "dependencies.zip"
    entry = zipfile.ZipInfo("dependency.py")
    entry.create_system = creator
    entry.external_attr = mode << 16
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr(entry, "# dependency")

    with zipfile.ZipFile(bundle) as archive:
        if rejected:
            with pytest.raises(ValueError, match="Group/other-writable.*dependency.py"):
                validator._validate_archive_permissions(archive)
        else:
            validator._validate_archive_permissions(archive)
