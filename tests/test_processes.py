import os
import subprocess

from link_node.processes import hidden_process_kwargs


def test_native_processes_are_hidden_on_windows():
    options = hidden_process_kwargs()
    if os.name != "nt":
        assert options == {}
        return
    assert options["creationflags"] & subprocess.CREATE_NO_WINDOW
    startupinfo = options["startupinfo"]
    assert startupinfo.dwFlags & subprocess.STARTF_USESHOWWINDOW
    assert startupinfo.wShowWindow == subprocess.SW_HIDE
