r"""電源を入れてからゲームへ渡すまでを、本物の BIOS と自作の BIOS で比べる道具。

何のためか
    手持ちのゲームのディスクで両方の BIOS を起動し、「ゲームへ渡った瞬間」の時刻・レジスター・RAM・画面の
    メモリー・機器の値が同じかを見る。起動の絵は自作なので、その分の違いは名前を付けて別に数える。

使い方
    python boot_compare.py 本物.rom 自作.rom                      （一覧の全部。ドライブは 2 つの形とも）
    python boot_compare.py 本物.rom 自作.rom --range 1-40 --drive real --jobs 10 --out 結果.json
    python boot_compare.py 本物.rom 自作.rom --range 2,11 --scene all        （エラーとリセットの場面も）
    python boot_compare.py 本物.rom 自作.rom --disk 試し.fds                    （一覧の代わりに 1 枚だけ）
    終わりの番号は、違いが無ければ 0、あれば 1。違ってよい所の違いは数えない。
    本物の結果は --cache のフォルダに保存して使い回す（ゲームの中身を含むので、リポジトリの中は断る）。
    ゲームの場所は --list と --games で渡すか、local_settings.json に書く（書き方は local_settings.py）。

場面（--scene。, で区切って幾つでも。all で全部）
    normal   ディスクを入れて電源を入れる
    late     ディスク無しで電源を入れ、200 フレーム目に入れる
    side     別の面で始める → エラー 07 → 抜いて、正しい面を入れる
    crc      起動ファイルの CRC が合わない → 27 → 抜いて、直した物を入れる
    cut      起動ファイルの終わりの近くでディスクが切れる → 28 → 抜いて、元の物を入れる（本物の長さのドライブだけ）
    battery  電池切れ → 02 → 抜いて、電池を替えて入れる
    license  許諾の文（PPU $2800 のファイル）が違う → 20 → 抜いて、元の物を入れる
    reset    $0102＝$35・$0103＝$AC の時のリセット（ディスクを読まずにゲームへ渡す）
    reset53  $0102＝$35・$0103＝$53 の時のリセット
    自作は許諾の文を比べない設計（設計.md 9 章）なので、license はその分の違いが必ず出る。ほかの場面と分けて見る事。
    エラーの場面では、読み込みが返ってから 330 フレーム後に抜き、その 60 フレーム後に入れる。本物のエラーの画面は、
    許諾の文が違う時（いちばん長い）でも約 220 フレームで「抜くのを待つ」所まで行くので、どれにも足りる長さ。

ドライブの形（--drive real,block）
    real   空白も時間も本物の長さで回り続けるドライブ。RAM は、種で決まる乱数で埋めて始める
    block  FCEUmm に合わせた簡単な形（fds_sim.py の FCEUMM の組）。RAM は $FF で始まる
    どちらも画面のメモリーは乱数で埋める。BIOS が触らないはずの所を触れば、違いとして出る。

渡り方
    A  許諾画面の後、($DFFC) へ渡る        B  読み込みの途中に NMI が来て、($DFFA) などへ抜ける
    C  リセットの再開で、ディスクを読まずに ($DFFC) へ渡る

違ってよい所（起動の絵と、BIOS の中の番地のせい。ALLOWED の表に、範囲と名前がある）
    その番地へ起動ファイルが読まれて、本物で中身が残っていれば、違ってよい所には数えない。
"""
import argparse
import copy
import hashlib
import json
import pickle
import random
import sys
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from difftest import flag_text, ranges  # noqa: E402
from fds_sim import FCEUMM, BadOpcode, Disk, Machine, decode_side  # noqa: E402
from local_settings import PlaceError, check_place, setting  # noqa: E402

FRAME = 29781                                         # 1 フレームのサイクル（29780.67 を切り上げ）
LINE = 341                                            # 走査線 1 本の点の数（NESdev Wiki の PPU の説明）
LOAD = 0xE1F8                                         # LoadFiles の入口（公開の番地）。起動の読み込みもここを通る
GIVE_UP = 3000                                        # これだけのフレームでゲームへ渡らなければ諦める（ふつうは 532〜759）
SCENES = ("normal", "late", "side", "crc", "cut", "battery", "license", "reset", "reset53")
ERRORS = ("side", "crc", "cut", "battery", "license")  # エラーが出て、抜き差しでやり直す場面

