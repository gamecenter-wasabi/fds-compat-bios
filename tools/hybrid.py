r"""本物の BIOS の一部の番地だけを、自作の組み立て結果で上書きした「差し替え ROM」を作る道具。

何のためか
    BIOS の処理は互いに呼び合うので、自作の全部が出来上がるまで動かせない。そこで、自分の書いた所だけを
    本物の中へはめ込み、残りは本物に任せる。出来た ROM を difftest.py や boot_compare.py の「自作」の所へ
    渡せば、書いた所の間違いだけが表に出る。出来た ROM は本物の中身を含むので、リポジトリの中には書けない。

使い方
    python hybrid.py --real 本物.rom -o 出力先/disksys.rom --range E445-E4D9     （自作の $E445〜$E4D9 だけをはめ込む）
    python hybrid.py --real 本物.rom -o 出力先/disksys.rom --range E1F8-E444 --range E4A0-E4D9 --blank
    出力先は、リポジトリの外のフォルダにする。local_settings.json に bios_dir を書けば、--real と -o は省ける。
    ほかのソースを使う時は --src ソース.asm を付ける。
    そのあと： python difftest.py 本物.rom 差し替え.rom cases_inner.json --only E445

はめ込む物の決め方
    1. ソースを asm6502 で組み立て、書かれたバイト（空きでない所）のうち --range に入る物を上書きする。
    2. その中のプログラムが、範囲の外に自動で置かれた「自由な区画」（.segment）を使っていれば、その区画も
       上書きする（そこからさらに使う区画も）。本物の同じ番地には別の物があるため。--no-follow で止められる。
    3. 範囲の外の決まった番地（公開の入口など）を使う所は、本物の処理がそのまま使われる。
       本物の同じ番地に同じ役割の物がある保証が無い番地は、注意として出す。範囲に足すか、確かめる事。
    範囲の中でソースにまだ無い所は、本物のまま残る。--blank を付けると、そこを正式でない命令（$02）で埋めるので、
    書き忘れた所へ進んだ時に「命令の誤り」で止まって分かる。

ほかの道具からは  build(本物のバイト列, assemble() の結果, [(始め, 終わり), …])  を使う。
"""
import argparse
import os
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asm6502 import ROM_END, ROM_SIZE, ROM_START, AsmError, assemble  # noqa: E402
from local_settings import PlaceError, check_place, setting  # noqa: E402

HERE = Path(__file__).resolve().parent
TRAP = 0x02                                           # 正式でない命令。シミュレーターはここで止まる

# 本物と自作で同じ役割の物を同じ番地に置くと決めた所（仕様書の「固定すべき番地」と、公開の入口）。
# 範囲の外でも、ここを呼ぶのは安全とみなす
SHARED = {int(a, 16) for a in """
E000 E001 E149 E153 E161 E165 E16B E171 E178 E17E E185 E18B E1B2 E1BC E1C7 E1F7 E1F8 E21A E237 E239 E26B E290 E2AB
E2B7 E2BB E2F7 E301 E305 E32A E345 E346 E3DA E3E7 E3EA E445 E484 E492 E4A0 E4DA E4F9 E506 E583 E5B5 E64D E685 E68F
E6B0 E6E3 E706 E729 E74C E761 E778 E77C E77F E781 E794 E7A3 E7A7 E7AD E7BB E815 E844 E86A E8B3 E8D2 E8DB E8E1 E93C
E94F E97D E997 E9B1 E9C8 E9D3 E9EB EA0D EA1A EA1F EA36 EA4C EA68 EA84 EAD2 EAEA EAED EAFD EB13 EBAF EBB8 EC22 EE17
EE24 EFF5 FFF9 FFFA FFFB FFFC FFFD FFFE FFFF""".split()}


class HybridError(Exception):
    """はめ込めない時の知らせ。"""


def parse_range(text):
    """「E445-E4D9」か「E345」を (始め, 終わり) に直す。終わりの番地も含む。"""
    lo, _, hi = text.replace("$", "").partition("-")
    lo = int(lo, 16)
    hi = int(hi, 16) if hi else lo
    if not ROM_START <= lo <= hi < ROM_END:
        raise HybridError(f"範囲 {text} が $E000〜$FFFF の中に無いか、逆さま")
    return lo, hi


def placed_items(result):
    """組み立ての結果から、バイトを置いた物を (始まり, 終わり, 物) で番地の順に返す。"""
    out, seen = [], set()
    for _, _, items in result._lines:
        for i in items:
            if i.size and i.data and id(i) not in seen:
                seen.add(id(i))
                out.append((i.address, i.address + i.size - 1, i))
    return sorted(out, key=lambda t: t[0])


def names_in(tree):
    """式の木の中の、名前（ラベル・定数）を全部集める。"""
    if not isinstance(tree, tuple):
        return set()
    if tree[0] == "sym":
        return {tree[1]}
    return set().union(*(names_in(t) for t in tree[1:])) if len(tree) > 1 else set()


def references(item, labels):
    """1 つの物が指している ROM の番地の集まり。分岐・JSR・表の番地・<ラベル >ラベル のどれも見る。"""
    out = set()
    for tree in [item.expr] + list(item.exprs or []):
        out |= {labels[n] for n in names_in(tree) if n in labels}
    # 数で直に書いた番地（JSR $E445 など）は、組み立てた後のバイトから読む
    if item.kind == "inst" and item.size == 3:
        out.add(item.data[1] | item.data[2] << 8)
    return {a for a in out if ROM_START <= a < ROM_END}


