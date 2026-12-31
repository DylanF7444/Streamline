"""Inspect/test existing Android folder grants without restarting Hub.

Builds a disposable Java/Dex helper and runs it as the installed debug app's UID.
Only the helper's sanitized JSON is printed; private URI paths are never emitted.
Read-only inventory uses a separate process. Capability probing temporarily installs
a dedicated diagnostic APK and uses --no-restart instrumentation, never the regression
runner. It writes synthetic scratch data only, removes it, and uninstalls the helper.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "org.personalhub.metrics"
PROBE_PACKAGE = "org.personalhub.syncprobe"


def command(args, *, timeout=90):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode:
        # Tool output could contain a private provider URI: never echo raw diagnostics.
        raise RuntimeError(f"Provider probe command failed (exit {result.returncode}).")
    return result.stdout


def parse_report(stdout):
    matches = re.findall(r"HUB_S0_JSON=(\{[^\r\n]*\})", stdout)
    if len(matches) != 1:
        raise RuntimeError("The helper did not return a sanitized provider report.")
    report = json.loads(matches[0])
    if not isinstance(report, dict) or report.get("status") not in {"ok", "failed"}:
        raise RuntimeError("The helper returned an invalid provider report.")
    return report


def successful(report, *, probed):
    required = ["app_process_preserved"]
    if probed:
        required += [
            "provider_probe_completed",
            "scratch_cleanup_succeeded",
            "scratch_cleanup_verified",
            "roundtrip_65536_bytes",
            "roundtrip_1048576_bytes",
            "seekable_prefix_resume",
            "divergent_prefix_preserved",
            "duplicate_preserves_original",
            "synthetic_file_delete_succeeded",
            "deleted_file_unreadable",
        ]
        if report.get("file_supports_rename"):
            required += ["rename_succeeded", "rename_preserves_original_bytes"]
    return report.get("status") == "ok" and all(report.get(key) is True for key in required)


def instrument(
    prefix, sdk, jdk, work, dex, android_jar, probe_index, bridge_action=None, nonce=None
):
    tools = sdk / "build-tools/36.0.0"
    unsigned, aligned, signed = (
        work / name for name in ("unsigned.apk", "aligned.apk", "probe.apk")
    )
    command(
        [
            str(tools / "aapt2.exe"),
            "link",
            "--manifest",
            str(ROOT / "scripts/android_provider_probe/AndroidManifest.xml"),
            "-I",
            str(android_jar),
            "-o",
            str(unsigned),
        ]
    )
    command([str(jdk / "bin/jar.exe"), "uf", str(unsigned), "-C", str(dex), "classes.dex"])
    command([str(tools / "zipalign.exe"), "-f", "4", str(unsigned), str(aligned)])
    command(
        [
            str(tools / "apksigner.bat"),
            "sign",
            "--ks",
            str(Path.home() / ".android/debug.keystore"),
            "--ks-key-alias",
            "androiddebugkey",
            "--ks-pass",
            "pass:android",
            "--key-pass",
            "pass:android",
            "--out",
            str(signed),
            str(aligned),
        ]
    )
    command([str(tools / "apksigner.bat"), "verify", str(signed)])
    # Do not replace a preexisting package, and never install/uninstall the companion.
    command([*prefix, "install", "-t", str(signed)])
    try:
        extra = (
            []
            if bridge_action is None
            else ["-e", "bridge_action", bridge_action, "-e", "bridge_nonce", nonce]
        )
        return command(
            [
                *prefix,
                "shell",
                "am",
                "instrument",
                "--no-restart",
                "-w",
                "-e",
                "probe_index",
                str(probe_index),
                *extra,
                PROBE_PACKAGE + "/.ProbeInstrumentation",
            ]
        )
    finally:
        command([*prefix, "uninstall", PROBE_PACKAGE])


def run(serial, sdk, jdk, probe_index=None, bridge_action=None, nonce=None):
    adb = str(sdk / "platform-tools/adb.exe")
    prefix = [adb, "-s", serial]
    before = command([*prefix, "shell", "pidof", PACKAGE]).strip()
    sources = sorted((ROOT / "scripts/android_provider_probe").glob("*.java"))
    remote = f"/data/local/tmp/hub-sync-s0-{uuid4().hex}.jar"
    with tempfile.TemporaryDirectory(prefix="hub-provider-s0-") as directory:
        work = Path(directory)
        classes, dex = work / "classes", work / "dex"
        classes.mkdir()
        dex.mkdir()
        android_jar = sdk / "platforms/android-36/android.jar"
        command(
            [
                str(jdk / "bin/javac.exe"),
                "-encoding",
                "UTF-8",
                "-source",
                "8",
                "-target",
                "8",
                "-classpath",
                str(android_jar),
                "-d",
                str(classes),
                *(str(source) for source in sources),
            ]
        )
        compiled = work / "compiled.jar"
        command([str(jdk / "bin/jar.exe"), "cf", str(compiled), "-C", str(classes), "."])
        command(
            [
                str(sdk / "build-tools/36.0.0/d8.bat"),
                "--min-api",
                "28",
                "--lib",
                str(android_jar),
                "--output",
                str(dex),
                str(compiled),
            ]
        )
        if probe_index is not None:
            stdout = instrument(
                prefix, sdk, jdk, work, dex, android_jar, probe_index, bridge_action, nonce
            )
        else:
            helper = work / "probe.jar"
            command([str(jdk / "bin/jar.exe"), "cf", str(helper), "-C", str(dex), "classes.dex"])
            try:
                command([*prefix, "push", str(helper), remote])
                command([*prefix, "shell", "chmod", "444", remote])
                stdout = command(
                    [
                        *prefix,
                        "shell",
                        "run-as",
                        PACKAGE,
                        "env",
                        "CLASSPATH=" + remote,
                        "app_process",
                        "/",
                        "org.personalhub.syncprobe.ProviderProbe",
                    ]
                )
            finally:
                command([*prefix, "shell", "rm", "-f", remote])
        result = parse_report(stdout)
    after = command([*prefix, "shell", "pidof", PACKAGE]).strip()
    result["app_process_preserved"] = bool(before) and before == after
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--probe-index", type=int)
    parser.add_argument("--bridge-action", choices=("create", "check", "cleanup"))
    parser.add_argument("--nonce")
    args = parser.parse_args()
    if re.fullmatch(r"[A-Za-z0-9._:-]+", args.serial) is None:
        parser.error("invalid device serial")
    if args.probe_index is not None and args.probe_index < 0:
        parser.error("probe index must be nonnegative")
    if args.bridge_action and (
        args.probe_index is None
        or not args.nonce
        or re.fullmatch(r"[a-f0-9]{32}", args.nonce) is None
    ):
        parser.error("bridge verification requires a probe index and a 32-character hex nonce")
    sdk = Path(os.environ["ANDROID_HOME"])
    jdk = Path(os.environ["JAVA_HOME"])
    try:
        result = run(args.serial, sdk, jdk, args.probe_index, args.bridge_action, args.nonce)
        print(json.dumps(result, indent=2))
        ok = successful(result, probed=args.probe_index is not None and not args.bridge_action)
        if args.bridge_action:
            ok = ok and result.get("bridge_completed") is True
            if args.bridge_action == "cleanup":
                ok = ok and result.get("bridge_cleanup_verified") is True
        if not ok:
            raise SystemExit(1)
    except (RuntimeError, subprocess.TimeoutExpired, ValueError, OSError) as error:
        print(json.dumps({"status": "failed", "error_type": type(error).__name__}))
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
