"""Chấm bản nháp mái so với đáp án đọc bằng mắt `truth_review/roof_review.json` (NHA-10a, NHA-10h, §2.C Câu 8).

Chuyển từ `score_roof.py` ngoài repo, giữ nguyên luật chấm để số mới so được với số cũ:

- loại đúng: trùng loại thô (`flat` / `pitched` / `mixed`); dự đoán `unknown` hay vắng là "không trả lời"; đáp án
  `unknown` thì không chấm;
- cốt chân đúng: lệch không quá 0,2 m so với `base_level_m` **hoặc** `stair_tower_level_m`; cốt đỉnh: so `top_level_m`.

Thêm so với bản cũ: khoảng tin cậy Wilson 95 % của đúng/tổng, và hai mốc "trước" tính trên cùng tập bộ — không có mái,
luôn đoán mái bằng. Mốc thứ ba (bộ đoán nghiên cứu cũ) chấm bằng cách trỏ `--pred` vào thư mục `pred_roof` của nó.

NHA-10h thêm, không đổi số cũ: phân bố |dự đoán - đáp án| (m) của cốt chân và cốt đỉnh trên các câu đã trả lời (số
câu, trung vị, P90), và recall mái dốc tách khỏi accuracy (trường `pitched`: trong các bộ đáp án dốc hay hỗn hợp, bao
nhiêu bộ được đoán dốc hay hỗn hợp) — Câu 8 đòi báo riêng vì mái bằng chiếm đa số nên accuracy che mất mái dốc.

NHA-33: `--part all` chấm dev + test gộp thành một nhóm (khoá `all/all`, `all/sure`; NO-638), thay script ngoài repo.

CLI: `BENCH_MUC3_ROOT=... python -X utf8 -m tools.bench.muc3.roof --pred <thư mục> [--part dev|test|all]
[--split-file <tệp>] [--roof-truth <tệp>] [--json <tệp>]`.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

from tools.bench.muc3.config import muc3_root
from tools.bench.muc3.io import load_json
from tools.bench.muc3.metrics import Json, wilson
from tools.bench.muc3.report import fmt_wilson

TOL_M: Final = 0.2
FIELDS: Final = ("type", "base", "top")
LEVELS: Final = ("base", "top")
"""Trường là cốt (m): có phân bố sai số."""
PITCHED: Final = frozenset({"pitched", "mixed"})
"""Loại thô có phần mái dốc; recall mái dốc đếm trúng khi cả đáp án lẫn dự đoán thuộc tập này."""
CONFIDENT: Final = (0.9, 0.7)
"""Mốc độ chắc để đếm "sai mà chắc" (quy ước ở `SCHEMA.md`)."""
POOLED: Final = ("dev", "test")
"""Các phần mà `--part all` gộp; cũng là các phần mặc định khi không chọn `--part`."""
_BASELINES: Final[Mapping[str, Json]] = {"none": {}, "always_flat": {"type": "flat", "confidence": 0.0}}

type Verdict = tuple[bool, bool, float, float | None]
"""Một trường của một bộ: (có trả lời, đúng, độ chắc, sai số m so với đáp án gần nhất — chỉ cốt đã trả lời)."""


def draft_of(pred: Json | None) -> Json:
    """Bản nháp mái trong một tệp dự đoán: khoá `roof` (đường sản phẩm), hoặc cả tệp (thư mục `pred_roof` cũ)."""
    if pred is None:
        return {}
    return (pred["roof"] or {}) if "roof" in pred else pred


def _level(refs: Sequence[float], value: object, confidence: float) -> Verdict:
    """Phán một cốt (m) so với các đáp án chấp nhận được; không phải số hữu hạn (kể cả NaN, ±inf) là "không trả lời".

    Sai số là khoảng cách tới đáp án gần nhất, nên "đúng" và "sai số <= 0,2 m" luôn trùng nhau.
    """
    if not isinstance(value, int | float) or not math.isfinite(value):
        return False, False, confidence, None
    error = min(abs(value - ref) for ref in refs)
    return True, error <= TOL_M, confidence, error


def judge(ref: Json, draft: Json) -> dict[str, Verdict]:
    """Phán từng trường của một bộ; trường vắng khỏi kết quả là trường đáp án không có giá trị.

    `pitched` chỉ có khi đáp án dốc hay hỗn hợp: trúng khi dự đoán cũng dốc hay hỗn hợp (gọi đúng "có mái dốc" dù
    sai loại); không trả lời là trượt.
    """
    out: dict[str, Verdict] = {}
    sure_type = draft.get("confidence") or 0
    answered = draft.get("type") not in (None, "unknown")
    if ref.get("type") not in (None, "unknown"):
        out["type"] = (answered, answered and draft["type"] == ref["type"], sure_type, None)
    if ref.get("type") in PITCHED:
        guess = draft.get("type")
        out["pitched"] = (answered, isinstance(guess, str) and guess in PITCHED, sure_type, None)
    sure = draft.get("level_confidence") or 0
    if ref.get("base_level_m") is not None:
        bases = [level for level in (ref["base_level_m"], ref.get("stair_tower_level_m")) if level is not None]
        out["base"] = _level(bases, draft.get("base_level_m"), sure)
    if ref.get("top_level_m") is not None:
        out["top"] = _level([ref["top_level_m"]], draft.get("top_level_m"), sure)
    return out


def spread(errors: Sequence[float]) -> Json:
    """Phân bố sai số: `{n, median, p90}`; rỗng thì hai số là `None`.

    P90 theo bậc gần nhất (phần tử thứ ceil(0,9·n) sau khi xếp tăng): với vài chục câu nó luôn là một sai số có thật,
    không phải số nội suy giữa hai bộ.
    """
    if not errors:
        return {"n": 0, "median": None, "p90": None}
    ordered = sorted(errors)
    return {"n": len(ordered), "median": statistics.median(ordered), "p90": ordered[math.ceil(0.9 * len(ordered)) - 1]}


def tally(rows: Sequence[Mapping[str, Verdict]]) -> Json:
    """Gộp phán quyết của nhiều bộ: mỗi trường đúng / có trả lời / tổng, Wilson của đúng/tổng, và `[sai, số câu]`
    trong các câu trả lời có độ chắc đạt từng mốc `CONFIDENT`; trường cốt thêm `error_m` (`spread` của câu đã trả
    lời); `pitched` là recall mái dốc (đúng/tổng)."""
    out: Json = {}
    for name in (*FIELDS, "pitched"):
        seen = [row[name] for row in rows if name in row]
        answers = [verdict for verdict in seen if verdict[0]]
        correct = sum(1 for verdict in answers if verdict[1])
        out[name] = {
            "correct": correct,
            "answered": len(answers),
            "total": len(seen),
            "wilson": wilson(correct, len(seen)),
            "wrong_at": {
                str(mark): [
                    sum(1 for verdict in answers if verdict[2] >= mark and not verdict[1]),
                    sum(1 for verdict in answers if verdict[2] >= mark),
                ]
                for mark in CONFIDENT
            },
        }
        if name in LEVELS:
            out[name]["error_m"] = spread([verdict[3] for verdict in answers if verdict[3] is not None])
    return out


def part_sets(split: Json, part: str) -> set[str]:
    """Các bộ của một phần trong `split.json`; `all` là hợp các phần `POOLED`. Phần vắng là rỗng."""
    return {name for p in (POOLED if part == "all" else (part,)) for name in split.get(p) or []}


def run(pred_dir: Path, refs: Sequence[Json], split: Json, parts: Sequence[str]) -> Json:
    """Báo cáo `{"<phần>/<all|sure>": {sets, missing, fields, baselines}}` cho các bộ có đáp án mái thuộc từng phần
    (`part_sets`: phần `all` là dev + test gộp).

    `sure` là các bộ người gắn nhãn đánh dấu chắc. Bộ thiếu tệp dự đoán, hay tệp hỏng, tính là "không trả lời" và được
    đếm ở `missing`: một lượt dự đoán ghi dở không được trông như mô hình ít trả lời đi.
    """
    report: Json = {}
    for part in parts:
        chosen_sets = part_sets(split, part)
        members = [ref for ref in refs if ref["set"] in chosen_sets]
        for label, chosen in (("all", members), ("sure", [ref for ref in members if ref.get("sure")])):
            preds = [load_json(pred_dir / f"{ref['set']}.json") for ref in chosen]
            drafts = [draft_of(pred) for pred in preds]
            report[f"{part}/{label}"] = {
                "sets": len(chosen),
                "missing": sum(1 for pred in preds if pred is None),
                "fields": tally([judge(ref, draft) for ref, draft in zip(chosen, drafts, strict=True)]),
                "baselines": {name: tally([judge(ref, fixed) for ref in chosen]) for name, fixed in _BASELINES.items()},
            }
    return report


def _errors(cell: Json) -> str:
    """Một cốt thành `n=k trung vị a P90 b` (m, hai chữ số); không có câu trả lời thì chỉ `n=0`."""
    dist = cell["error_m"]
    return f"n={dist['n']}" + ("" if not dist["n"] else f" trung vị {dist['median']:.2f} P90 {dist['p90']:.2f}")


def render(report: Json) -> str:
    """Bảng chữ: mỗi nhóm một khối; mỗi trường `đúng/trả lời/tổng [Wilson]` và số sai trong câu trả lời chắc.

    Hai dòng NHA-10h nằm cuối khối, sau mọi dòng cũ (dòng cũ giữ nguyên từng ký tự): phân bố sai số cốt, recall mái
    dốc của dự đoán cạnh hai mốc "trước".
    """
    lines: list[str] = []
    for key, block in report.items():
        part, label = key.split("/")
        size = f"{block['sets']} bộ, {block['missing']} không đọc được dự đoán"
        lines.append(f"{part} {label} ({size})  đúng/trả lời/tổng [Wilson 95 % của đúng/tổng]")
        for name in FIELDS:
            cell = block["fields"][name]
            wrong = "   ".join(f"sai@{mark} {bad}/{n}" for mark, (bad, n) in cell["wrong_at"].items())
            counts = f"{cell['correct']}/{cell['answered']}/{cell['total']}"
            lines.append(f"  {name:5s} {counts} {fmt_wilson(cell['wilson'])}   {wrong}")
        none, flat = (block["baselines"][name]["type"] for name in ("none", "always_flat"))
        lines.append(
            f"  mốc trước — không có mái: type {none['correct']}/{none['total']}"
            f" · luôn mái bằng: type {flat['correct']}/{flat['total']} {fmt_wilson(flat['wilson'])}"
        )
        fields = block["fields"]
        lines.append(
            f"  sai số cốt |dự đoán - đáp án| (m): base {_errors(fields['base'])} · top {_errors(fields['top'])}"
        )
        baselines = block["baselines"]
        hit, none, flat = fields["pitched"], baselines["none"]["pitched"], baselines["always_flat"]["pitched"]
        lines.append(
            f"  recall mái dốc (đáp án dốc/hỗn hợp, đoán dốc/hỗn hợp): {hit['correct']}/{hit['total']}"
            f" {fmt_wilson(hit['wilson'])} · mốc không có mái {none['correct']}/{none['total']}"
            f" · luôn mái bằng {flat['correct']}/{flat['total']}"
        )
    return "\n".join(lines)


def load_refs(path: Path) -> list[Json] | None:
    """Đáp án mái: một danh sách object có `set`; không đọc được hoặc sai hình thì `None`."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, list) or not all(isinstance(ref, dict) and "set" in ref for ref in data):
        return None
    return data


