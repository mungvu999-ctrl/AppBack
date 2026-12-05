"""Dòng lệnh Blender của bộ thực thi kế hoạch."""

from pathlib import Path

from apps.worker.model_export.blender import COMPILE_SCRIPT, blender_argv


def test_blender_argv__background_factory_exit_code_and_three_paths() -> None:
    """Blender nền, không addon người dùng, lỗi Python → mã 1, 4 luồng; sau `--` đúng ba đường plan/gói/thư mục ra."""
    argv = blender_argv("/opt/blender", Path("/w/plan.json"), Path("/w/pack"), Path("/w/out"))
    assert argv[:7] == ["/opt/blender", "-b", "--factory-startup", "--python-exit-code", "1", "-t", "4"]
    assert argv[7:9] == ["-P", str(COMPILE_SCRIPT)]
    assert argv[argv.index("--") + 1 :] == ["/w/plan.json", "/w/pack", "/w/out"]
    assert COMPILE_SCRIPT.name == "compile_plan.bpy"
    assert COMPILE_SCRIPT.is_file()
