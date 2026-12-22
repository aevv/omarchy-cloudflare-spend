"""Run the service with a fake collector in an isolated Quickshell instance."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

plugin = Path(__file__).resolve().parents[1]
shell = Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy")) / "shell"
with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    for item in shell.iterdir():
        if item.name != "shell.qml":
            (root / item.name).symlink_to(item)
    target = root / "plugin"
    target.mkdir()
    for name in ("Service.qml", "Format.js"):
        shutil.copy(plugin / name, target)
    collector = target / "collect"
    collector.write_text("""#!/bin/sh
if [ "$1" = --show-state ]; then echo '{}'; exit; fi
echo called >> "$(dirname "$0")/calls"
echo '{"status":"signed-out"}'
""")
    collector.chmod(0o700)
    (root / "shell.qml").write_text("""
import QtQuick
import Quickshell
import "plugin" as P
ShellRoot {
  P.Service { id: service; autoRefresh: false; configured: true }
  Timer {
    interval: 500; running: true
    onTriggered: {
      if (service.status !== "loading") { Qt.quit(); return }
      service.apply('{"status":"ok","account":"a","accounts":[{"id":"a"}]}')
      service.autoRefresh = true
      check.start()
    }
  }
  Timer {
    id: check; interval: 1500
    onTriggered: {
      if (service.status === "signed-out" && !service.report && !service.accounts.length)
        console.log("service checks passed")
      Qt.quit()
    }
  }
}
""")
    result = subprocess.run(["quickshell", "-p", folder], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=15, check=True)
    assert "service checks passed" in result.stdout, result.stdout[-1500:]
    assert (target / "calls").read_text() == "called\n"
    print("service checks passed")
