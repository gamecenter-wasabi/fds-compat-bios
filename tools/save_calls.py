r"""ゲームのディスクから「保存」の呼び出しを取り出し、そのゲームのディスクに、本物と自作の BIOS で書かせて比べる道具。

何のためか
    保存の場面が、全部の面を終えた後などにあって、操作を作って進めるのが難しいゲームがある。
    そういうゲームでも、BIOS へ渡す物（どのファイルを・どこから・何バイト）と、書く相手のディスクは分かるので、
    書き込みの関数（$E237 AppendFile・$E239 WriteFile）だけを、同じ条件で動かして比べる。
    ゲームは動かさない。保存の場面まで進めるかと、保存した物をゲームが読めるかは、この道具では分からない。

使い方（tools/ の中で。PYTHONUTF8=1 と PYTHONDONTWRITEBYTECODE=1 を付ける）
    python save_calls.py 本物.rom 自作.rom --disks ゲームのフォルダ [--only 55,213] [--jobs 8] [--fuzz 1]
    番号は regress/20261224.tsv の番号。
    終わりの番号：1＝本物と自作に違いがある（判定不能も）。2＝違いは無いが、試せていない物がある（呼び出しを取り出せない・元の条件で試せない・本物が
    エラーで戻るなど、決めた終わり方にならない「狙い外れ」）か、始められない（difftest.py などの部品が読めない時だけは 1）。0＝どちらも無い。
    推定の入った試験だけのゲームがあっても 0 になる。最後の行の「推定の入る物」の数も見る。
    違いに数える物は difftest.py の合否の項目と、参考の項目のうち、使い終わったスタックを除く全部（サイクル・書き込みの時刻・空白の長さなど。差 0 でなければ違い）。
    ディスクドライブは 2 つの形（本物の長さと、FCEUmm に合わせた形〔block〕）で流す。保存する中身と、ほかの RAM は乱数。

取り出し方
    1. ディスクのプログラムのファイルから、$E237・$E239 への JSR・JMP を探す。JMP は、BIOS の読む引数が直後に無い（元の JSR の後ろにある）ので、
       試験にはせず、読めなかった物として出す
    2. 直後の 4 バイトが、ディスクの名前の番地と、ファイルの見出し（17 バイト）の番地。見出しは、同じ面のファイルの中から読む
    3. $E239 は、直前の LDA #値（$A9）を、ファイルの順番の番号とする。変数から読むゲーム（240 番）は、最後のファイルの後ろとする
    4. 書く面は、ゲームの渡すディスクの名前と合う面。名前が読めない時は「どのディスクでもよい」（$FF）にして、同じファイルのある面を選ぶ。
       名前の合う面に、その順番では書けない時（124 番。面の番号が実行中に変わる）は、同じように $FF で試した上で、元の条件で試せなかった物として出す
    見出しが実行中に作られるゲームは読めないので、OWN に、書くファイルの名前を書いておく（ディスクにある物の見出しを使う）。
    推定が入った試験には、名前に（推定：…）を付ける。推定の試験は、ゲームが実際にその条件で書くとは限らない。
"""
import argparse
import sys
import traceback
import zipfile
from pathlib import Path

from difftest import NOTES, expand, report, run_cases
from regress import LIST

SIDE = 65500                                      # .fds の 1 面のバイト数
FIRST = 58                                        # 最初のファイルの見出しの位置（ディスクの見出し 56 バイトと、ファイル数の 2 バイトの後ろ）
CALLS = {0xE237: "AppendFile", 0xE239: "WriteFile"}
# 見出しを RAM の中で作るゲームと、書くファイルの名前の頭。ディスクにある、保存用と見られるファイル（2026-12-24 に一覧から選んだ）
OWN = {79: ["SAVEDATA"], 156: ["KCDRC", "KCPINF"], 157: ["KCDRC", "KCPINF"]}


