"""Sinh bảng âm tiết va chạm TCVN3/VNI cho lớp chữ PDF (NO-855): `packages/domain/drawing_set/legacy_collisions.py`.

Âm tiết va chạm (`collides`): chuỗi là âm tiết Việt hợp lệ khi đọc thẳng **và** khi giải theo TCVN3 hay VNI ra
từ khác (`cã` = có, `sè` = số, `soá` = số). Luật chính tả (`is_syllable`) không quyết được chiều nào; tần suất trên
chữ CAD thật thì quyết được. Mỗi chuỗi DXF được gán nhãn bằng chính bộ giải mã DXF của repo (`decode_legacy` với phiếu
bảng mã đa số của tệp: có bằng chứng của các từ khác cùng tệp, mạnh hơn nhiều so với một từ đứng riêng trong PDF).
Lần gặp "cần giải mã" = từ va chạm trong chuỗi mã cũ mà bản giải mã đổi nó thành từ khác; lần gặp "giữ" = từ va chạm
trong chuỗi Unicode. Một âm tiết vào bảng "ưu tiên giải mã" khi tỉ lệ "cần giải mã" trên số từ chữ mã cũ lớn hơn tỉ
lệ "giữ" trên số từ chữ Unicode (tỉ số khả năng, không phụ thuộc tỉ lệ tệp cũ/mới của bộ DXF) và gặp ít nhất
`MIN_LEGACY_HITS` lần. Âm tiết chưa gặp giữ hành vi cũ (giữ chữ).

Dữ liệu nguồn (DXF của bên thứ ba) **không vào repo**; chỉ bảng kết quả vào. Chạy lại:
`python -m tools.legacy_collisions --out packages/domain/drawing_set/legacy_collisions.py <thư mục DXF>…
[--eval <thư mục DXF giữ riêng>…]` (cần Python của repo; máy Windows chạy trong ảnh `appback-verify`).
"""

import argparse
import collections
import itertools
import re
import sys
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal

from packages.domain.drawing_set.legacy_text import (
    _CODAS,
    _ONSETS,
    _OPEN_TONE,
    _TONES,
    TCVN3,
    TCVN3_UPPER_ONLY,
    collides,
    decode_legacy,
    detect_encoding,
    is_syllable,
    same_word,
)

MIN_LEGACY_HITS: Final = 2
"""Ít nhất hai lần gặp trong chữ mã cũ mới vào bảng: một lần lẻ có thể là nhãn sai của bộ giải mã DXF."""
_CODA_CHOICES: Final = ("", "c", "ch", "m", "n", "ng", "nh", "p", "t")
_WORD: Final = re.compile(rf"(?:[^\W\d_]|[{re.escape(''.join(TCVN3) + ''.join(TCVN3_UPPER_ONLY))}])+")
"""Cùng cách cắt từ của `packages/vision/preprocess/pdf_text._WORD` (chữ cái hay mã TCVN3 liền nhau)."""
_ESCAPE: Final = re.compile(r"\\U\+([0-9A-Fa-f]{4})")
_MTEXT_CODES: Final = re.compile(r"\\[A-Za-z][^;\\]*;|\\[PpNn~]|[{}]")
_VERSION: Final = re.compile(rb"\$ACADVER\r?\n\s*1\r?\n(AC\d+)")


def syllables() -> frozenset[str]:
    """Mọi âm tiết hợp lệ theo `is_syllable` (chữ thường NFC), dựng từ bảng phụ âm đầu/vần/phụ âm cuối của nó."""
    groups = sorted(set(_OPEN_TONE) | set(_CODAS))
    found: set[str] = set()
    for onset, group, coda in itertools.product(_ONSETS, groups, _CODA_CHOICES):
        plain = onset + group + coda
        for tone, at in itertools.product(_TONES, range(len(onset), len(onset) + len(group))):
            word = unicodedata.normalize("NFC", plain[: at + 1] + tone + plain[at + 1 :])
            if is_syllable(word):
                found.add(word)
        if is_syllable(plain):
            found.add(plain)
    return frozenset(found)


