# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Verify diagnostics for failures before GUI Maya's startup command runs."""

import ast
import ctypes
import json
import signal
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from test.integ_gui import _launcher as launcher


def test_early_startup_failure_reports_process_stderr(monkeypatch, tmp_path):
    process = Mock(returncode=7)
    process.poll.return_value = 7

    def start(*args, **kwargs):
        assert kwargs["stderr"] == launcher.subprocess.STDOUT
        assert kwargs["start_new_session"] is True
        kwargs["stdout"].write(b"Could not load the Qt platform plugin xcb\n")
        kwargs["stdout"].flush()
        return process

    monkeypatch.setattr(launcher.sys, "platform", "linux")
    monkeypatch.setattr(launcher.subprocess, "Popen", start)
    monkeypatch.setattr(launcher, "_stop_process_tree", Mock())
    capture = Mock()
    monkeypatch.setattr(launcher, "screenshot", capture)
    env = {launcher.ENV_STATUS_FILE: str(tmp_path / "opener_status.txt")}

    with pytest.raises(RuntimeError, match="Could not load the Qt platform plugin xcb"):
        launcher.launch_maya_with_submitter(tmp_path / "maya", env, tmp_path)

    capture.assert_called_once_with(tmp_path / "startup_failure.png")
    assert (tmp_path / "maya_process.log").read_text().endswith("plugin xcb\n")


def test_log_tail_includes_both_maya_and_process_output(tmp_path):
    (tmp_path / "maya.log").write_text("Maya startup\n")
    (tmp_path / "maya_process.log").write_text("X11 connection error\n")
    session = launcher.MayaSession(process=Mock(), work_dir=tmp_path, opener_status="")

    diagnostic = session.tail_log()

    assert "Maya startup" in diagnostic
    assert "X11 connection error" in diagnostic


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_accessibility_matches_linux_launcher_children(monkeypatch, platform):
    parent, child, unrelated, exited = [Mock(pid=pid) for pid in (100, 101, 200, 300)]
    xa11y = SimpleNamespace(App=SimpleNamespace(list=lambda: [parent, child, unrelated, exited]))
    monkeypatch.setitem(launcher.sys.modules, "xa11y", xa11y)
    monkeypatch.setattr(launcher.sys, "platform", platform)

    def process_group(pid):
        if pid == 300:
            raise ProcessLookupError
        return 100 if pid == 101 else 200

    monkeypatch.setattr(launcher.os, "getpgid", process_group, raising=False)
    assert launcher._maya_apps(100) == ([parent, child] if platform == "linux" else [parent])


def test_linux_startup_command_survives_vendor_shell_quoting(monkeypatch, tmp_path):
    opener = tmp_path / "Maya user's tests" / "_opener.py"
    monkeypatch.setattr(launcher, "OPENER", opener)
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    process = Mock(returncode=7)
    process.poll.return_value = 7
    start = Mock(return_value=process)
    monkeypatch.setattr(launcher.subprocess, "Popen", start)
    monkeypatch.setattr(launcher, "_stop_process_tree", Mock())
    monkeypatch.setattr(launcher, "screenshot", Mock())
    env = {launcher.ENV_STATUS_FILE: str(tmp_path / "opener_status.txt")}

    with pytest.raises(RuntimeError, match="Maya exited early"):
        launcher.launch_maya_with_submitter(tmp_path / "maya", env, tmp_path)

    command = start.call_args.args[0][-1]
    # The vendor wraps this whole command in single quotes, then evaluates it.
    assert "'" not in command
    python_code = json.loads(command.removeprefix("python(").removesuffix(")"))
    tree = ast.parse(python_code)
    strings = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)]
    assert strings.count(opener.as_posix()) == 2
    assert "exec" in strings


@pytest.mark.parametrize("returncode", [None, 0])
def test_linux_cleanup_finishes_children_after_launcher_exits(monkeypatch, returncode):
    process = Mock(pid=100, returncode=returncode)
    process.poll.return_value = returncode
    kill_group = Mock()
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    monkeypatch.setattr(launcher.os, "killpg", kill_group, raising=False)

    launcher._stop_process_tree(process)

    assert kill_group.call_args_list == [
        call(100, signal.SIGTERM),
        call(100, signal.SIGKILL),
    ]
    process.wait.assert_called_once_with(timeout=30)