# 違ってよい所：（どのメモリーか, 始め, 終わり, 名前, どの渡り方で許すか）。番地は CPU か PPU から見た物。
# 範囲は、本物が起動の絵・音・言葉のために使う所を、仕様書（起動の章の「渡す瞬間の状態」）から取った。
# 渡り方の小文字の a は「A のうち、場面が normal でない時だけ」。ふつうの起動では、$05・$06 と $20〜$F8 の残りを読む
# ゲームが 20 本ほどあるので、自作も本物と同じ値を残す決まり（設計.md 7.5）。だから normal では違いに数える
ALLOWED = [
    ("ram", 0x0005, 0x0006, "BIOS の中の戻り番地の残り", "a"),
    ("ram", 0x0020, 0x00F8, "起動画面の変数の残り", "aB"),
    ("ram", 0x01E0, 0x01FF, "スタックの残り", "ABC"),
    ("ram", 0x0200, 0x02FF, "起動画面のスプライトの表の残り", "AB"),
    ("ram", 0x0303, 0x032E, "VRAM の書き込み待ちの列の残り", "AB"),
    ("ram", 0x0400, 0x0547, "文字の絵の途中の置き場", "AB"),
    ("chr", 0x0000, 0x018F, "起動画面のスプライトの絵", "AB"),
    ("chr", 0x1000, 0x128F, "起動画面の文字の絵", "AB"),
    ("chr", 0x1300, 0x187F, "起動画面の背景の絵", "AB"),
    ("nt", 0x2000, 0x2BFF, "起動画面の残り（読み込みの途中）", "B"),
    ("nt", 0x2930, 0x2BBF, "文字の絵の写し", "A"),
    ("pal", 0x3F00, 0x3F1F, "起動画面の色（読み込みの途中）", "B"),
    ("pal", 0x3F08, 0x3F1F, "起動画面の色", "A"),
    ("oam", 0x0000, 0x00FF, "起動画面のスプライト", "AB"),
    ("reg", 0x2006, 0x2006, "最後に触った VRAM の番地", "AB"),
    ("reg", 0x4000, 0x400F, "起動画面の音", "AB"),
    ("reg", 0x4014, 0x4014, "スプライトの転送", "AB"),
]
# 渡り方 B は、転送を待つ短い繰り返しのどこで NMI が来たかで、A・X・Y・フラグが変わる。S（深さ）は変わらない
MOMENT = "NMI が来た瞬間のレジスター"
WORK_AREA = ((0x0000, 0x0103), (0x0400, 0x0547))      # 読み込みの後に BIOS が必ず使う所。読まれたファイルの中身は残らない


# ---------------------------------------------------------------- 1 回起動する

def boot_files(disk):
    """面 0 の起動ファイル（番号が起動ファイルの番号以下）を [(ブロックの番号, 種類, 番地, 中身), …] で返す。"""
    blocks, out = decode_side(disk.tracks[0]), []
    if len(blocks) < 2:
        return out
    limit, count = blocks[0]["data"][25], blocks[1]["data"][1]     # ディスク情報の $19 が起動ファイルの番号の上限
    for i in range(2, min(len(blocks) - 1, 2 + 2 * count), 2):
        h = blocks[i]["data"]
        if h[2] <= limit:
            out.append((i + 1, h[15], h[11] | h[12] << 8, blocks[i + 1]["data"][1:]))
    return out


def fits(scene, drive, disk):
    """この場面を、このディスクとドライブで試せるか。試せない時は理由の文字、試せる時は空の文字。"""
    files = boot_files(disk)
    if scene == "side" and len(disk.sides) < 2:
        return "面が 1 つしかない"
    if scene == "cut" and drive == "block":
        return "簡単な形のドライブには「途中で終わる」が無い"
    if scene in ("crc", "cut") and not files:
        return "起動ファイルが無い"
    if scene == "license" and not any(k and a <= 0x2800 < a + len(d) for _, k, a, d in files):
        return "許諾の文のファイルが無い"
    return ""