def read_disk(folder, title):
    """zip の中の .fds を読み、面ごとの中身の一覧を返す。形がおかしければ例外。main が呼ぶ。"""
    with zipfile.ZipFile(folder / f"{title}.zip") as z:
        names = [x for x in z.namelist() if x.lower().endswith(".fds")]
        if len(names) != 1:                       # 2 つ以上あると、どれを試したか分からなくなる
            raise ValueError(f"zip の中の .fds が {len(names)} 個")
        d = z.read(names[0])
    d = d[16:] if d[:4] == b"FDS\x1a" else d      # 先頭に 16 バイトの見出しが付く形もある
    if not d or len(d) % SIDE:
        raise ValueError(f"ディスクの大きさが {len(d)} バイト（{SIDE} の倍数のはず）")
    return [d[i:i + SIDE] for i in range(0, len(d), SIDE)]


def files(side):
    """1 面のファイルを（順番, 見出し 16 バイト, 中身）で順に返す。

    見出しの印（3）と中身の印（4）がそろい、中身が面に収まる所まで読む。ファイル数の後ろにある、隠しファイルも入る。
    """
    p, k = FIRST, 0
    while p + 17 <= len(side) and side[p] == 3 and side[p + 16] == 4:
        n = side[p + 13] | side[p + 14] << 8      # 大きさ
        if p + 17 + n > len(side):
            return
        yield k, side[p:p + 16], side[p + 17:p + 17 + n]
        p, k = p + 17 + n, k + 1


def in_ram(a, n):
    """番地 a から n バイトが、ディスクシステムの RAM か本体の RAM に収まるか（difftest.py が値を置ける所）。"""
    return 0 <= a and a + n <= 0x800 or 0x6000 <= a and a + n <= 0xE000


def good(h):
    """17 バイトが、書くファイルの見出しに見えるか。名前が ASCII の字か 0（222 番は全部 0）・元の番地が RAM・大きさがふつう、の全部を見る。"""
    size, src = h[11] | h[12] << 8, h[14] | h[15] << 8
    return (len(h) == 17 and all(c == 0 or 32 <= c < 127 for c in h[1:9]) and any(h[:9]) and 0 < size < 0x7000
            and h[16] == 0 and in_ram(src, size))


def at(side, a, n):
    """読み込んだ時に番地 a から n バイトになる中身の候補を、面のプログラムのファイル（種類 0）から全部返す（同じ中身は 1 つにする）。"""
    out = set()
    for _, h, b in files(side):
        base = h[11] | h[12] << 8
        if h[15] == 0 and base <= a and a + n <= base + len(b):
            out.add(bytes(b[a - base:a - base + n]))
    return sorted(out)


def spare(used):
    """ディスクの名前（10 バイト）を仮に置く番地を返す。used は、ゲームの見出しと保存する中身の（番地, 長さ）。どれとも重ならない所を選ぶ。"""
    return next(a for a in range(0x400, 0x7F0, 0x10) if all(a + 10 <= p or p + n <= a for p, n in used))