def collisions(candidates: Iterable[str]) -> frozenset[str]:
    """Âm tiết (chữ thường) mà một cách viết thường/hoa đầu/hoa hết va chạm (`collides`): khoá của bảng."""
    return frozenset(w for w in candidates if any(collides(v) for v in (w, w.capitalize(), w.upper())))


def dxf_texts(path: Path) -> list[str]:
    """Chuỗi chữ (mã nhóm 1/3 của TEXT, MTEXT, ATTRIB…) có ký tự ngoài ASCII của một tệp DXF, đã bỏ mã định dạng MTEXT.

    DXF từ AC1021 (2007) là UTF-8; cũ hơn là trang mã ANSI (cp1252) với thoát `\\U+XXXX` — chữ VNI/TCVN3 nằm ở đây.
    """
    raw = path.read_bytes()
    version = _VERSION.search(raw)
    codec = "utf-8" if version and version.group(1) >= b"AC1021" else "cp1252"
    lines = raw.decode(codec, errors="replace").splitlines()
    texts = []
    for code, value in zip(lines[::2], lines[1::2], strict=False):
        if code.strip() in ("1", "3"):
            text = _MTEXT_CODES.sub(" ", _ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), value))
            if not text.isascii():
                texts.append(text)
    return texts


@dataclass
class Counts:
    """Lần gặp từng âm tiết va chạm — `legacy`: cần giải mã, `unicode`: giữ — và tổng số từ theo nhãn chuỗi."""

    legacy: collections.Counter[str] = field(default_factory=collections.Counter)
    unicode: collections.Counter[str] = field(default_factory=collections.Counter)
    legacy_words: int = 0
    unicode_words: int = 0


def _file_preference(texts: Sequence[str]) -> Literal["vni", "tcvn3"] | None:
    """Bảng mã cũ chiếm đa số trong tệp (phiếu `prefer` của `decode_legacy`); tệp không có chữ mã cũ → `None`."""
    votes: collections.Counter[Literal["vni", "tcvn3"]] = collections.Counter()
    for encoding in map(detect_encoding, texts):
        if encoding == "vni" or encoding == "tcvn3":
            votes[encoding] += 1
    return votes.most_common(1)[0][0] if votes else None


def count(paths: Iterable[Path], keys: frozenset[str]) -> Counts:
    """Đếm âm tiết va chạm trong chữ DXF; nhãn của chuỗi = `decode_legacy` (phiếu đa số của tệp) có đổi nó không.

    Chỉ đếm lần gặp mà đúng cách viết đó va chạm (`collides`: `DÙNG` thì không). Trong chuỗi mã cũ, từ thứ i ghép
    với từ thứ i của bản giải mã (đo trên 31 930 chuỗi mã cũ thật: số từ không bao giờ đổi; đổi thì `zip` báo lỗi)
    và chỉ tính "cần giải mã" khi bản giải mã là từ khác (`same_word`): từ giải ra chính nó giữ cũng đúng.
    """
    counts = Counts()
    for path in paths:
        texts = dxf_texts(path)
        prefer = _file_preference(texts)
        for text in texts:
            nfc = unicodedata.normalize("NFC", text)
            decoded = unicodedata.normalize("NFC", decode_legacy(text, prefer=prefer))
            words = _WORD.findall(nfc)
            hits = [w for w in words if w.lower() in keys and collides(w)]
            if decoded == nfc:
                counts.unicode.update(w.lower() for w in hits)
                counts.unicode_words += len(words)
                continue
            pairs = zip(words, _WORD.findall(decoded), strict=True)
            counts.legacy.update(w.lower() for w, d in pairs if w in hits and not same_word(w, d))
            counts.legacy_words += len(words)
    return counts


