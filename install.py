#!/usr/bin/env python3
"""Cross-platform installer and uninstaller for Aperture (macOS, Linux, Windows)."""

import argparse
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src" / "aperture"
sys.path.insert(0, str(SRC))

from launch import data_dir, interpreter, windowless_interpreter
from voices import (
    DEFAULT_VOICE,
    VOICES,
    active_voice,
    discover_local_model,
    ensure_voice,
    set_voice,
)

MACOS_LABEL = "com.aperture.listener"
WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WIN_RUN_NAME = "Aperture"

BANNER = r"""
           .,-:;//;:=,
       . :H@@@MM@M#H/.,+%;,
    ,/X+ +M@@M@MM%=,-%HMMM@X/,
  -+@MM; $M@@MH+-,;XMMMM@MMMM@+-           _    ____  _____ ____ _____ _   _ ____  _____
 ;@M@@M- XM@X;. -+XXXXXHHH@M@M#@/.        / \  |  _ \| ____|  _ \_   _| | | |  _ \| ____|
,%MM@@MH ,@%=            .---=-=:=,.     / _ \ | |_) |  _| | |_) || | | | | | |_) |  _|
=@#@@@MX .,              -%HX$$%%%+;    / ___ \|  __/| |___|  _ < | | | |_| |  _ <| |___
=-./@M@M$                 .;@MMMM@MM:  /_/   \_\_|   |_____|_| \_\|_|  \___/|_| \_\_____|
X@/ -$MM/                   .+MM@@@M$
,@M@H: :@:                   . =X#@@@@-  Offline T3 Code Voice - GLaDOS & Halo Cortana
,@@@MMX, .                    /H- ;@M@M= We do what we must because we can.
.H@@@@M@+,                    %MM+..%#$.
 /MMMM@MMH/.                  XM@MH; =;
  /%+%$XHH@$=              , .H@@@@MX,
   .=--------.           -%H.,@@@@@MX,
   .%MM@@@HHHXX$$$%+- .:$MMX =M@@MM%.
     =XMMM@MM@MM#H;,-+HMM@M+ /MMMX=
       =%@M@M#@$-.=$@MM@@@M; %M%=
         ,:+$+-,/H#MMMMMMM@= =,
               =++%%%%+/:-.
""".strip("\n")


def install_voice(
    home: Path,
    selected_voice: str | None = None,
    cortana_model: Path | None = None,
):
    ensure_voice(home, DEFAULT_VOICE)
    local_cortana = cortana_model or discover_local_model("cortana")
    if local_cortana is not None:
        print(f"Installing Halo Cortana voice from {local_cortana}…", flush=True)
        ensure_voice(home, "cortana", source_path=local_cortana)
        if selected_voice is None and not (home / "voice").is_file():
            set_voice(home, "cortana")
    if selected_voice:
        source = local_cortana if selected_voice == "cortana" else None
        set_voice(home, selected_voice, source_path=source)


def install_runtime(home: Path):
    python = interpreter(home)
    lock = ROOT / "requirements.txt"
    uv = shutil.which("uv")
    if uv:
        if not python.is_file():
            subprocess.run([uv, "venv", "--python", "3.12", str(home / "venv")], check=True)
        subprocess.run(
            [
                uv,
                "pip",
                "sync",
                "--require-hashes",
                "--only-binary",
                ":all:",
                "--python",
                str(python),
                str(lock),
            ],
            check=True,
        )
        return
    if sys.version_info[:2] != (3, 12):
        raise SystemExit(
            "Install uv (https://docs.astral.sh/uv/) or run this installer with Python 3.12."
        )
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(home / "venv")], check=True)
    subprocess.run(
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--require-hashes",
            "--only-binary",
            ":all:",
            "-r",
            str(lock),
        ],
        check=True,
    )


def install_app(home: Path) -> Path:
    app_dir = home / "app"
    app_dir.mkdir(parents=True, exist_ok=True)
    expected = set()
    for src_file in sorted(SRC.glob("*.py")):
        expected.add(src_file.name)
        shutil.copy2(src_file, app_dir / src_file.name)
    for old_file in app_dir.glob("*.py"):
        if old_file.name not in expected:
            old_file.unlink()
    return app_dir


def install_macos_menu(home: Path) -> bool:
    if sys.platform != "darwin":
        return False
    swiftc = shutil.which("swiftc")
    source = ROOT / "macos" / "ApertureMenu.swift"
    if not swiftc or not source.is_file():
        print("Note: swiftc not found; skipping macOS menu bar switch (run `xcode-select --install` to add it).")
        return False
    with tempfile.TemporaryDirectory(dir=home) as temp:
        binary = Path(temp) / "ApertureMenu"
        subprocess.run(
            [swiftc, "-parse-as-library", "-O", str(source), "-o", str(binary)],
            check=True,
        )
        subprocess.run(["codesign", "--force", "--sign", "-", str(binary)], check=True)
        subprocess.run(["codesign", "--verify", "--strict", str(binary)], check=True)
        binary.replace(home / "ApertureMenu")
    return True