def start(rom, path, drive, scene, seed):
    """機械を 1 台用意し、場面のとおりにディスクを壊すなどして返す。二つ目は、後で入れる元のディスク。"""
    rnd, good, disk = random.Random(seed), Disk(path), Disk(path)
    ram = bytearray(0xE000)
    block = drive == "block"
    for lo, hi in ((0, 0x800), (0x6000, 0xE000)):
        ram[lo:hi] = b"\xFF" * (hi - lo) if block else rnd.randbytes(hi - lo)
    ram[0x102:0x104] = b"\xFF\xFF"                    # 乱数がたまたまリセットの合図にならないように
    if scene.startswith("reset"):
        ram[0x102:0x104] = bytes((0x35, 0x53 if scene == "reset53" else 0xAC))
        ram[0xDFFC:0xDFFE] = b"\x00\x60"              # 渡る先。RAM の中ならどこでもよい
    kw = dict(FCEUMM) if block else dict(frame_dot=rnd.randrange(80000))
    kw["ram_fill"] = bytes(ram)
    files = boot_files(disk)
    if scene in ("crc", "cut"):
        n = max(files, key=lambda f: len(f[3]))[0]    # いちばん大きい起動ファイルの中身を壊す
        if scene == "crc":
            disk.harm(0, n, "crc")
        else:                                         # 終わりから 100 バイト以内で切る。もっと手前だと、頭が先頭へ戻った後に
            size = len(decode_side(disk.tracks[0])[n]["data"])   # 読み終わるので、28（終わり）でなく 27（CRC）になる
            disk.harm(0, n, "cut", max(size // 2, size - 100))
    if scene == "license":
        n, _, a, _ = next(f for f in files if f[1] and f[2] <= 0x2800 < f[2] + len(f[3]))
        disk.harm(0, n, "flip", 1 + 0x2800 - a + 40, 1)   # 文の 41 文字目の 1 ビットだけを変え、CRC は合わせる
    m = Machine(rom, disk, side=1 if scene == "side" else 0, inserted=scene != "late", battery=scene != "battery",
                rom_stops=(LOAD,), **kw)
    for store in (m.chr, m.ciram, m.pal, m.oam):
        store[:] = rnd.randbytes(len(store))
    m.pal[:] = bytes(b & 63 for b in m.pal)           # パレットは 6 ビット
    return m, good


def boot(rom, path, drive, scene, seed):
    """1 回起動し、ゲームへ渡った瞬間の状態を辞書で返す。渡らなければ path は「渡らない」になる。"""
    m, good = start(rom, path, drive, scene, seed)
    loads, why = [], ""
    if scene == "late":
        m.at(200 * FRAME, lambda q: q.insert(0))
    m.reset()
    end = GIVE_UP * FRAME
    try:
        while True:
            why = m.run(end, allow=())
            if why != "stop":
                break
            if m.pc != LOAD:                          # 読み込みから戻った所。A がエラーの番号
                loads[-1].update(error=m.A, back=m.frame, back_cycle=m.cyc)
                m.rom_stops = frozenset((LOAD,))
                m.change_rom(rom)
                if scene in ERRORS and len(loads) == 1:
                    def put_back(q):                  # 電池も替えて、元のディスクの正しい面を入れる
                        q.battery = True
                        q.insert(0, good)
                    m.at(m.cyc + 330 * FRAME, lambda q: q.eject())
                    m.at(m.cyc + 390 * FRAME, put_back)
                continue
            # 読み込みの入口。JSR で積まれた番地の次から、2 つの引数の 4 バイトを飛ばした所へ戻って来る
            ret = (m.m[0x101 + m.S] | m.m[0x100 + (m.S + 2 & 255)] << 8) + 5
            loads.append(dict(start=m.frame, start_cycle=m.cyc, error=None))
            m.rom_stops = frozenset((LOAD, ret))
            m.change_rom(rom)
            m._passed = m.pc                          # 今いる入口では止まらず、先へ進む
    except BadOpcode as e:
        why = f"命令の誤り {e}"
    word = lambda a: m.m[a] | m.m[a + 1] << 8
    if why != "outside":
        way = "渡らない"
    elif m.S < 0xF8 and m.nmi_count and m.pc in (word(0xDFF6), word(0xDFF8), word(0xDFFA)):
        way = "B"                                     # NMI で抜けた時は、割り込みの 3 バイトと BIOS の戻り番地が積まれている
    elif m.pc == word(0xDFFC):
        way = "C" if scene.startswith("reset") else "A"
    else:
        way = "知らない所"
    last = {}
    for _, a, v in m.log:                             # レジスターごとの最後の値。$2008〜$3FFF は $2000〜$2007 の繰り返し
        last[0x2000 + (a & 7) if a < 0x4000 else a] = v
    last.pop(0x2007, None)                            # 画面のメモリーへの値は、下の chr・nt・pal で見る
    last.pop(0x2004, None)
    nt = b"".join(bytes(m.ciram[m.nt(0x2000 + i * 0x400):][:0x400]) for i in range(4))
    dots = 3 * m.cyc - m.fstart
    return dict(way=way, why=why, pc=m.pc, frame=m.frame, line=dots // LINE, dots=dots, cycles=m.cyc, loads=loads,
                a=m.A, x=m.X, y=m.Y, s=m.S, flags=m.p() & 0xCF, ram=bytes(m.m[:0x800]), prg=bytes(m.m[0x6000:0xE000]),
                chr=bytes(m.chr), nt=nt, pal=bytes(m.pal), oam=bytes(m.oam), reg=last,
                ppu=dict(v=m.vaddr, t=m.taddr, w=m.w, fine=m.finex), motor=m.ctrl, irq=m.irq_count, nmi=m.nmi_count)


# ---------------------------------------------------------------- 比べる

def kept(real, files):
    """起動ファイルが読まれて、渡った時に本物で中身が残っている番地を {メモリーの名前: 番地の集まり} で返す。

    NMI で抜けた時は、読んでいる途中のファイルもある。だから、頭から本物と同じ所までを「読まれた」とみなす。
    8 バイトより短い一致は、たまたまかもしれないので、ファイル全部が同じ時だけ数える。
    """
    out = {"ram": set(), "chr": set(), "nt": set(), "pal": set()}
    for _, kind, addr, data in files:
        same = 0
        spots = []
        for i, b in enumerate(data):
            a = addr + i
            if kind == 0:
                name, at, now = "ram", a, real["ram"][a] if a < 0x800 else None
            elif a & 0x3FFF < 0x2000:
                name, at = "chr", a & 0x3FFF
                now = real["chr"][at]
            elif a & 0x3FFF < 0x3F00:
                name, at = "nt", 0x2000 | a & 0xFFF
                now = real["nt"][at - 0x2000]
            else:
                name, at = "pal", 0x3F00 | a & 0x1F
                now = real["pal"][at - 0x3F00]
            if now != b:
                break
            same += 1
            spots.append((name, at))
        if same >= 8 or same == len(data):
            for name, at in spots:
                out[name].add(at)
    out["ram"] -= {a for lo, hi in WORK_AREA for a in range(lo, hi + 1)}
    return out


def split(where, spots, way, held):
    """違う番地の一覧を、（違い, {違ってよい所の名前: 数}）に分ける。way は ALLOWED の渡り方の文字（「Aa」のように 2 つでもよい）。"""
    bad, fine = [], {}
    rows = [(lo, hi, name) for w, lo, hi, name, ways in ALLOWED if w == where and set(way) & set(ways)]
    for a in spots:
        name = next((n for lo, hi, n in rows if lo <= a <= hi), None)
        if name is None or a in held.get(where, ()):
            bad.append(a)
        else:
            fine[name] = fine.get(name, 0) + 1
    return bad, fine


def spans(spots, limit=6):
    """番地の並びを「12 バイト：$0200-$0205、…」の形の文字にする。"""
    out = []
    for a in spots:
        if out and out[-1][1] == a - 1:
            out[-1][1] = a
        else:
            out.append([a, a])
    text = "、".join(f"${lo:04X}" + (f"-${hi:04X}" if hi > lo else "") for lo, hi in out[:limit])
    return f"{len(spots)} バイト：{text}" + (f" ほか {len(out) - limit} か所" if len(out) > limit else "")


def compare(a, b, files, tol=0, scene="normal"):
    """2 つの結果を比べ、（違い, 違ってよい所の違い, 参考）の 3 つの辞書を返す。a が本物、b が自作。

    tol は、渡った時刻のずれ（サイクル）をどこまで同じとみなすか。フレームの番号と走査線は、必ず比べる。
    """
    diff, fine, note = {}, {}, {}
    err = lambda r: "、".join("戻らない" if x["error"] is None else f"{x['error']:02X}" for x in r["loads"]) or "LoadFiles を通らない"
    if err(a) != err(b):
        diff["読み込みの結果"] = f"{err(a)} / {err(b)}"
    if a["way"] != b["way"]:
        diff["渡り方"] = f"{a['way']}（${a['pc']:04X}）/ {b['way']}（${b['pc']:04X}、{b['why']}）"
        return diff, fine, note                       # 渡り方が違えば、その先の値を比べても意味が無い
    if a["way"] == "渡らない":
        return diff, fine, note
    if a["pc"] != b["pc"]:
        diff["渡る番地"] = f"${a['pc']:04X} / ${b['pc']:04X}"
    if a["frame"] != b["frame"]:
        diff["渡るフレーム"] = f"{a['frame']} / {b['frame']}（{b['frame'] - a['frame']:+d}）"
    if a["line"] != b["line"]:
        diff["走査線"] = f"{a['line']} / {b['line']}"
    gap = (b["dots"] - a["dots"]) / 3                 # フレームの頭からの時刻の差。1 サイクル＝3 点
    if abs(gap) > tol:
        (note if a["way"] == "B" else diff)["フレームの中の時刻"] = f"{gap:+.1f} サイクル"
    for i, (p, q) in enumerate(zip(a["loads"], b["loads"])):   # 途中の節目は、ずれの出どころを探すための参考
        for k, name in (("start", "始まり"), ("back", "終わり")):
            if p.get(k) != q.get(k):
                note[f"読み込み {i + 1} 回目の{name}"] = f"フレーム {p.get(k)} / {q.get(k)}"
    held, way = kept(a, files), a["way"] + ("a" if a["way"] == "A" and scene != "normal" else "")
    regs = [f"{k.upper()} {a[k]:02X}/{b[k]:02X}" for k in "axy" if a[k] != b[k]]
    if a["flags"] != b["flags"]:
        regs.append(f"P {flag_text(a['flags'])}/{flag_text(b['flags'])}")
    if regs and a["way"] == "B":
        fine[MOMENT] = len(regs)
    elif regs:
        diff["レジスター"] = "、".join(regs)
    if a["s"] != b["s"]:
        diff["スタックの位置"] = f"{a['s']:02X} / {b['s']:02X}"
    for key, base, title in (("ram", 0, "RAM"), ("prg", 0x6000, "RAM（$6000〜）"), ("chr", 0, "VRAM（絵）"),
                             ("nt", 0x2000, "VRAM（画面の表）"), ("pal", 0x3F00, "パレット"), ("oam", 0, "OAM")):
        spots = [base + i for lo, hi in ranges(a[key], b[key]) for i in range(lo, hi + 1)]
        bad, ok = split(key, spots, way, held)
        fine.update({n: fine.get(n, 0) + c for n, c in ok.items()})
        if bad:
            diff[title] = spans(bad)
    want = sorted(k for k in set(a["reg"]) | set(b["reg"]) if a["reg"].get(k) != b["reg"].get(k))
    bad, ok = split("reg", want, way, held)
    fine.update(ok)
    text = lambda r, k: f"{r['reg'][k]:02X}" if k in r["reg"] else "書かない"
    if bad:
        diff["機器のレジスター"] = "、".join(f"${k:04X} {text(a, k)}/{text(b, k)}" for k in bad)
    if a["way"] != "C" and a["ppu"]["v"] != b["ppu"]["v"]:   # 絵を最後にどこへ書いたかで決まる。絵を出し始める時に、控え t から
        fine["最後に触った VRAM の番地"] = fine.get("最後に触った VRAM の番地", 0) + 1   # 入れ直されるので、ゲームには見えない
    ppu = [f"{k} {a['ppu'][k]:X}/{b['ppu'][k]:X}" for k in a["ppu"] if a["ppu"][k] != b["ppu"][k] and (k != "v" or a["way"] == "C")]
    if ppu:
        diff["PPU の番地の状態"] = "、".join(ppu)
    return diff, fine, note


# ---------------------------------------------------------------- まとめて流す

def cached(rom, path, drive, scene, seed, folder):
    """本物の結果を返す。前に動かした物が残っていればそれを使い、無ければ動かして残す。

    BIOS・道具・ディスク・場面のどれかが変われば、鍵が変わるので動かし直す。folder が空なら貯めない。
    """
    if not folder:
        return boot(rom, path, drive, scene, seed)
    here, st = Path(__file__).resolve().parent, Path(path).stat()
    key = hashlib.sha256(rom)
    for name in ("fds_sim.py", "boot_compare.py"):
        key.update((here / name).read_bytes())
    key.update(repr((Path(path).name, st.st_size, st.st_mtime_ns, drive, scene, seed)).encode())
    file = Path(folder) / (key.hexdigest()[:32] + ".bin")
    try:
        return pickle.loads(zlib.decompress(file.read_bytes()))
    except (OSError, zlib.error, pickle.PickleError, EOFError):   # 無い、または書きかけ
        pass
    r = boot(rom, path, drive, scene, seed)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(zlib.compress(pickle.dumps(r), 1))
    return r


def job(arg):
    """1 つの起動を両方の BIOS で動かして比べる（別のプロセスで動く）。"""
    real, mine, no, path, drive, scene, seed, tol, folder = arg
    out = dict(no=no, name=Path(path).name, drive=drive, scene=scene, skip="", diff={}, fine={}, note={})
    disk = Disk(path)
    out["skip"] = fits(scene, drive, disk)
    if out["skip"]:
        return out
    roms = [Path(p).read_bytes()[-8192:] for p in (real, mine)]
    a, b = cached(roms[0], path, drive, scene, seed, folder), boot(roms[1], path, drive, scene, seed)
    out["diff"], out["fine"], out["note"] = compare(a, b, boot_files(disk), tol, scene)
    brief = lambda r: dict(way=r["way"], pc=f"{r['pc']:04X}", frame=r["frame"], line=r["line"], cycles=r["cycles"],
                           s=f"{r['s']:02X}", loads=copy.deepcopy(r["loads"]))
    out["real"], out["mine"] = brief(a), brief(b)
    return out


def numbers(text, top):
    """「1-40,57」を番号の一覧に直す。空なら 1〜top の全部。"""
    out = []
    for part in filter(None, (text or f"1-{top}").split(",")):
        lo, _, hi = part.partition("-")
        out += range(int(lo), int(hi or lo) + 1)
    return [n for n in out if 1 <= n <= top]


def report(results, show):
    """場面とドライブごとの数・項目ごとの数・違いの例を、文字にして返す。"""
    lines, done = [], [r for r in results if not r["skip"]]
    for scene in SCENES:
        for drive in ("real", "block"):
            rs = [r for r in done if (r["scene"], r["drive"]) == (scene, drive)]
            if rs:
                ways = {}
                for r in rs:
                    ways[r["real"]["way"]] = ways.get(r["real"]["way"], 0) + 1
                lines.append(f"{scene}・{drive}：{len(rs)} 回、同じ {sum(not r['diff'] for r in rs)}、違う "
                             f"{sum(bool(r['diff']) for r in rs)}（本物の渡り方 "
                             + "、".join(f"{k} {n}" for k, n in sorted(ways.items())) + "）")
    for title, key in (("違い", "diff"), ("違ってよい所の違い", "fine"), ("参考", "note")):
        count = {}
        for r in done:
            for k in r[key]:
                count.setdefault(k, []).append(r)
        if count:
            lines.append(f"\n{title}（項目：回数、番号の例）")
            for k, rs in sorted(count.items(), key=lambda t: -len(t[1])):
                lines.append(f"  {k}：{len(rs)}（" + "、".join(str(n) for n in sorted({r['no'] for r in rs})[:8]) + "）")
    bad = [r for r in done if r["diff"]]
    if bad and show:
        lines.append("\n違いの例（本物 / 自作）")
        for r in bad[:show]:
            lines.append(f"[{r['no']} {r['name']}・{r['scene']}・{r['drive']}]")
            lines += [f"    {k}：{v}" for k, v in r["diff"].items()] + [f"    （参考）{k}：{v}" for k, v in r["note"].items()]
    skipped = len(results) - len(done)
    lines.append(f"\n合計 {len(done)} 回：同じ {len(done) - len(bad)}、違う {len(bad)}" + (f"（試せない組 {skipped}）" if skipped else ""))
    return "\n".join(lines)


def main():
    """コマンドの引数を読み、起動を比べて、まとめを画面に、全部の結果を JSON に出す。"""
    ap = argparse.ArgumentParser(description="電源を入れてからゲームへ渡すまでを、本物と自作の BIOS で比べる")
    ap.add_argument("real", help="本物の BIOS（読むだけ）")
    ap.add_argument("mine", help="自作の BIOS")
    ap.add_argument("--range", help="ゲームの番号（1 から。例 1-40,57）")
    ap.add_argument("--disk", help="一覧の代わりに使う、ディスクの画像 1 つ")
    ap.add_argument("--list", default=setting("games_list"), help="ゲームのファイル名の一覧（JSON）")
    ap.add_argument("--games", default=setting("games_dir"), help="ディスクの画像のフォルダ（読むだけ）")
    ap.add_argument("--drive", default="real,block", help="ドライブの形")
    ap.add_argument("--scene", default="normal", help="場面（all で全部）")
    ap.add_argument("--seed", type=int, default=1, help="RAM を埋める乱数と、電源を入れる瞬間の種")
    ap.add_argument("--cycle-tol", type=float, default=0, help="渡る時刻のずれを、何サイクルまで同じとみなすか")
    ap.add_argument("--jobs", type=int, default=4, help="同時に動かす数（10 まで）")
    ap.add_argument("--show", type=int, default=5, help="違いの例を何件まで出すか")
    ap.add_argument("--cache", default=setting("cache_dir") or "", help="本物の結果を貯める所（空の文字なら貯めない）")
    ap.add_argument("--out", help="結果の JSON を書くファイル")
    o = ap.parse_args()
    scenes = SCENES if o.scene == "all" else o.scene.split(",")
    drives = o.drive.split(",")
    if set(scenes) - set(SCENES) or set(drives) - {"real", "block"}:
        ap.error("場面かドライブの名前が違います")
    if o.cache:
        try:
            check_place(Path(o.cache) / "x.bin")      # 貯める物はゲームの中身を含む
        except PlaceError as e:
            ap.error(str(e))
    if o.disk:
        games = [(1, o.disk)]
    elif not (o.list and o.games):
        ap.error("--disk か、--list と --games の両方が要る（local_settings.json に書いてもよい）")
    else:
        names = json.loads(Path(o.list).read_text(encoding="utf-8-sig"))
        games = [(n, str(Path(o.games) / names[n - 1])) for n in numbers(o.range, len(names))]
    if not games:
        ap.error("その番号のゲームが無い")
    work = [(o.real, o.mine, n, p, d, s, o.seed + n, o.cycle_tol, o.cache) for n, p in games for s in scenes for d in drives]
    if o.jobs <= 1 or len(work) == 1:
        results = [job(w) for w in work]
    else:
        with ProcessPoolExecutor(min(o.jobs, 10)) as ex:
            results = list(ex.map(job, work))
    print(report(results, o.show))
    if o.out:
        Path(o.out).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    if all(r["skip"] for r in results):               # 1 つも試していないのに「違い 0」と読まれないように
        print("試せた組が 1 つも無い")
        return 1
    return 1 if any(r["diff"] for r in results) else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")      # Windows の画面でも、日本語がそのまま出るように
    sys.exit(main())
