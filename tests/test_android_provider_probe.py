"""Host-side safety gates for the scratch-only, no-restart phone diagnostic."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def probe():
    path = Path(__file__).parents[1] / "scripts/probe_android_sync_provider.py"
    spec = importlib.util.spec_from_file_location("android_provider_probe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_raw_framework_output_is_not_included_in_sanitized_report(probe):
    raw = 'framework: content://private/path\nINSTRUMENTATION_RESULT: stream=HUB_S0_JSON={"status":"ok"}\n'
    assert probe.parse_report(raw) == {"status": "ok"}
    for value in ("private error", 'HUB_S0_JSON={"status":"unknown"}', raw + raw):
        with pytest.raises(RuntimeError) as error:
            probe.parse_report(value)
        assert "content://" not in str(error.value) and "private error" not in str(error.value)


def test_command_failures_do_not_echo_paths_or_provider_errors(probe, monkeypatch):
    monkeypatch.setattr(
        probe.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=7, stdout="private", stderr="private"),
    )
    with pytest.raises(RuntimeError, match="exit 7") as error:
        probe.command(["tool", "private"])
    assert "private" not in str(error.value)


@pytest.mark.parametrize("interrupted", [False, True])
def test_diagnostic_targets_only_its_own_package_and_never_restarts(
    probe, tmp_path, monkeypatch, interrupted
):
    calls = []

    def command(args, **kwargs):
        calls.append(args)
        if "instrument" in args:
            assert "--no-restart" in args
            assert args[-1] == "org.personalhub.syncprobe/.ProbeInstrumentation"
            if interrupted:
                raise RuntimeError("synthetic interruption")
        return "synthetic result"

    monkeypatch.setattr(probe, "command", command)
    if interrupted:
        with pytest.raises(RuntimeError):
            probe.instrument(["adb"], tmp_path, tmp_path, tmp_path, tmp_path, tmp_path, 0)
    else:
        assert (
            probe.instrument(["adb"], tmp_path, tmp_path, tmp_path, tmp_path, tmp_path, 0)
            == "synthetic result"
        )
    assert calls[-1] == ["adb", "uninstall", "org.personalhub.syncprobe"]
    assert not any("force-stop" in call or "clear" in call for call in calls)
    assert not any(call[-1] == "org.personalhub.metrics" for call in calls)


def test_failed_install_does_not_uninstall_a_preexisting_package(probe, tmp_path, monkeypatch):
    calls = []

    def command(args, **kwargs):
        calls.append(args)
        if "install" in args:
            raise RuntimeError("already installed")
        return ""

    monkeypatch.setattr(probe, "command", command)
    with pytest.raises(RuntimeError):
        probe.instrument(["adb"], tmp_path, tmp_path, tmp_path, tmp_path, tmp_path, 0)
    assert not any("uninstall" in call or "instrument" in call for call in calls)


@pytest.mark.parametrize(
    "missing",
    [
        "app_process_preserved",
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
        "rename_succeeded",
        "rename_preserves_original_bytes",
    ],
)
def test_partial_probe_or_cleanup_is_not_reported_as_success(probe, missing):
    report = dict.fromkeys(
        [
            "app_process_preserved",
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
            "rename_succeeded",
            "rename_preserves_original_bytes",
            "file_supports_rename",
        ],
        True,
    )
    report["status"] = "ok"
    assert probe.successful(report, probed=True)
    report[missing] = False
    assert not probe.successful(report, probed=True)
    assert not probe.successful({"status": "failed", "app_process_preserved": True}, probed=False)