def _update_windows_path(bin_dir: str, remove: bool = False):
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
    ) as key:
        try:
            current, reg_type = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            current, reg_type = "", winreg.REG_EXPAND_SZ
        parts = [p for p in current.split(";") if p]
        norm_target = os.path.normcase(os.path.normpath(bin_dir))
        filtered = [
            p for p in parts if os.path.normcase(os.path.normpath(p)) != norm_target
        ]
        if remove:
            if len(filtered) == len(parts):
                return False
            new_value = ";".join(filtered)
        else:
            if len(filtered) != len(parts):
                return False
            new_value = ";".join(parts + [bin_dir])
        winreg.SetValueEx(key, "Path", 0, reg_type, new_value)
        return True


def install_cli(home: Path) -> Path:
    python = interpreter(home)
    cli_path = home / "app" / "cli.py"
    if os.name == "nt":
        bin_dir = home / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        shim = bin_dir / "aperture.cmd"
        shim.write_text(
            f'@echo off\r\n"{python}" -E -s -B -X utf8 "{cli_path}" %*\r\n',
            encoding="utf-8",
        )
        try:
            _update_windows_path(str(bin_dir), remove=False)
        except OSError:
            pass
        return shim

    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    shim = bin_dir / "aperture"
    content = (
        "#!/bin/sh\n"
        f"exec {shlex.quote(str(python))} -E -s -B -X utf8 {shlex.quote(str(cli_path))} \"$@\"\n"
    )
    if shim.is_symlink() or shim.exists():
        shim.unlink()
    shim.write_text(content, encoding="utf-8")
    shim.chmod(0o755)
    return shim


def remove_cli(home: Path):
    if os.name == "nt":
        bin_dir = home / "bin"
        (bin_dir / "aperture.cmd").unlink(missing_ok=True)
        try:
            _update_windows_path(str(bin_dir), remove=True)
        except OSError:
            pass
    else:
        shim = Path.home() / ".local" / "bin" / "aperture"
        if shim.is_symlink() or shim.is_file():
            shim.unlink(missing_ok=True)


