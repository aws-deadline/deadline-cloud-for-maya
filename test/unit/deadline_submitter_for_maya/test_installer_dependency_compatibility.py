# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Regression checks for the builder Python leaking into shipped dependencies."""

from types import SimpleNamespace
from unittest.mock import Mock

from .test_deps_bundle_native_merge import deps_bundle


def test_single_graph_targets_oldest_supported_python(monkeypatch, tmp_path):
    install = Mock()
    monkeypatch.setattr(deps_bundle, "_install_dependencies", install)
    monkeypatch.setattr(deps_bundle, "SUPPORTED_PYTHON_VERSIONS", ["3.13", "3.9", "3.11", "3.10"])

    result = deps_bundle._build_base_environment(tmp_path, ["deadline>=0.61.0,<0.62"])

    install.assert_called_once_with(result, ["deadline>=0.61.0,<0.62"], "3.9")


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
