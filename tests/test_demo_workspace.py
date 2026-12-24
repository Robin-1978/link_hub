from unittest.mock import Mock

import pytest

from examples import _workspace


def test_windows_sharing_violation_releases_after_demo(monkeypatch):
    cleanup = _workspace.rmtree
    attempts = []

    def locked_once(root):
        attempts.append(root)
        if len(attempts) == 1:
            error = PermissionError("node.sqlite-shm in use")
            error.winerror = 32
            raise error
        cleanup(root)

    monkeypatch.setattr(_workspace, "rmtree", locked_once)
    with pytest.raises(RuntimeError, match="demo failed"):
        with _workspace.demo_workspace() as root:
            (root / "node.sqlite-shm").touch()
            raise RuntimeError("demo failed")
    assert attempts == [root, root]
    assert not root.exists()


@pytest.mark.parametrize("code, attempts", [(5, 1), (32, 41)])
def test_cleanup_still_reports_permanent_errors(tmp_path, monkeypatch, code, attempts):
    error = PermissionError("cannot remove demo workspace")
    error.winerror = code
    remove = Mock(side_effect=error)
    monkeypatch.setattr(_workspace, "mkdtemp", lambda **kwargs: tmp_path)
    monkeypatch.setattr(_workspace, "sleep", lambda delay: None)
    monkeypatch.setattr(_workspace, "rmtree", remove)
    with pytest.raises(PermissionError, match="cannot remove demo workspace"):
        with _workspace.demo_workspace():
            pass
    assert remove.call_count == attempts
