"""Test `deploy/scripts/seed_models.sh` và `deploy/models/manifest.json` (K-40).

Registry giả là máy chủ HTTP có trạng thái (khác `HttpStub` tĩnh): nhận multipart N26, đổi trạng thái đánh giá,
nhận PUT N24 và ghi lại mọi lời gọi để kiểm "chạy hai lần, lần hai không ghi".
"""

from __future__ import annotations

import hashlib
import json
import re
import tarfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from deploy.scripts.tests.support import REPO_ROOT, run_script

SCRIPT = REPO_ROOT / "deploy" / "scripts" / "seed_models.sh"
BUNDLE = REPO_ROOT / "deploy" / "scripts" / "bundle.sh"
MANIFEST = REPO_ROOT / "deploy" / "models" / "manifest.json"
FAMILIES = ("wallSegmentation", "openingAndFurnitureDetection", "dimensionReading")
WEIGHTS = b"\x08\x01\x12\x06trongso\x00"
SHA = hashlib.sha256(WEIGHTS).hexdigest()
TOKEN = "tok-quan-tri"  # noqa: S105 - token giả của test


class FakeRegistry:
    """Registry giả: `versions`, `families`, `calls` `(phương thức, đường dẫn)`, `uploads` (metadata đã nhận)."""

    def __init__(self, eval_status: str = "completed") -> None:
        self.eval_status = eval_status
        self.versions: list[dict[str, str]] = []
        self.families: dict[str, dict[str, Any]] = {f: {"revision": 0, "active": ""} for f in FAMILIES}
        self.calls: list[tuple[str, str]] = []
        self.uploads: list[dict[str, str]] = []
        self.auth: set[str] = set()
        self.url = ""

    def writes(self) -> list[tuple[str, str]]:
        """Chỉ lời gọi ghi (POST/PUT)."""
        return [c for c in self.calls if c[0] in ("POST", "PUT")]

    def add(self, family: str, sha: str, status: str = "completed") -> str:
        """Thêm sẵn một bản vào registry; trả id."""
        version_id = f"mdl_{len(self.versions) + 1:04d}"
        self.versions.append({"id": version_id, "family": family, "sha": sha, "status": status})
        return version_id

    def _version_json(self, v: dict[str, str]) -> str:
        return json.dumps(
            {
                "checksumSha256": v["sha"],
                "evaluationStatus": v["status"],
                "family": v["family"],
                "id": v["id"],
                "label": "x",
                "weightsFormat": "onnx",
            },
            separators=(",", ":"),
        )

    def _family_json(self, name: str) -> str:
        state = self.families[name]
        body: dict[str, object] = {"family": name, "revision": state["revision"]}
        if state["active"]:
            body["activeVersionId"] = state["active"]
        return json.dumps(body, separators=(",", ":"))

    def handler(self) -> type[BaseHTTPRequestHandler]:
        """Lớp xử lý đóng gói `self`."""
        reg = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, status: int, body: str) -> None:
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _read(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def _note(self, method: str) -> str:
                path = urlparse(self.path)
                reg.calls.append((method, path.path))
                reg.auth.add(self.headers.get("Authorization", ""))
                return path.path

            def do_GET(self) -> None:
                path = self._note("GET")
                query = parse_qs(urlparse(self.path).query)
                prefix = "/api/admin/ml/"
                if path == prefix + "model-versions":
                    fam = query.get("family", [""])[0]
                    items = [reg._version_json(v) for v in reg.versions if v["family"] == fam]
                    self._reply(200, '{"items":[' + ",".join(items) + "]}")
                elif path.startswith(prefix + "model-versions/"):
                    found = [v for v in reg.versions if v["id"] == path.rsplit("/", 1)[1]]
                    self._reply(200, reg._version_json(found[0])) if found else self._reply(404, "{}")
                elif path == prefix + "model-families":
                    self._reply(200, '{"items":[' + ",".join(reg._family_json(f) for f in FAMILIES) + "]}")
                else:
                    self._reply(404, "{}")

            def do_POST(self) -> None:
                path = self._note("POST")
                raw = self._read()
                match = re.search(rb'name="metadata".*?\r\n\r\n(\{.*?\})\r\n', raw, re.S)
                assert path == "/api/admin/ml/model-versions"
                assert match
                meta = json.loads(match.group(1))
                reg.uploads.append(meta)
                assert WEIGHTS in raw
                reg.add(meta["family"], meta["checksumSha256"], reg.eval_status)
                self._reply(201, reg._version_json(reg.versions[-1]))

            def do_PUT(self) -> None:
                path = self._note("PUT")
                body = json.loads(self._read())
                family = path.split("/")[-2]
                state = reg.families[family]
                if body["baseVersion"] != state["revision"]:
                    self._reply(409, "{}")
                    return
                state["active"] = body["body"]["versionId"]
                state["revision"] += 1
                self._reply(200, reg._family_json(family))

            def log_message(self, format: str, *args: object) -> None:
                """Im lặng."""

        return Handler


@contextmanager
def registry(eval_status: str = "completed") -> Iterator[FakeRegistry]:
    """Bật registry giả trên cổng ngẫu nhiên."""
    reg = FakeRegistry(eval_status)
    server = ThreadingHTTPServer(("127.0.0.1", 0), reg.handler())
    reg.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield reg
    finally:
        server.shutdown()
        server.server_close()


def model_line(path: Path, sha: str = SHA, family: str = "wallSegmentation", active: bool = True) -> str:
    """Một dòng model của manifest, trỏ `file://` tới `path`."""
    flag = "true" if active else "false"
    return (
        f'    {{"family": "{family}", "label": "mo hinh thu", "sha256": "{sha}", "weightsFormat": "onnx", '
        f'"source": "{path.as_uri()}", "license": "test", "active": {flag}}}'
    )


def write_manifest(tmp_path: Path, *lines: str) -> Path:
    """Manifest hợp lệ gồm các dòng model."""
    path = tmp_path / "manifest.json"
    path.write_text('{\n  "schemaVersion": 1,\n  "models": [\n' + ",\n".join(lines) + "\n  ]\n}\n", encoding="utf-8")
    return path


@pytest.fixture
def weights(tmp_path: Path) -> Path:
    """Tệp trọng số nguồn."""
    path = tmp_path / "w.onnx"
    path.write_bytes(WEIGHTS)
    return path


def seed(tmp_path: Path, manifest: Path, reg: FakeRegistry, *args: str, token: str | None = TOKEN) -> SimpleNamespace:
    """Chạy seed_models.sh với registry giả; trả (returncode, stdout, stderr)."""
    env = {
        "APPBACK_BASE_URL": reg.url,
        "APPBACK_ENV_FILE": str(tmp_path / "khong-co.env"),
        "SEED_POLL_S": "0",
        "SEED_EVAL_TIMEOUT_S": "2",
        "APPBACK_ADMIN_TOKEN": token or "",
    }
    result = run_script(SCRIPT, [*args, str(manifest)], env=env)
    return SimpleNamespace(code=result.returncode, out=result.stdout, err=result.stderr)


def test_committed_manifest_is_valid_and_empty_by_default() -> None:
    """Manifest trong repo: JSON hợp lệ; mặc định không nạp gì (K-17c chưa chọn bản chính thức)."""
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["schemaVersion"] == 1
    assert data["models"] == [] or all(
        {"family", "label", "sha256", "weightsFormat", "source", "license", "active"} <= set(m) for m in data["models"]
    )
    assert b"\r" not in MANIFEST.read_bytes()


def test_committed_manifest_models_are_one_per_line_for_the_bash_reader() -> None:
    """Bash đọc từng dòng: mỗi model đúng một dòng, nhãn không có `"` hay `\\`, sha 64 hex, họ hợp lệ."""
    text = MANIFEST.read_text(encoding="utf-8")
    models = json.loads(text)["models"]
    lines = [ln for ln in text.splitlines() if '"family"' in ln]
    assert len(lines) == len(models)
    for model in models:
        assert re.fullmatch(r"[0-9a-f]{64}", model["sha256"])
        assert model["family"] in FAMILIES
        assert '"' not in model["label"]
        assert "\\" not in model["label"]


def test_empty_manifest_does_nothing_and_needs_no_token(tmp_path: Path) -> None:
    """`"models": []` -> thoát 0, không gọi mạng, không đòi token (mặc định = trọng số ghim trong ảnh ml)."""
    with registry() as reg:
        result = seed(tmp_path, MANIFEST, reg, token=None)
    assert (result.code, reg.calls) == (0, [])
    assert "không có model" in result.out


def test_missing_token_exits_two(tmp_path: Path, weights: Path) -> None:
    """Có model mà thiếu token -> thoát 2, chưa gọi gì."""
    with registry() as reg:
        result = seed(tmp_path, write_manifest(tmp_path, model_line(weights)), reg, token=None)
    assert (result.code, reg.calls) == (2, [])
    assert "APPBACK_ADMIN_TOKEN" in result.err


def test_seed_uploads_waits_and_activates_then_second_run_writes_nothing(tmp_path: Path, weights: Path) -> None:
    """Lần một: tải lên đúng metadata, chờ completed, PUT active với baseVersion hiện tại. Lần hai: không ghi."""
    manifest = write_manifest(tmp_path, model_line(weights))
    with registry() as reg:
        first = seed(tmp_path, manifest, reg)
        assert first.code == 0, first.err
        assert [m for m, _ in reg.writes()] == ["POST", "PUT"]
        assert reg.uploads == [
            {"checksumSha256": SHA, "family": "wallSegmentation", "label": "mo hinh thu", "weightsFormat": "onnx"}
        ]
        assert reg.families["wallSegmentation"] == {"revision": 1, "active": "mdl_0001"}
        writes_after_first = len(reg.writes())

        second = seed(tmp_path, manifest, reg)
        assert second.code == 0, second.err
        assert len(reg.writes()) == writes_after_first
        assert "đã active, không ghi" in second.out
        assert reg.auth == {f"Bearer {TOKEN}"}


def test_token_is_not_printed(tmp_path: Path, weights: Path) -> None:
    """Token không xuất hiện trong stdout/stderr (chỉ đi qua tệp header)."""
    with registry() as reg:
        result = seed(tmp_path, write_manifest(tmp_path, model_line(weights)), reg)
    assert TOKEN not in result.out + result.err


def test_sha_mismatch_exits_one_before_any_write(tmp_path: Path, weights: Path) -> None:
    """Tệp tải về lệch sha manifest -> thoát 1, không POST, không PUT."""
    manifest = write_manifest(tmp_path, model_line(weights, sha="a" * 64))
    with registry() as reg:
        result = seed(tmp_path, manifest, reg)
    assert result.code == 1
    assert reg.writes() == []
    assert "manifest ghi " + "a" * 64 in result.err


def test_failed_evaluation_exits_one_without_activating(tmp_path: Path, weights: Path) -> None:
    """Đánh giá `failed` -> thoát 1; bản đã tải lên nhưng KHÔNG PUT active (không nửa vời)."""
    with registry("failed") as reg:
        result = seed(tmp_path, write_manifest(tmp_path, model_line(weights)), reg)
    assert result.code == 1
    assert [m for m, _ in reg.writes()] == ["POST"]
    assert reg.families["wallSegmentation"]["active"] == ""


def test_evaluation_timeout_exits_one_without_activating(tmp_path: Path, weights: Path) -> None:
    """Đánh giá treo `pending` quá hạn -> thoát 1, không kích hoạt."""
    with registry("pending") as reg:
        result = seed(tmp_path, write_manifest(tmp_path, model_line(weights)), reg)
    assert result.code == 1
    assert [m for m, _ in reg.writes()] == ["POST"]
    assert "chờ đánh giá" in result.err


def test_existing_failed_version_is_not_reuploaded_or_activated(tmp_path: Path, weights: Path) -> None:
    """Registry đã có bản cùng sha nhưng `failed` -> thoát 1, không tải lên lại, không PUT."""
    with registry() as reg:
        reg.add("wallSegmentation", SHA, "failed")
        result = seed(tmp_path, write_manifest(tmp_path, model_line(weights)), reg)
    assert result.code == 1
    assert reg.writes() == []


def test_not_active_entry_is_uploaded_but_not_activated(tmp_path: Path, weights: Path) -> None:
    """`"active": false` -> chỉ nạp vào registry, không PUT."""
    with registry() as reg:
        result = seed(tmp_path, write_manifest(tmp_path, model_line(weights, active=False)), reg)
    assert result.code == 0, result.err
    assert [m for m, _ in reg.writes()] == ["POST"]


def test_check_reports_missing_then_mismatch_then_ok(tmp_path: Path, weights: Path) -> None:
    """`--check` chỉ đọc: THIẾU (registry chưa có), LỆCH (active là bản khác), rồi đạt sau seed."""
    manifest = write_manifest(tmp_path, model_line(weights))
    with registry() as reg:
        missing = seed(tmp_path, manifest, reg, "--check")
        assert (missing.code, "THIẾU" in missing.out) == (1, True)

        other = reg.add("wallSegmentation", "b" * 64)
        reg.families["wallSegmentation"] = {"revision": 3, "active": other}
        reg.add("wallSegmentation", SHA)
        drift = seed(tmp_path, manifest, reg, "--check")
        assert (drift.code, "LỆCH" in drift.out) == (1, True)

        reg.families["wallSegmentation"]["active"] = "mdl_0002"
        ok = seed(tmp_path, manifest, reg, "--check")
        assert ok.code == 0, ok.out
        assert reg.writes() == []


def test_bad_manifest_entries_are_rejected(tmp_path: Path, weights: Path) -> None:
    """Họ lạ, sha sai mẫu -> thoát 1 trước mọi lời gọi ghi."""
    with registry() as reg:
        bad_family = seed(tmp_path, write_manifest(tmp_path, model_line(weights, family="khac")), reg)
        bad_sha = seed(tmp_path, write_manifest(tmp_path, model_line(weights, sha="xyz")), reg)
    assert (bad_family.code, bad_sha.code) == (1, 1)
    assert reg.writes() == []


def test_bundle_ships_the_manifest_and_the_seed_script(tmp_path: Path) -> None:
    """Bó phát hành mang `deploy/models/manifest.json` và `seed_models.sh` lên máy đích (deploy.sh đọc từ bó)."""
    out = tmp_path / "bundle.tar.gz"
    result = run_script(BUNDLE, [str(out)])
    assert result.returncode == 0, result.stderr
    with tarfile.open(out) as tar:
        names = set(tar.getnames())
    assert {"deploy/models/manifest.json", "deploy/scripts/seed_models.sh"} <= names
