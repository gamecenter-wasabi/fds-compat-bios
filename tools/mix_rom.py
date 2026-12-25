#!/usr/bin/env python3
"""本物の BIOS と自作の BIOS を部分ごとに混ぜた、試し用の ROM を作る。

役割：書き終えた部分だけを自作にし、残りを本物のままにした ROM で、ほかの部分を待たずにゲームを動かして確かめる。
呼び方：python mix_rom.py 本物.rom 自作.rom 出力.rom 部分[,部分…]（終わりの番号：0＝成功、1＝読み書きの失敗、2＝引数の間違い）
        部分の名前は layout.py の PARTS（disk・file・vram・input・boot・screen）。例：… vram,input
注意：
  ・出来た ROM には本物の中身が入る。リポジトリの中には書けない（止まる）。配らない。
  ・boot と screen は必ず一緒に自作にする（本物の起動の処理は、自作の画面の入口を知らないため）。
  ・disk・file・vram・input の続きの窓（$F800〜$FBFF）は、本物では起動の背景の絵の場所なので、起動の絵だけが乱れる。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import layout  # noqa: E402  （場所を足した後でないと読めない）
from local_settings import PlaceError, check_place  # noqa: E402


def main(args):
    if len(args) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        real, own = Path(args[0]).read_bytes(), Path(args[1]).read_bytes()
    except OSError as e:
        print(f"ROM が読めない（{e}）", file=sys.stderr)
        return 1
    output, names = Path(args[2]).resolve(), args[3].split(",")
    unknown = [n for n in names if n not in layout.PARTS]
    if len(real) != 8192 or len(own) != 8192 or unknown:
        print(f"ROM の大きさが 8192 でないか、知らない部分がある：{unknown}", file=sys.stderr)
        return 2
    if ("boot" in names) != ("screen" in names):
        print("boot と screen は、必ず一緒に選ぶ", file=sys.stderr)
        return 2
    try:                                          # 本物の中身が入るので、リポジトリの中などには書かない
        check_place(output, args[0], args[1])
    except PlaceError as e:
        print(e, file=sys.stderr)
        return 2

    mixed = bytearray(real)
    for name in names:
        for low, high in layout.PARTS[name]:      # 両端を含む範囲を、自作の中身に差し替える
            mixed[low - 0xE000:high - 0xE000 + 1] = own[low - 0xE000:high - 0xE000 + 1]
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(mixed)
    except OSError as e:
        print(f"{output} に書けない（{e}）", file=sys.stderr)
        return 1
    print(f"{output.name}: 自作＝{'、'.join(names)}、残りは本物")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):           # 日本語を出せない文字コードの環境でも、表示で止まらないようにする
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