def preferred(counts: Counts) -> frozenset[str]:
    """Âm tiết ưu tiên giải mã: >= `MIN_LEGACY_HITS` lần trong chữ mã cũ và tỉ lệ ở đó lớn hơn tỉ lệ trong chữ Unicode.

    Tỉ lệ Unicode cộng một (làm trơn): âm tiết chưa gặp ở chữ Unicode vẫn phải thắng một lần gặp giả định.
    """
    legacy_total, unicode_total = max(counts.legacy_words, 1), max(counts.unicode_words, 1)
    return frozenset(
        word
        for word, hits in counts.legacy.items()
        if hits >= MIN_LEGACY_HITS and hits / legacy_total > (counts.unicode[word] + 1) / unicode_total
    )


def errors(table: frozenset[str], counts: Counts) -> tuple[int, int, int, int]:
    """(lọt, tổng va chạm trong chữ mã cũ, báo nhầm, tổng va chạm trong chữ Unicode) khi dùng `table` trên `counts`."""
    leaks = sum(n for w, n in counts.legacy.items() if w not in table)
    false_alarms = sum(n for w, n in counts.unicode.items() if w in table)
    return leaks, sum(counts.legacy.values()), false_alarms, sum(counts.unicode.values())


def render(table: frozenset[str], counts: Counts, sources: Sequence[str]) -> str:
    """Mã nguồn của `legacy_collisions.py` (sinh tự động; danh sách sắp xếp để diff ổn định)."""
    rows = "\n".join(f'        "{word}",' for word in sorted(table))
    return f'''"""Âm tiết va chạm TCVN3/VNI ưu tiên giải mã trong lớp chữ PDF (NO-855).

**Tệp sinh tự động — đừng sửa tay.** Sinh bằng `python -m tools.legacy_collisions` trên chữ CAD thật, DXF ngoài
repo: {", ".join(sources)}.
{counts.legacy_words} từ trong chữ mã cũ, {counts.unicode_words} từ trong chữ Unicode. Mỗi chuỗi là âm tiết
hợp lệ cả khi đọc thẳng lẫn khi giải TCVN3/VNI, và (theo tỉ lệ) cần giải mã trong chữ mã cũ nhiều hơn giữ nguyên trong
chữ Unicode (luật ở docstring `tools/legacy_collisions.py`). Chữ thường NFC.
"""

from typing import Final

LEGACY_PREFERRED: Final[frozenset[str]] = frozenset(
    {{
{rows}
    }}
)
'''


def _dxf_files(dirs: Iterable[str]) -> list[Path]:
    """Mọi tệp `.dxf` dưới các thư mục (đệ quy, sắp xếp để lượt chạy lặp lại được)."""
    return sorted(path for d in dirs for path in Path(d).rglob("*.dxf"))


def main(argv: Sequence[str] | None = None) -> int:
    """Đếm, chọn bảng, ghi `--out`; có `--eval` thì in tỉ lệ lọt/báo nhầm trên bộ giữ riêng."""
    parser = argparse.ArgumentParser(description="Sinh bảng âm tiết va chạm TCVN3/VNI (NO-855)")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--eval", nargs="*", default=[])
    parser.add_argument("sources", nargs="+")
    args = parser.parse_args(argv)
    keys = collisions(syllables())
    counts = count(_dxf_files(args.sources), keys)
    table = preferred(counts)
    labels = ["/".join(Path(source).parts[-2:]) for source in args.sources]
    args.out.write_text(render(table, counts, labels), encoding="utf-8", newline="\n")
    report = [("nguồn", counts)] + ([("giữ riêng", count(_dxf_files(args.eval), keys))] if args.eval else [])
    lines = [f"va chạm {len(keys)}, bảng {len(table)}"]
    for name, measured in report:
        leaks, legacy, false_alarms, unicode = errors(table, measured)
        lines.append(f"{name}: lọt {leaks}/{legacy}, báo nhầm {false_alarms}/{unicode}")
    sys.stdout.write("".join(f"{line}\n" for line in lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