def shutdown_existing(home: Path):
    python = interpreter(home)
    cli_path = home / "app" / "cli.py"
    if python.is_file() and cli_path.is_file():
        subprocess.run(
            [str(python), "-E", "-s", "-B", "-X", "utf8", str(cli_path), "quit"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )


def _macos_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{MACOS_LABEL}.plist"


def _linux_service_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "systemd" / "user" / "aperture.service"


def _linux_autostart_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "autostart" / "aperture.desktop"


def _systemd_user_available() -> bool:
    if not shutil.which("systemctl"):
        return False
    result = subprocess.run(
        ["systemctl", "--user", "show-environment"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def _start_via_cli(home: Path):
    python = interpreter(home)
    cli_path = home / "app" / "cli.py"
    subprocess.run(
        [str(python), "-E", "-s", "-B", "-X", "utf8", str(cli_path), "start"],
        check=True,
    )


def install_autostart(home: Path, start: bool = True):
    listener_script = home / "app" / "listener.py"
    python = windowless_interpreter(home)
    cmd = [str(python), "-E", "-s", "-B", "-X", "utf8", str(listener_script), str(home)]

    if sys.platform == "darwin":
        plist_path = _macos_plist_path()
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        env = {}
        for var in ("APERTURE_HOME", "T3CODE_HOME"):
            if os.environ.get(var):
                env[var] = os.environ[var]
        payload = {
            "Label": MACOS_LABEL,
            "ProgramArguments": cmd,
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
        }
        if env:
            payload["EnvironmentVariables"] = env
        with plist_path.open("wb") as handle:
            plistlib.dump(payload, handle)
        if start:
            domain = f"gui/{os.getuid()}"
            subprocess.run(
                ["launchctl", "bootout", f"{domain}/{MACOS_LABEL}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            boot = subprocess.run(
                ["launchctl", "bootstrap", domain, str(plist_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if boot.returncode != 0:
                _start_via_cli(home)
        return "macOS LaunchAgent"

    if sys.platform == "win32":
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, WIN_RUN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(cmd))
        if start:
            _start_via_cli(home)
        return "Windows startup entry"

    if _systemd_user_available():
        service = _linux_service_path()
        service.parent.mkdir(parents=True, exist_ok=True)
        exec_line = " ".join(shlex.quote(part) for part in cmd)
        env_lines = [
            f'Environment="{var}={os.environ[var]}"'
            for var in ("APERTURE_HOME", "T3CODE_HOME")
            if os.environ.get(var)
        ]
        unit = "\n".join(
            [
                "[Unit]",
                "Description=Aperture speech listener for T3 Code",
                "After=graphical-session.target",
                "",
                "[Service]",
                "Type=simple",
                *env_lines,
                f"ExecStart={exec_line}",
                "Restart=on-failure",
                "RestartSec=3",
                "",
                "[Install]",
                "WantedBy=default.target",
                "",
            ]
        )
        service.write_text(unit, encoding="utf-8")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        if start:
            subprocess.run(["systemctl", "--user", "enable", "--now", "aperture.service"], check=True)
            subprocess.run(["systemctl", "--user", "restart", "aperture.service"], check=True)
        else:
            subprocess.run(["systemctl", "--user", "enable", "aperture.service"], check=True)
        return "systemd user service"

    desktop = _linux_autostart_path()
    desktop.parent.mkdir(parents=True, exist_ok=True)
    exec_line = " ".join(shlex.quote(part) for part in cmd)
    desktop.write_text(
        "\n".join(
            [
                "[Desktop Entry]",
                "Type=Application",
                "Name=Aperture",
                "Comment=Read T3 Code replies aloud",
                f"Exec={exec_line}",
                "Terminal=false",
                "NoDisplay=true",
                "",
            ]
        ),
        encoding="utf-8",
    )
    if start:
        _start_via_cli(home)
    return "XDG autostart entry"


def remove_autostart():
    if sys.platform == "darwin":
        plist_path = _macos_plist_path()
        subprocess.run(
            ["launchctl", "bootout", f"gui/{os.getuid()}/{MACOS_LABEL}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        plist_path.unlink(missing_ok=True)
    elif sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, WIN_RUN_NAME)
        except OSError:
            pass
    else:
        if _systemd_user_available():
            subprocess.run(
                ["systemctl", "--user", "disable", "--now", "aperture.service"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            _linux_service_path().unlink(missing_ok=True)
            subprocess.run(
                ["systemctl", "--user", "daemon-reload"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            _linux_service_path().unlink(missing_ok=True)
        _linux_autostart_path().unlink(missing_ok=True)


def check_linux_audio():
    if not sys.platform.startswith("linux"):
        return
    if not any(shutil.which(name) for name in ("pw-play", "paplay", "aplay")):
        print(
            "Warning: no Linux audio player found (pw-play, paplay, or aplay). "
            "Install pipewire-utils, pulseaudio-utils, or alsa-utils for audio playback."
        )


def uninstall(home: Path, purge: bool):
    remove_autostart()
    shutdown_existing(home)
    remove_cli(home)
    if purge and home.exists():
        shutil.rmtree(home)
        print(f"Aperture removed, including {home}.")
    else:
        print("Aperture listener, autostart, and CLI command removed.")
        if home.exists():
            print(f"Runtime and voice model kept in {home} (pass --purge to delete).")


def main():
    parser = argparse.ArgumentParser(
        description="Install or uninstall Aperture for T3 Code."
    )
    parser.add_argument(
        "--uninstall", action="store_true", help="stop Aperture and remove autostart and CLI"
    )
    parser.add_argument(
        "--purge",
        action="store_true",
        help="with --uninstall, also delete the downloaded voice model and Python runtime",
    )
    parser.add_argument(
        "--no-autostart",
        action="store_true",
        help="skip registering automatic startup on login",
    )
    parser.add_argument(
        "--no-start",
        action="store_true",
        help="install without starting the background listener immediately",
    )
    parser.add_argument(
        "--voice",
        choices=sorted(VOICES),
        help="voice to activate after installation (glados or cortana)",
    )
    parser.add_argument(
        "--cortana-model",
        type=Path,
        help="path to a local Piper en_US-cortana-halo-medium.onnx file or directory to install",
    )
    args = parser.parse_args()
    home = data_dir()

    if args.uninstall:
        uninstall(home, purge=args.purge)
        return

    print(BANNER)
    print()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutdown_existing(home)
    install_runtime(home)
    install_voice(home, selected_voice=args.voice, cortana_model=args.cortana_model)
    install_app(home)
    has_menu = install_macos_menu(home)
    shim = install_cli(home)
    check_linux_audio()

    autostart_kind = None
    if not args.no_autostart:
        autostart_kind = install_autostart(home, start=not args.no_start)
    elif not args.no_start:
        _start_via_cli(home)

    print()
    print("Aperture is installed and ready.")
    print(f"  Runtime:   {home}")
    print(f"  Voice:     {active_voice(home)}")
    print(f"  CLI:       {shim}")
    if autostart_kind:
        print(f"  Autostart: {autostart_kind}")
    if sys.platform == "darwin" and has_menu:
        print("  Toggle:    Aperture Science logo + switch in the macOS menu bar")
    elif sys.platform != "darwin":
        print("  Toggle:    Aperture Science icon in the system tray")
    if os.name != "nt":
        path_entries = [os.path.realpath(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
        if os.path.realpath(str(shim.parent)) not in path_entries:
            print(f'  Note:      Add {shim.parent} to PATH to run `aperture` from anywhere.')
    print("  Commands:  aperture voice | aperture toggle | aperture off | aperture on | aperture stop | aperture status")


if __name__ == "__main__":
    main()