def find(n, sides):
    """n 番のゲームの保存の呼び出しを探す。main が呼ぶ。

    返す物：（試験の一覧, 見つけた命令の数, 引数を読めなかった命令の一覧）。
    試験は（関数の番地, 面, A の値, {番地: 中身}, 引数の番地 2 つ, 推定した物の説明）。
    命令の数には、データの中の、たまたま同じ並びも入る。
    """
    found, hits, lost = {}, 0, []
    ident_of = [sd[15:25] for sd in sides]        # 面ごとのディスクの名前（BIOS が比べる 10 バイト。$FF は「どれでもよい」）

    def add(entry, t, a, ram, args, guess):
        """試験を 1 つ足す。全部の条件が同じ物だけを、1 つにまとめる。"""
        if entry == 0xE239 and a is None:         # 順番が分からない時は、ほかのファイルを消さない、いちばん後ろにする
            a, guess = sides[t][57], guess + ["順番"]      # 57 はファイル数のバイト（ディスクの見出し 56 バイトと、印の 2 の後ろ）
        key = entry, t, a, tuple(sorted(ram.items())), args
        if key not in found or len(guess) < len(found[key][5]):      # 同じ条件が、推定なしでも見つかった時は、推定の印を付けない
            found[key] = (entry, t, a, ram, args, guess)

    for x in OWN.get(n, []):                      # 名前を書いておいたファイルが無いのに、ほかの物だけを試して終わらないように
        if not any(f[3:11].decode("latin1").startswith(x) for sd in sides for _, f, _ in files(sd)):
            lost.append(f"ファイル {x} が無い")
    for s, side in enumerate(sides):
        count = sum(1 for _ in files(side))
        if count < side[57]:                      # 途中で読めなくなった面。後ろのファイルに命令があっても、見つけられない
            lost.append(f"面{s} ファイル {side[57]} 個のうち {count} 個まで")
        for _, h, b in files(side):
            if h[15]:                             # 絵のデータは見ない
                continue
            for p in range(len(b) - 2):
                if b[p] not in (0x20, 0x4C) or b[p + 2] != 0xE2 or 0xE200 | b[p + 1] not in CALLS:      # JSR・JMP の、BIOS の番地
                    continue
                hits += 1
                entry = 0xE200 | b[p + 1]
                if p + 7 > len(b) or b[p] == 0x4C:      # 引数がファイルに無い。JMP は、直後の 4 バイトが引数ではない
                    lost.append(f"面{s} {CALLS[entry]} " + ("JMP" if b[p] == 0x4C else "ファイルの終わりで引数が切れる"))
                    continue
                a = b[p - 1] if p >= 2 and b[p - 2] == 0xA9 else None      # LDA #値
                ident, head = b[p + 3] | b[p + 4] << 8, b[p + 5] | b[p + 6] << 8
                if n in OWN:                      # 見出しは RAM の中で作られるので、ディスクのファイルから同じ形を作る
                    for t, sd in enumerate(sides):
                        for k, f, _ in files(sd):
                            if any(f[3:11].decode("latin1").startswith(x) for x in OWN[n]):
                                hd = bytes(f[2:15]) + b"\0" + bytes(f[11:13]) + b"\0"      # 番号・名前・番地・大きさ・種類、元の番地は読む番地と同じ
                                add(entry, t, k, {0x410: hd, 0x400: b"\xff" * 10}, (0x400, 0x410), ["見出し・順番・面"])
                    continue
                heads = [x for x in at(side, head, 17) if good(x)]
                if not heads:                     # 見出しが読めない。実行中に作られるか、命令ではなくデータ
                    lost.append(f"面{s} {CALLS[entry]} 見出し ${head:04X}")
                ids = at(side, ident, 10) if in_ram(ident, 10) else []
                # ゲームの渡す名前ごとの、名前の合う面（$FF はどの面にも合う）。どの面にも合わない物は、同じ番地へ読み込む別のファイルの中身なので使わない
                hits_of = {x: [t for t, v in enumerate(ident_of) if all(c in (0xFF, w) for c, w in zip(x, v))] for x in ids}
                for hd in heads:
                    room = [t for t, sd in enumerate(sides) if a is None or entry == 0xE237 or a <= sd[57]]      # その順番に書ける面（ファイルが足りない面には書けない）
                    if not room:
                        lost.append(f"面{s} {CALLS[entry]} 順番 {a}")
                        continue
                    # 同じ番号と名前の頭のファイルがある面。無ければ、プログラムのある面。どちらも書けなければ、書ける面
                    same = [t for t in room if any(f[2:7] == hd[:5] for _, f, _ in files(sides[t]))] or [t for t in room if t == s] or room
                    tried = False
                    for x, match in hits_of.items():
                        fits = [t for t in match if t in room]
                        if match and not fits:    # 名前の合う面には、その順番で書けない。下の仮の名前で試すが、元の条件では試せていない
                            lost.append(f"面{s} {CALLS[entry]} 名前の合う面 {match[0]} に順番 {a} では書けない")
                        if len(match) > 1:        # 名前だけでは面が決まらない（$FF など）。同じファイルのある面に絞る
                            fits = [t for t in fits if t in same] or fits
                        for t in fits:
                            add(entry, t, a, {head: hd, ident: x}, (ident, head), ["面"] if len(match) > 1 else [])
                            tried = True
                    if not tried:                 # 名前が読めないか、合わない（実行中に書き換わる。124 番は面の番号が、137 番は全部が変わる）
                        for t in same:
                            free = spare([(head, 17), (hd[14] | hd[15] << 8, hd[11] | hd[12] << 8)])
                            why = ["ディスクの名前"] + (["面"] if len(same) > 1 else [])
                            add(entry, t, a, {head: hd, free: b"\xff" * 10}, (free, head), why)
    return list(found.values()), hits, lost