def build(real, result, ranges, follow=True, blank=False):
    """差し替え ROM を作り、（8192 バイト、知らせの辞書）を返す。ファイルは書かない。

    知らせの項目：own 上書きした所の一覧／followed 範囲の外で一緒に入れた自由な区画／missing 範囲の中で本物のままの所／
    unsure 本物の同じ番地に同じ物があるか分からない、範囲の外への参照 [(使う所, 行き先), …]
    """
    if len(real) != ROM_SIZE:
        raise HybridError("本物の BIOS は 8192 バイトでなければならない")
    items = placed_items(result)
    free = {a for start, n in result.free for a in range(start, start + n)}
    inside = {a for lo, hi in ranges for a in range(lo, hi + 1)}
    for lo, hi, item in items:                        # 命令や表が範囲の端で切れると、半分だけ本物になる
        hit = sum(a in inside for a in range(lo, hi + 1))
        if 0 < hit <= hi - lo and item.kind == "inst":
            raise HybridError(f"範囲の端が、${lo:04X}〜${hi:04X} の命令（{item.loc}）の途中で切れている")
    use, followed = set(inside), []
    segment_of = {a: s for s in result.segments for a in range(s[0], s[0] + s[1])}
    if follow:
        todo = True
        while todo:                                   # 新しい区画が増えなくなるまで、使う先をたどる
            todo = False
            for lo, _, item in items:
                if lo not in use:
                    continue
                for a in references(item, result.labels):
                    s = segment_of.get(a)
                    if s and s not in followed and not set(range(s[0], s[0] + s[1])) <= use:
                        followed.append(s)
                        use |= set(range(s[0], s[0] + s[1]))
                        todo = True
    out, own = bytearray(real), []
    for a in sorted(use):
        if a in free:
            if blank and a in inside:
                out[a - ROM_START] = TRAP
            continue
        out[a - ROM_START] = result.rom[a - ROM_START]
        own.append(a)
    unsure = sorted({(lo, a) for lo, _, item in items if lo in use for a in references(item, result.labels)
                     if a not in use and a not in SHARED})
    return bytes(out), dict(own=runs(own), followed=sorted(followed), missing=runs(sorted(inside & free)), unsure=unsure)


def runs(addresses):
    """番地の並びを、続いた範囲 [(始め, 終わり), …] にまとめる。"""
    out = []
    for a in addresses:
        if out and out[-1][1] == a - 1:
            out[-1][1] = a
        else:
            out.append([a, a])
    return [tuple(r) for r in out]


def text_of(ranges):
    """範囲の一覧を「$E445-$E4D9（149）」の形の文字にする。"""
    return "、".join(f"${lo:04X}-${hi:04X}（{hi - lo + 1}）" for lo, hi in ranges) or "無し"


def main():
    """コマンドの引数を読み、差し替え ROM を 1 つ書いて、何をはめ込んだかを出す。"""
    ap = argparse.ArgumentParser(description="本物の BIOS の一部だけを自作に差し替えた ROM を作る")
    # 場所の設定（local_settings.json）が無い時は、--real と --out を必ず書いてもらう
    real, out = setting("bios_dir", "real", "disksys.rom"), setting("bios_dir", "hybrid", "disksys.rom")
    ap.add_argument("--real", default=real, required=not real, help="本物の BIOS（読むだけ）")
    ap.add_argument("--src", default=str(HERE.parent / "src" / "main.asm"), help="自作のソース")
    ap.add_argument("--range", action="append", required=True, metavar="E445-E4D9", help="はめ込む番地（何度でも）")
    ap.add_argument("-o", "--out", default=out, required=not out, help="書く場所（リポジトリの外）")
    ap.add_argument("--no-follow", action="store_true", help="範囲の外の自由な区画を一緒に入れない")
    ap.add_argument("--blank", action="store_true", help="範囲の中でソースに無い所を、止まる命令で埋める")
    o = ap.parse_args()
    try:
        ranges = [parse_range(r) for r in o.range]
        out = check_place(o.out, o.real, o.src)
        real = Path(o.real).read_bytes()              # 8192 バイトでなければ build が断る
        rom, info = build(real, assemble(o.src), ranges, not o.no_follow, o.blank)
    except AsmError as e:
        print("\n".join(e.errors) + "\n失敗：ソースが組み立てられない。何も書いていない", file=sys.stderr)
        return 1
    except (HybridError, PlaceError, OSError) as e:
        print(f"失敗：{e}。何も書いていない", file=sys.stderr)
        return 1
    if not info["own"]:
        print("失敗：範囲の中に、ソースの物が 1 バイトも無い。何も書いていない", file=sys.stderr)
        return 1
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(rom)
    except OSError as e:
        print(f"失敗：{out} に書けない（{e}）", file=sys.stderr)
        return 1
    changed = sum(p != q for p, q in zip(real, rom))
    print(f"{out}：CRC32 {zlib.crc32(rom):08x}、本物と違うバイト {changed}")
    print("自作を入れた所：" + text_of(info["own"]))
    if info["missing"]:
        print(("止まる命令で埋めた所：" if o.blank else "範囲の中で、まだ本物のままの所：") + text_of(info["missing"]))
    for a, n, name in info["followed"]:
        print(f"注意：範囲の外の自由な区画 {name}（${a:04X} から {n} バイト）も入れた。本物のその場所の処理は壊れている")
    for at, to in info["unsure"]:
        print(f"注意：${at:04X} が、範囲の外の ${to:04X} を使う。本物の同じ番地に同じ物があるかを確かめるか、範囲に足す")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
