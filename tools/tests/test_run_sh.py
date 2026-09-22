"""`tools/verify/run.sh verify`: trần số log cổng giữ trên host (NO-090), dọn hỏng không chặn cổng (NO-092).

Chạy bản chép của `run.sh` thật trong một repo git tạm, `docker` giả trên `PATH` ghi lại đối số:
kiểm đúng đoạn shell mà lượt cổng chạy, không dựng container.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

RUN_SH = Path(__file__).resolve().parents[2] / "tools" / "verify" / "run.sh"
BASH = shutil.which("bash") or "bash"
GIT = shutil.which("git") or "git"
LOG_KEEP = 20
"""Trần `VERIFY_LOG_KEEP` của `run.sh`: số log tối đa trong thư mục sau một lượt, tính cả log của lượt đó."""


@pytest.fixture
def worktree(tmp_path: Path) -> Path:
    """Repo git tạm (tên có dấu cách) chứa `tools/verify/run.sh` thật và một commit — `run.sh` đọc HEAD.

    `deploy/docker/verify.Dockerfile` chỉ cần tồn tại: `run.sh` băm nó (`VERIFY_DOCKERFILE_SHA`)
    trước khi phân việc, nội dung không ảnh hưởng tới hành vi các test ở đây.
    """
    root = tmp_path / "cây làm việc"
    (root / "tools" / "verify").mkdir(parents=True)
    shutil.copy2(RUN_SH, root / "tools" / "verify" / "run.sh")
    (root / "deploy" / "docker").mkdir(parents=True)
    (root / "deploy" / "docker" / "verify.Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    git = [GIT, "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([GIT, "init", "-q", str(root)], check=True)  # noqa: S603 — lệnh cố định trên thư mục tạm
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)  # noqa: S603 — như trên
    return root


def _fake_command(bin_dir: Path, name: str, body: str) -> None:
    """Lệnh `sh` giả `name` trong `bin_dir` — `_run_verify` đặt `bin_dir` trước `PATH` thật."""
    bin_dir.mkdir(exist_ok=True)
    command = bin_dir / name
    command.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    command.chmod(0o755)


def _run_verify(root: Path, bin_dir: Path) -> tuple[list[str], str]:
    """`bash run.sh verify` với `docker` giả (cùng lệnh giả khác đã đặt trong `bin_dir`); lượt phải thoát 0.

    Trả đối số `docker` nhận được (mỗi dòng một đối số) và stderr của `run.sh`.
    """
    calls = bin_dir / "docker-args"
    _fake_command(bin_dir, "docker", f'printf "%s\\n" "$@" > "{calls}"')
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    result = subprocess.run(  # noqa: S603 — bash + run.sh của repo tạm
        [BASH, str(root / "tools" / "verify" / "run.sh"), "verify"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return calls.read_text(encoding="utf-8").splitlines(), result.stderr


def _old_logs(log_dir: Path, count: int) -> list[str]:
    """`count` log cổng cũ trong `log_dir`, mtime tăng dần theo thứ tự tên trả về."""
    log_dir.mkdir(parents=True)
    names = [f"20260901T0000{i:02d}Z-{i:012x}.log" for i in range(count)]
    for i, name in enumerate(names):
        (log_dir / name).write_text("lượt cũ\n", encoding="utf-8")
        os.utime(log_dir / name, (1_700_000_000 + i, 1_700_000_000 + i))
    return names


@pytest.mark.parametrize("existing", [0, LOG_KEEP - 1, LOG_KEEP, LOG_KEEP + 3])
def test_verify_giữ_log_mới_nhất_dưới_trần(worktree: Path, tmp_path: Path, existing: int) -> None:
    """NO-090: trước lượt còn đúng `LOG_KEEP - 1` log mới nhất (theo mtime); file khác trong thư mục để nguyên."""
    log_dir = worktree / ".cache" / "src-out" / "verify"
    names = _old_logs(log_dir, existing)
    (log_dir / "ghi-chú.txt").write_text("không phải log\n", encoding="utf-8")

    args, _ = _run_verify(worktree, tmp_path / "bin")

    kept = names[max(0, existing - (LOG_KEEP - 1)) :]
    assert sorted(p.name for p in log_dir.iterdir()) == sorted([*kept, "ghi-chú.txt"])
    assert any(a.startswith("VERIFY_LOG_FILE=/src-out/verify/") for a in args)


def test_verify_vẫn_chạy_cổng_khi_dọn_log_cũ_hỏng(worktree: Path, tmp_path: Path) -> None:
    """NO-092: `rm` hỏng (log cũ bị giữ trên Windows: "Device or resource busy") chỉ để lại một dòng cảnh báo.

    Dọn log là việc phụ: `docker` vẫn được gọi, mã thoát là của cổng (0), log cũ còn nguyên.
    """
    log_dir = worktree / ".cache" / "src-out" / "verify"
    names = _old_logs(log_dir, LOG_KEEP)
    bin_dir = tmp_path / "bin"
    _fake_command(bin_dir, "rm", 'echo "rm: cannot remove $2: Device or resource busy" >&2; exit 1')

    args, stderr = _run_verify(worktree, bin_dir)

    assert any(a.startswith("VERIFY_LOG_FILE=/src-out/verify/") for a in args)
    assert "Device or resource busy" in stderr
    assert "dọn log cổng cũ hỏng" in stderr
    assert sorted(p.name for p in log_dir.iterdir()) == sorted(names)


def _run_run_sh(
    root: Path, bin_dir: Path, args: list[str], *, extra_env: dict[str, str] | None = None
) -> tuple[list[str], str, str]:
    """`bash run.sh <args>` với `docker`/`git worktree list` giả; lượt phải thoát 0.

    Trả (đối số `docker` nhận được ở lượt cuối — `image inspect` rồi `run --rm` cùng ghi vào một
    file, lượt cuối thắng, FIX-072 §2 mục 2 build-check), `VERIFY_SCOPE` mà `docker` thấy được kế
    thừa (`<unset>` nếu không đặt), stderr.
    """
    calls = bin_dir / "docker-args"
    scope_file = bin_dir / "docker-scope"
    _fake_command(
        bin_dir,
        "docker",
        f'printf "%s\\n" "$@" > "{calls}"\nprintf "%s" "${{VERIFY_SCOPE-<unset>}}" > "{scope_file}"',
    )
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    if extra_env:
        env.update(extra_env)
    result = subprocess.run(  # noqa: S603 — bash + run.sh của repo tạm
        [BASH, str(root / "tools" / "verify" / "run.sh"), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return (
        calls.read_text(encoding="utf-8").splitlines(),
        scope_file.read_text(encoding="utf-8"),
        result.stderr,
    )


def test_verify_full_đặt_verify_scope(worktree: Path, tmp_path: Path) -> None:
    """`--full` dịch thành `VERIFY_SCOPE=full` cho container (mục 4); không còn là đối số dòng lệnh."""
    args, scope, _ = _run_run_sh(worktree, tmp_path / "bin", ["verify", "--full"])

    assert scope == "full"
    assert "--full" not in args


def test_verify_không_cờ_không_đặt_verify_scope(worktree: Path, tmp_path: Path) -> None:
    """Không `--full`, người gọi chưa tự đặt `VERIFY_SCOPE` → để trống (FIX-071 tự suy mặc định)."""
    _, scope, _ = _run_run_sh(worktree, tmp_path / "bin", ["verify"])

    assert scope == "<unset>"


def test_verify_giữ_verify_scope_người_gọi_đã_đặt(worktree: Path, tmp_path: Path) -> None:
    """Người gọi tự đặt `VERIFY_SCOPE` trước (không `--full`) vẫn truyền qua container."""
    _, scope, _ = _run_run_sh(worktree, tmp_path / "bin", ["verify"], extra_env={"VERIFY_SCOPE": "custom-scope"})

    assert scope == "custom-scope"


def test_gc_chuẩn_hoá_tên_có_gạch_ngang_gạch_dưới_chữ_hoa(worktree: Path, tmp_path: Path) -> None:
    """NO-101: `tr -c 'a-z0-9_-\\n' '-'` cũ đảo `-`↔`\\n` trong tập ký tự (ngược thứ tự sắp xếp) nên
    `gc` luôn thoát khác 0 trước khi gọi `docker`, bất kể tên worktree. Giả `git worktree list` trả
    hai tên có `-`, `_`, chữ hoa; `gc` phải chuẩn hoá đúng rồi mới gọi `docker` (thoát 0).
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    real_git = shutil.which("git") or GIT
    fake_list_output = (
        "worktree /tmp/w/Foo_Bar-2\nHEAD abc\nbranch refs/heads/x\n\n"
        "worktree /tmp/w/Baz\nHEAD def\nbranch refs/heads/y\n\n"
    )
    output_file = bin_dir / "worktree-list-output.txt"
    output_file.write_text(fake_list_output, encoding="utf-8")
    git_script = bin_dir / "git"
    git_script.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "worktree" ] && [ "$2" = "list" ]; then\n'
        f'  cat "{output_file}"\n'
        "  exit 0\n"
        "fi\n"
        f'exec "{real_git}" "$@"\n',
        encoding="utf-8",
    )
    git_script.chmod(0o755)
    calls = bin_dir / "docker-args"
    _fake_command(bin_dir, "docker", f'printf "%s\\n" "$@" > "{calls}"')
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}

    result = subprocess.run(  # noqa: S603 — bash + run.sh của repo tạm
        [BASH, str(worktree / "tools" / "verify" / "run.sh"), "gc"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    args = calls.read_text(encoding="utf-8").splitlines()
    valid_names_arg = next(a for a in args if a.startswith("VERIFY_VALID_NAMES="))
    assert valid_names_arg == "VERIFY_VALID_NAMES=foo_bar-2,baz"
