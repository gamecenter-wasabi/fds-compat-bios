#!/usr/bin/env python3
"""本物の BIOS と自作の BIOS で、同じバイトがどれだけ続くかを、処理ごとに数える。

役割：自作の ROM に本物の中身が混じっていないかを見張る。番地・大きさ・時間を合わせると書き方が決まる短い処理では、
      自分で書いても同じ並びになる事がある。その量を、いつも数で見えるようにする（決まりは 設計.md 5.2）。
呼び方：python same_bytes.py 本物.rom 自作.rom [--min 12] [--all]
出す物：1. 番地の表（layout.py）の処理ごとに、同じ番地で同じバイトの数と、続く長さの最大。--min 以上続く物だけ（--all で全部）
        2. 番地が違っても同じ並びになっている所で、--min バイト以上の物
        どちらも番地と数だけを出し、中身は出さない。
終わりの番号：いつも 0（多いか少ないかは、人が見て決める）。ROM が読めない時は 2
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import layout  # noqa: E402  （場所を足した後でないと読めない）

BASE, SIZE = 0xE000, 8192
# 決まりで同じになる所：（始まり, 終わり, 名前）。数えはするが、印を付けて出す
AGREED = [(0xE6D5, 0xE6E2, "ディスクの見出しの 14 文字"), (0xEFF5, 0xEFFE, "起動の読み込みの引数"), (0xFFF6, 0xFFFF, "版の印とベクター")]


def longest(flags):
    """真偽の並びの中で、真が続く長さの最大を返す。"""
    best = run = 0
    for f in flags:
        run = run + 1 if f else 0
        best = max(best, run)
    return best


def regions():
    """番地の表から、（始まり, 終わり, 名前）の並びを作る。終わりは、次の番地か、部分の範囲の終わりの手前まで。"""
    starts = {address: name for address, name, *_ in layout.FIXED}
    for part, ranges in layout.PARTS.items():         # 決まった番地が無い所（窓・起動の続きなど）は、部分の名前で 1 つにする
        for low, _ in ranges:
            starts.setdefault(low, f"（{part} の範囲の頭）")
    order = sorted(starts)
    return [(a, b - 1, starts[a]) for a, b in zip(order, order[1:] + [BASE + SIZE])]


def matches(real, own, least):
    """番地によらず同じ並びを探し、（自作の番地, 本物の番地, 長さ）を返す。0 の続きなど、値が 2 種類以下の物は除く。"""
    places = {}
    for i in range(SIZE - least + 1):                 # 本物の least バイトの並び → 番地の一覧
        places.setdefault(real[i:i + least], []).append(i)
    out, i = [], 0
    while i <= SIZE - least:
        best = (0, 0)
        for j in places.get(own[i:i + least], []):    # 同じ始まりが幾つもあれば、いちばん長く続く物を採る
            n = least
            while i + n < SIZE and j + n < SIZE and own[i + n] == real[j + n]:
                n += 1
            best = max(best, (n, j))
        if best[0] and len(set(own[i:i + best[0]])) > 2:
            out.append((BASE + i, BASE + best[1], best[0]))
        i += best[0] or 1
    return out


def main():
    parser = argparse.ArgumentParser(description="本物と自作で同じバイトの続きを数える")
    parser.add_argument("real", type=Path, help="本物の BIOS（読むだけ）")
    parser.add_argument("own", type=Path, help="自作の BIOS")
    parser.add_argument("--min", type=int, default=12, help="これ以上続く物を出す（既定 12）")
    parser.add_argument("--all", action="store_true", help="短い物も、処理ごとに全部出す")
    o = parser.parse_args()
    real, own = o.real.read_bytes(), o.own.read_bytes()
    if len(real) != SIZE or len(own) != SIZE or o.min < 2:
        print("ROM の大きさが 8192 でないか、--min が 2 より小さい", file=sys.stderr)
        return 2

    note = lambda a, b: "".join(f"　※決まりで同じ：{name}" for lo, hi, name in AGREED if a <= hi and b >= lo)
    total = 0
    print("同じ番地で比べた物：番地、名前、大きさ、同じバイト、続く長さの最大")
    for low, high, name in regions():
        flags = [real[a - BASE] == own[a - BASE] for a in range(low, high + 1)]
        total += sum(flags)
        if o.all or longest(flags) >= o.min:
            print(f"  ${low:04X} {name}　{len(flags)}　{sum(flags)}　{longest(flags)}{note(low, high)}")
    print(f"  合計 {total}／{SIZE}（空きの 0 などの、たまたまの一致も入る）")
    found = matches(real, own, o.min)
    print(f"番地によらず {o.min} バイト以上同じ並び：{len(found)} か所、{sum(n for *_, n in found)} バイト")
    for a, b, n in found:
        print(f"  自作 ${a:04X}　本物 ${b:04X}　{n} バイト{note(a, a + n - 1)}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