def main(a):
    """取り出した呼び出しを全部流し、表を出して、終わりの番号を返す。"""
    titles = {int(l.split("\t")[0]): l.split("\t")[1] for l in LIST.read_text(encoding="utf-8").splitlines()[1:]}
    cases, silent, unread, partly = [], [], [], []
    for n in [int(x) for x in a.only.split(",")] if a.only else titles:
        sides = read_disk(a.disks, titles[n])
        calls, hits, lost = find(n, sides)
        if not calls:
            (unread if hits else silent).append(n)
        if lost and (calls or not hits):          # 引数を 1 つも読めない物は、上の一覧に番号が出る
            partly.append(f"{n}（{'、'.join(lost)}）")
        for entry, side, num, ram, (ident, head), guess in calls:
            size = ram[head][11] | ram[head][12] << 8
            name = "".join(c if c.isprintable() else "." for c in ram[head][1:9].decode("latin1"))
            count = (sides[side][57] if entry == 0xE237 else num) + 1      # 書いた後のファイル数：書いた順番の次
            cases += expand({
                "name": f"{n} {CALLS[entry]} 面{side} {name} {size} バイト ${ram[head][14] | ram[head][15] << 8:04X} から {'後ろへ' if num is None else f'順番 {num}'}・引数 ${ident:04X} ${head:04X}" + (f"（推定：{'・'.join(guess)}）" if guess else ""),
                "entry": f"{entry:04X}", "a": "*" if num is None else num, "x": "*", "y": "*",
                "args": [ident & 255, ident >> 8, head & 255, head >> 8], "org": "5005", "dot": {"rand": [0, 70000]},
                "ram": {f"{k:04X}": list(v) for k, v in ram.items()}, "disk": {"path": str(a.disks / f"{titles[n]}.zip"), "side": side},
                "max_cycles": 60_000_000, "drives": ["real", "block"], "strict": [k for k in NOTES if k != "stack"],
                "aim": {"a": "00", "end": "戻った", "count": count & 255}})      # 本物が成功で戻り、ファイル数が決めた数になるはず
    print("保存の命令が見つからない番号：", *silent or ["無し"])
    print("命令の並びはあるが、引数を 1 つも読めない番号：", *unread or ["無し"])
    print("試せていない所がある番号：", *partly or ["無し"])
    if not cases:
        return 2
    res = run_cases(a.real, a.mine, cases, fuzz=a.fuzz, jobs=a.jobs)
    print(report(res))
    bad, missed = sum(not r["same"] for r in res), sum(r["same"] and bool(r["missed"]) for r in res)
    guess = sum("（推定" in c["name"] for c in cases)
    print(f"\n{len({r['name'].split()[0] for r in res})} 本、{len(cases)} 通り（うち推定の入る物 {guess}）、{len(res)} 回："
          f"違い・判定不能 {bad}、違いは無いが狙い外れ {missed}")
    return 1 if bad else 2 if silent or unread or partly or missed else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="ゲームの保存の呼び出しを、本物の BIOS と自作の BIOS で比べる")
    p.add_argument("real")
    p.add_argument("mine")
    p.add_argument("--disks", required=True, type=Path)
    p.add_argument("--only", default="")          # 番号（, で区切る）。無ければ全部（保存の無いゲームは「取り出せない番号」に出て、終わりの番号は 2）
    p.add_argument("--jobs", type=int, default=8)
    p.add_argument("--fuzz", type=int, default=1)
    try:
        code = main(p.parse_args())
    except Exception:                             # 思わぬ失敗は 2（Python の決まりでは 1 になり、「違いあり」と混ざる）
        traceback.print_exc()
        code = 2
    sys.exit(code)
