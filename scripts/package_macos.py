"""Build the macOS desktop app bundle for HGhub (including hghub-broker)."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BROKER_NAME = "hghub-broker"
LOGIN_HELPER_NAME = "hghub-login"
LOGIN_HELPER_SRC = ROOT / "broker" / "macos-login" / "main.swift"


def run(*args, cwd=ROOT):
    subprocess.run(args, cwd=cwd, check=True)


def find_assets_dir(app_bundle: Path) -> Path:
    candidates = [
        app_bundle / "Contents" / "Resources" / "nsh",
        app_bundle / "nsh",
    ]
    for path in candidates:
        if path.is_dir():
            return path
    raise FileNotFoundError(f"Could not find NSH runtime directory inside {app_bundle}")


def build_broker(target_dir: Path) -> Path:
    run(
        "cargo",
        "build",
        "--manifest-path",
        str(ROOT / "broker" / "Cargo.toml"),
        "--locked",
        "--release",
        "--target-dir",
        str(target_dir),
    )
    broker = target_dir / "release" / BROKER_NAME
    if not broker.is_file():
        raise FileNotFoundError(f"Expected compiled broker at {broker}")
    return broker


def build_login_helper(target_dir: Path) -> Path:
    out_dir = target_dir / "release"
    out_dir.mkdir(parents=True, exist_ok=True)
    helper = out_dir / LOGIN_HELPER_NAME
    run(
        "swiftc",
        "-O",
        "-framework",
        "AppKit",
        "-framework",
        "WebKit",
        "-o",
        str(helper),
        str(LOGIN_HELPER_SRC),
    )
    if not helper.is_file():
        raise FileNotFoundError(f"Expected compiled login helper at {helper}")
    return helper


def main():
    if sys.platform != "darwin":
        raise SystemExit("scripts/package_macos.py must be run on macOS")

    p = argparse.ArgumentParser(description="Build HGhub.app with the macOS broker")
    p.add_argument("--nsh", default="nsh", help="Path to nsh CLI")
    p.add_argument("--broker", type=Path, help="Prebuilt release hghub-broker binary")
    p.add_argument("--login-helper", type=Path, help="Prebuilt hghub-login binary")
    p.add_argument("--sign", default="-", help="Code signing identity (default: - for ad hoc)")
    p.add_argument("--offline", action="store_true", help="Pass --offline to nsh package")
    p.add_argument("--out", type=Path, default=ROOT / "dist" / "macos", help="Output directory")
    opts = p.parse_args()

    target_dir = ROOT / ".nsh" / "target"
    broker = opts.broker or build_broker(target_dir)
    if not broker.is_file():
        p.error(f"Broker binary not found: {broker}")
    login_helper = opts.login_helper or build_login_helper(target_dir)
    if not login_helper.is_file():
        p.error(f"Login helper binary not found: {login_helper}")

    opts.out.mkdir(parents=True, exist_ok=True)
    pkg_cmd = [opts.nsh, "package", "--target", "macos", "-o", str(opts.out)]
    if opts.sign:
        pkg_cmd.extend(["--sign", opts.sign])
    if opts.offline:
        pkg_cmd.append("--offline")
    run(*pkg_cmd)

    app_bundle = opts.out / "HGhub.app"
    if not app_bundle.is_dir():
        matches = list(opts.out.glob("*.app"))
        if not matches:
            raise FileNotFoundError(f"No .app bundle produced under {opts.out}")
        app_bundle = matches[0]

    runtime = find_assets_dir(app_bundle)
    cap_file = runtime / "capabilities.json"
    if cap_file.is_file():
        capabilities = json.loads(cap_file.read_bytes())
        allowed = {"asset:/@hghub/hghub-broker", "asset:/@hghub/hghub-broker.exe"}
        if not set(capabilities.get("process", {}).get("execute", [])).issubset(allowed):
            raise ValueError("Application must only launch its own packaged broker")

    host_dir = runtime / "assets" / "@hghub"
    host_dir.mkdir(parents=True, exist_ok=True)
    dest = host_dir / BROKER_NAME
    shutil.copyfile(broker, dest)
    os.chmod(dest, 0o755)
    helper_dest = host_dir / LOGIN_HELPER_NAME
    shutil.copyfile(login_helper, helper_dest)
    os.chmod(helper_dest, 0o755)
    if opts.sign:
        run("codesign", "--force", "--deep", "--sign", opts.sign, str(app_bundle))
    print(f"Packaged macOS app: {app_bundle}")
    print(f"Embedded broker: {dest}")
    print(f"Embedded login helper: {helper_dest}")


if __name__ == "__main__":
    main()
