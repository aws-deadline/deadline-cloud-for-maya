# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Regression checks for the builder Python leaking into shipped dependencies."""

import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from .test_deps_bundle_native_merge import deps_bundle


@pytest.mark.parametrize(
    "environment, python_version",
    [(deps_bundle.ROOT_ENVIRONMENT, "3.10"), (deps_bundle.PY39_ENVIRONMENT, "3.9")],
)
def test_each_tree_targets_its_oldest_python(monkeypatch, tmp_path, environment, python_version):
    install = Mock()
    monkeypatch.setattr(deps_bundle, "_install_dependencies", install)

    result = deps_bundle._build_base_environment(tmp_path, ["deadline>=0.61.0,<0.62"], environment)

    assert result == tmp_path / "base_env" / environment.name
    install.assert_called_once_with(result, ["deadline>=0.61.0,<0.62"], python_version)


def test_trees_cover_every_supported_python_once():
    versions = (
        deps_bundle.ROOT_ENVIRONMENT.python_versions + deps_bundle.PY39_ENVIRONMENT.python_versions
    )
    assert sorted(versions) == sorted(deps_bundle.SUPPORTED_PYTHON_VERSIONS)
    assert deps_bundle.PY39_ENVIRONMENT.python_versions == ("3.9",)


def test_py39_directory_matches_installer_and_plugin():
    # The build doesn't create the folder, so check the two places that do agree with it.
    repo = Path(__file__).parents[3]
    xml = (repo / "install_builder" / "deadline-cloud-for-maya.xml").read_text()
    plugin = (repo / "maya_submitter_plugin" / "plug-ins" / "DeadlineCloudForMaya.py").read_text()
    assert (
        f'<createDirectory path="${{maya_installdir}}/scripts/{deps_bundle.PY39_DIRECTORY}"/>'
        in xml
    )
    assert f'PY39_DEPENDENCY_DIRECTORY = "{deps_bundle.PY39_DIRECTORY}"' in plugin


def test_py39_tree_keeps_only_entries_that_differ(tmp_path):
    root, py39 = tmp_path / "root", tmp_path / "py39"
    for tree, boto3_version in ((root, "1.45"), (py39, "1.42")):
        (tree / "deadline").mkdir(parents=True)
        (tree / "deadline" / "client.py").write_text("same")
        (tree / "boto3").mkdir()
        (tree / "boto3" / "__init__.py").write_text(boto3_version)
        (tree / "six.py").write_text("same")
        (tree / "xxhash-3.8.dist-info").mkdir()
        (tree / "xxhash-3.8.dist-info" / "RECORD").write_text(boto3_version)
        (tree / f"boto3-{boto3_version}.dist-info").mkdir()
    # A cache written by one interpreter does not make a package differ.
    (py39 / "deadline" / "__pycache__").mkdir()
    (py39 / "deadline" / "__pycache__" / "client.cpython-39.pyc").write_text("cache")
    (py39 / "only_on_39.py").write_text("")

    deps_bundle._remove_entries_shared_with(py39, root)

    assert sorted(p.name for p in py39.iterdir()) == [
        "boto3",
        "boto3-1.42.dist-info",
        "only_on_39.py",
        "xxhash-3.8.dist-info",
    ]
    assert (root / "deadline" / "client.py").exists()


def test_differing_namespace_package_fails_the_build(tmp_path):
    root, py39 = tmp_path / "root", tmp_path / "py39"
    for tree, contents in ((root, "0.61"), (py39, "0.60")):
        (tree / "deadline" / "client").mkdir(parents=True)
        (tree / "deadline" / "client" / "__init__.py").write_text(contents)

    with pytest.raises(RuntimeError, match="deadline"):
        deps_bundle._remove_entries_shared_with(py39, root)


def test_differing_folder_without_init_is_kept(tmp_path):
    # pywin32's pythonwin/ has no __init__.py and differs per Python version on Windows.
    root, py39 = tmp_path / "root", tmp_path / "py39"
    for tree, contents in ((root, "cp310"), (py39, "cp39")):
        (tree / "pythonwin").mkdir(parents=True)
        (tree / "pythonwin" / "win32ui.pyd").write_text(contents)

    deps_bundle._remove_entries_shared_with(py39, root)

    assert (py39 / "pythonwin" / "win32ui.pyd").read_text() == "cp39"


def test_build_writes_root_and_py39_zips(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        deps_bundle, "_get_project_dict", lambda: {"project": {"name": "deadline-cloud-for-maya"}}
    )
    monkeypatch.setattr(deps_bundle, "_get_dependencies", lambda _: ["deadline>=0.61.0,<0.62"])

    def build(working_directory, dependencies, tree):
        path = working_directory / "base_env" / tree.name
        (path / "boto3").mkdir(parents=True)
        (path / "boto3" / "__init__.py").write_text(tree.name)
        (path / "six.py").write_text("same")
        return path

    requested = []

    def download(working_directory, base_env, versions):
        requested.append(tuple(versions))
        return []

    monkeypatch.setattr(deps_bundle, "_build_base_environment", build)
    monkeypatch.setattr(deps_bundle, "_download_native_dependencies", download)

    deps_bundle.build_deps_bundle()

    assert requested == [("3.10", "3.11", "3.12", "3.13"), ("3.9",)]
    bundle = tmp_path / "dependency_bundle"
    with zipfile.ZipFile(bundle / "deadline_cloud_for_maya_submitter-deps.zip") as root_zip:
        assert sorted(root_zip.namelist()) == ["boto3/", "boto3/__init__.py", "six.py"]
    with zipfile.ZipFile(bundle / "deadline_cloud_for_maya_submitter-deps-py3.9.zip") as py39_zip:
        assert sorted(py39_zip.namelist()) == ["boto3/", "boto3/__init__.py"]
        assert py39_zip.read("boto3/__init__.py") == b"py3_9"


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
