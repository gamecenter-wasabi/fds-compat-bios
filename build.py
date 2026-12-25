#!/usr/bin/env python3
"""互換 BIOS を組み立てる。

役割：src/main.asm を tools/asm6502.py で組み立て、番地の決まり（layout.py）と合うかを調べてから書き出す。
呼び方：python build.py --output 出力.rom（build.cmd から呼ばれる。build.cmd の既定の出力先は out\\disksys.rom）
書く物：出力.rom（8192 バイト）と、同じ場所・同じ名前の .sym（名前と番地）・.lst（リスト）・.free（空きの表）
終わりの番号：0＝成功、1＝組み立てか番地の決まりに合わない（この時は何も書かない）、2＝引数か Python の版が合わない
"""
import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tools"))
from asm6502 import AsmError, assemble  # noqa: E402  （道具の場所を足した後でないと読めない）
import layout  # noqa: E402

SOURCE = HERE / "src" / "main.asm"
# 「まだ無い」印の行。equates.inc のマクロの名前と合わせる
STUB_LINE = re.compile(r"^\s+STUB(_RTI|_STOP|_DATA)?\b")
MIN_PYTHON = (3, 10)                                  # Path.write_text の newline が使える、いちばん古い版
SIDE_FILES = (".sym", ".lst", ".free")                # ROM と一緒に書くファイルの拡張子


def unfinished():
    """「まだ無い」印の数を、部分ごとに数えて返す。印のすぐ前のラベルの番地は見ず、ファイルの名前の頭で部分を決める。"""
    counts = {}
    for path in sorted(SOURCE.parent.glob("*.asm")):
        n = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if STUB_LINE.match(line))
        part = path.stem.split("_")[0]
        counts[part] = counts.get(part, 0) + n
    return {part: n for part, n in counts.items() if n}


def main():
    parser = argparse.ArgumentParser(description="ディスクシステムの互換 BIOS を組み立てる")
    parser.add_argument("--output", type=Path, required=True, help="書き出す ROM のファイル")
    output = parser.parse_args().output
    if sys.version_info < MIN_PYTHON:                 # ROM を書いた後で止まらないよう、始める前に調べる
        print("Python 3.10 以上が必要", file=sys.stderr)
        return 2
    if output.suffix.lower() in SIDE_FILES:           # 同じ名前になり、書いたばかりの ROM が表で上書きされるため
        print(f"出力の拡張子 {output.suffix} は使えない（一緒に書く表と同じ名前になる）。.rom などにする", file=sys.stderr)
        return 2

    try:
        result = assemble(str(SOURCE))
    except AsmError as e:
        for line in e.errors:
            print("エラー：", line, file=sys.stderr)
        return 1
    for line in result.warnings:
        print("注意：", line, file=sys.stderr)

    # 番地が 1 つでもずれると、そこを直接呼ぶゲームが壊れるので、書き出す前に止める
    broken = layout.check(result.rom, result.labels)
    for line in broken:
        print("番地の決まり：", line, file=sys.stderr)
    if broken:
        return 1

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(result.rom)
    for suffix, text in zip(SIDE_FILES, (result.symbol_text(), result.listing_text(), result.free_text())):
        output.with_suffix(suffix).write_text(text, encoding="utf-8", newline="\n")
    print(f"{output.name}: {len(result.rom)} バイト（空き {result.free_total}）")
    left = unfinished()
    if left:
        print("まだ中身の無い処理：" + "、".join(f"{part} {n}" for part, n in left.items()))
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):           # 日本語を出せない文字コードの環境でも、表示で止まらないようにする
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
