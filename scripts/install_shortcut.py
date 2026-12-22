#!/usr/bin/env python3
"""Install an optional T3-only Quick Action on macOS, with no resident app."""

import plistlib
import subprocess
import sys
import uuid
from pathlib import Path

NAME = "Toggle Aperture Speech"
APP = "com.t3tools.t3code"
ACTION = Path("/System/Library/Automator/Run Shell Script.action")
SERVICES = Path.home() / "Library/Services"
COMMAND = """set -eu
state=$("$HOME/.local/bin/aperture" toggle)
if [ "$state" = "Automatic playback on" ]; then
    /usr/bin/afplay -v 0.15 /System/Library/Sounds/Pop.aiff
fi
"""


def main():
    if sys.platform != "darwin":
        sys.exit("This shortcut requires macOS.")
    if not (Path.home() / ".local/bin/aperture").is_file():
        sys.exit("Link the aperture command in ~/.local/bin first.")
    service = {
        "NSMenuItem": {"default": NAME},
        "NSKeyEquivalent": {"default": "^~@a"},
        "NSMessage": "runWorkflowAsService",
        "NSRequiredContext": {"NSApplicationIdentifier": APP},
    }
    template = plistlib.loads((ACTION / "Contents/Info.plist").read_bytes())
    action = {
        "AMAccepts": template["AMAccepts"],
        "AMProvides": template["AMProvides"],
        "AMActionVersion": template["CFBundleVersion"],
        "ActionBundlePath": str(ACTION),
        "ActionName": "Run Shell Script",
        "ActionParameters": {
            **template["AMDefaultParameters"],
            "COMMAND_STRING": COMMAND,
            "CheckedForUserDefaultShell": True,
        },
        "BundleIdentifier": template["CFBundleIdentifier"],
        "Class Name": template["NSPrincipalClass"],
        "UUID": str(uuid.uuid4()),
        "InputUUID": str(uuid.uuid4()),
        "OutputUUID": str(uuid.uuid4()),
    }
    workflow = {
        "AMDocumentVersion": "2",
        "actions": [{"action": action, "isViewVisible": True}],
        "connectors": {},
        "workflowMetaData": {
            "workflowTypeIdentifier": "com.apple.Automator.servicesMenu",
            "serviceApplicationBundleID": APP,
            "applicationBundleID": APP,
            "serviceInputTypeIdentifier": "com.apple.Automator.nothing",
            "serviceOutputTypeIdentifier": "com.apple.Automator.nothing",
            "inputTypeIdentifier": "com.apple.Automator.nothing",
            "outputTypeIdentifier": "com.apple.Automator.nothing",
            "serviceProcessesInput": False,
            "processesInput": False,
            "useAutomaticInputType": False,
        },
    }
    target = SERVICES / f"{NAME}.workflow"
    if target.exists():
        sys.exit(f"Service already exists at {target}.")
    contents = target / "Contents"
    contents.mkdir(parents=True)
    (contents / "document.wflow").write_bytes(plistlib.dumps(workflow))
    (contents / "Info.plist").write_bytes(plistlib.dumps({"NSServices": [service]}))
    subprocess.run(["/System/Library/CoreServices/pbs", "-update"], check=True)
    print(f"Installed {target}")


if __name__ == "__main__":
    main()
