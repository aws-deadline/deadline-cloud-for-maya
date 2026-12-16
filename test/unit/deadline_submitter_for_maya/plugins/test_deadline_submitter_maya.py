# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.

import os
import re
import sys
from collections import namedtuple
from typing import Any
from unittest.mock import Mock, call, patch

import maya.cmds
import maya.api.OpenMaya as om  # pylint: disable=import-error
import pytest

import deadline
from deadline.maya_submitter import maya_render_submitter
from deadline.maya_submitter import mel_commands
from deadline.maya_submitter import shelf
import DeadlineCloudForMaya

Command = namedtuple("Command", ["name", "cmdCreator"])  # Mock Command Class


@patch.object(DeadlineCloudForMaya, "reload")
def test_reload_modules(mock_reload: Mock) -> None:
    # GIVEN a random subset of the deadline.maya_submitter modules
    from deadline.maya_submitter import mel_commands, scene, ui
    from deadline.maya_submitter.ui import components

    modules = [scene, mel_commands, components, ui, maya_render_submitter]

    # WHEN
    DeadlineCloudForMaya.reload_modules(deadline.maya_submitter)

    # THEN it should have called reload on at least the ones we stated
    mock_reload.assert_has_calls([call(module) for module in modules], any_order=True)


@patch.object(om.MGlobal, "mayaState")
@patch.object(om, "MFnPlugin")
@patch.object(DeadlineCloudForMaya, "reload")
@patch.object(shelf, "build_shelf")
@patch.dict(os.environ, {"DEADLINE_ENABLE_DEVELOPER_OPTIONS": "False"})
def test_initialize_and_uninitialize_plugin(
    mock_build_shelf: Mock,
    mock_reload: Mock,
    mock_MFnPlugin: Mock,
    mock_mayaState: Mock,
) -> None:
    # GIVEN
    plugin = Mock()
    plugin_obj = Mock()
    plugin_obj.loadPath.return_value = "/no/such/module/plug-ins"
    mock_MFnPlugin.return_value = plugin_obj
    mock_mayaState.return_value = om.MGlobal.kInteractive

    # WHEN
    DeadlineCloudForMaya.initializePlugin(plugin)

    # THEN
    class VersionMatcher:
        """Matches any properly formed semantic version string"""

        VERSION_REGEX = re.compile(r"^\d+\.\d+\.\d+$")

        def __eq__(self, other: Any) -> bool:
            return bool(VersionMatcher.VERSION_REGEX.match(other))

    mock_MFnPlugin.assert_called_once_with(plugin, "AWS", VersionMatcher())

    plugin_obj.registerCommand.assert_called_once_with(
        "DeadlineCloudSubmitter", mel_commands.DeadlineCloudSubmitterCmd
    )
    mock_build_shelf.assert_called_once_with()

    # GIVEN
    plugin_obj.reset_mock()
    mock_MFnPlugin.reset_mock()

    # WHEN
    DeadlineCloudForMaya.uninitializePlugin(plugin)

    # THEN
    mock_MFnPlugin.assert_called_once_with(plugin)
    plugin_obj.deregisterCommand.assert_called_once_with("DeadlineCloudSubmitter")


@patch.object(maya.cmds, "confirmDialog")
@patch.object(
    DeadlineCloudForMaya,
    "reload",
    side_effect=Exception("something bad happened"),
)
@patch.object(om, "MFnPlugin")
def test_initialize_plugin_exc(
    mock_MFnPlugin: Mock, mock_reload: Mock, mock_confirm_dialog: Mock
) -> None:
    # GIVEN
    mock_MFnPlugin.return_value.loadPath.return_value = "/no/such/module/plug-ins"
    with patch.object(DeadlineCloudForMaya, "_first_initialization", False):
        # WHEN
        with pytest.raises(Exception) as exc_info:
            DeadlineCloudForMaya.initializePlugin(Mock())

        # THEN
        assert exc_info.value is mock_reload.side_effect
        mock_confirm_dialog.assert_called_once_with(
            title="Deadline Cloud For Maya Plugin Failed To Load",
            message=(
                "Encountered the following exception while loading the Deadline Cloud Submitter:\n"
                f"{str(exc_info.value)}"
            ),
            button="OK",
            defaultButton="OK",
        )


@pytest.mark.parametrize(
    "version_info, expected",
    [((3, 9, 13), True), ((3, 10, 8), False), ((3, 11, 4), False)],
)
def test_python39_dependencies_are_searched_first_only_on_python39(
    tmp_path, monkeypatch, version_info, expected
) -> None:
    # GIVEN the installer layout: plug-ins/ next to scripts/deps-py3.9/
    plugin_directory = tmp_path / "plug-ins"
    plugin_directory.mkdir()
    py39_dependencies = tmp_path / "scripts" / DeadlineCloudForMaya.PY39_DEPENDENCY_DIRECTORY
    py39_dependencies.mkdir(parents=True)
    monkeypatch.setattr(sys, "version_info", version_info)
    monkeypatch.setattr(sys, "path", ["/existing"])

    # WHEN
    DeadlineCloudForMaya._add_python39_dependencies(str(plugin_directory))
    DeadlineCloudForMaya._add_python39_dependencies(str(plugin_directory))

    # THEN
    expected_path = [str(py39_dependencies), "/existing"] if expected else ["/existing"]
    assert sys.path == expected_path


def test_python39_dependencies_skipped_without_installer_folder(tmp_path, monkeypatch) -> None:
    # GIVEN a developer install, which has no deps-py3.9 folder
    monkeypatch.setattr(sys, "version_info", (3, 9, 13))
    monkeypatch.setattr(sys, "path", ["/existing"])

    # WHEN
    DeadlineCloudForMaya._add_python39_dependencies(str(tmp_path / "plug-ins"))

    # THEN
    assert sys.path == ["/existing"]


@patch.object(om, "MFnPlugin")
@patch.object(DeadlineCloudForMaya, "_add_python39_dependencies")
def test_initialize_plugin_adds_python39_dependencies_from_load_path(
    mock_add: Mock, mock_MFnPlugin: Mock
) -> None:
    # GIVEN
    mock_MFnPlugin.return_value.loadPath.return_value = "/module/plug-ins"

    # WHEN
    with patch.object(shelf, "build_shelf"), patch.object(DeadlineCloudForMaya, "reload_modules"):
        DeadlineCloudForMaya.initializePlugin(Mock())
        DeadlineCloudForMaya.uninitializePlugin(Mock())

    # THEN
    mock_add.assert_called_once_with("/module/plug-ins")