def main(argv: Sequence[str] | None = None) -> int:
    """Chấm một thư mục dự đoán; trả 0, hoặc 2 khi không đọc được `split.json` hay tệp đáp án mái."""
    ap = argparse.ArgumentParser(prog="python -m tools.bench.muc3.roof", description=__doc__)
    ap.add_argument("--pred", type=Path, required=True, help="thư mục dự đoán, mỗi bộ một <bộ>.json")
    ap.add_argument("--part", choices=(*POOLED, "all"), help="một phần, hay all = dev + test gộp; mặc định dev và test")
    ap.add_argument("--split-file", type=Path, help="mặc định <BENCH_MUC3_ROOT>/split.json")
    ap.add_argument("--roof-truth", type=Path, help="mặc định <BENCH_MUC3_ROOT>/truth_review/roof_review.json")
    ap.add_argument("--json", type=Path, help="ghi báo cáo đầy đủ ra tệp JSON")
    a = ap.parse_args(argv)
    root = muc3_root()
    split_path = a.split_file or root / "split.json"
    truth_path = a.roof_truth or root / "truth_review" / "roof_review.json"
    split, refs = load_json(split_path), load_refs(truth_path)
    if split is None or refs is None:
        sys.stderr.write(f"không đọc được {split_path if split is None else truth_path}\n")
        return 2
    report = run(a.pred, refs, split, [a.part] if a.part else list(POOLED))
    sys.stdout.write(render(report) + "\n")
    if a.json:
        a.json.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