def test_windows_privacy_close_targets_only_mayas_native_modal(monkeypatch, tmp_path):
    # Include another process's dialog, Maya's main window, a hidden dialog,
    # and a browser host. None may receive a close request.
    windows = {
        0x100000001: (100, "Privacy Settings", "Qt6QWindowIcon", True),
        2: (200, "Privacy Settings", "Qt6QWindowIcon", True),
        3: (100, "Maya", "Qt6QWindowIcon", True),
        4: (100, "Privacy Settings", "Qt6QWindowIcon", False),
        5: (100, "Privacy Settings", "Chrome_WidgetWin_0", True),
    }
    api = Mock()
    api.EnumWindows.side_effect = lambda callback, _: all(callback(hwnd, 0) for hwnd in windows)

    def get_pid(hwnd, pointer):
        pointer._obj.value = windows[hwnd][0]
        return 1

    def get_title(hwnd, buffer, _):
        buffer.value = windows[hwnd][1]
        return 1

    def get_class(hwnd, buffer, _):
        buffer.value = windows[hwnd][2]
        return 1

    api.GetWindowThreadProcessId.side_effect = get_pid
    api.IsWindowVisible.side_effect = lambda hwnd: windows[hwnd][3]
    api.GetWindowTextW.side_effect = get_title
    api.GetClassNameW.side_effect = get_class
    api.PostMessageW.return_value = 1
    monkeypatch.setattr(ctypes, "WinDLL", Mock(return_value=api), raising=False)
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)

    assert launcher._close_windows_privacy_dialog(100, tmp_path)

    # Exercise a 64-bit HWND as well as the ownership/title/class filters.
    api.PostMessageW.assert_called_once_with(0x100000001, 0x0010, 0, 0)
    recorded = json.loads((tmp_path / "privacy_native_close.txt").read_text())
    assert recorded[0]["close_posted"] is True


def test_windows_privacy_close_precedes_browser_accessibility(monkeypatch, tmp_path):
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    close = Mock(return_value=True)
    apps = Mock()
    monkeypatch.setattr(launcher, "_close_windows_privacy_dialog", close)
    monkeypatch.setattr(launcher, "_maya_apps", apps)

    launcher._dismiss_privacy_dialog(100, tmp_path)

    close.assert_called_once_with(100, tmp_path)
    apps.assert_not_called()


def test_privacy_dismissal_does_not_press_browser_close(monkeypatch, tmp_path):
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    dialog = Mock()
    dialog.exists.return_value = True
    dialog.dump.return_value = 'group "Privacy Settings"'
    button = Mock()
    button.exists.return_value = False
    dialog.descendant.return_value = button
    app = Mock()
    app.locator.return_value = dialog
    monkeypatch.setattr(launcher, "_maya_apps", lambda pid: [app])

    launcher._dismiss_privacy_dialog(100, tmp_path)

    assert dialog.descendant.call_count > 0
    assert all("Close" not in args.args[0] for args in dialog.descendant.call_args_list)
    button.press.assert_not_called()


def test_windows_ignored_native_close_falls_back_to_accessibility(monkeypatch, tmp_path):
    monkeypatch.setattr(launcher.sys, "platform", "win32")

    def post_close(pid, work_dir):
        (work_dir / "privacy_native_close.txt").write_text("close posted")
        return True

    close = Mock(side_effect=post_close)
    monkeypatch.setattr(launcher, "_close_windows_privacy_dialog", close)
    dialog = Mock()
    dialog.exists.return_value = True
    dialog.dump.return_value = 'group "Privacy Settings": button "Continue"'
    button = Mock()
    dialog.descendant.side_effect = lambda selector: (
        button if selector == "button[name='Continue']" else Mock(exists=lambda: False)
    )
    app = Mock()
    app.locator.return_value = dialog
    apps = Mock(return_value=[app])
    monkeypatch.setattr(launcher, "_maya_apps", apps)

    launcher._dismiss_privacy_dialog(100, tmp_path)
    apps.assert_not_called()

    # Model a modal that remains open through subsequent startup polls.
    launcher._dismiss_privacy_dialog(100, tmp_path)
    launcher._dismiss_privacy_dialog(100, tmp_path)

    close.assert_called_once_with(100, tmp_path)
    assert button.press.call_count == 2
    assert (tmp_path / "privacy_dialog.txt").read_text() == dialog.dump.return_value
