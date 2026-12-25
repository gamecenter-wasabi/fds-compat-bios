"""difftest.py の試験の書き方・hybrid.py・boot_compare.py が正しいかを確かめる試験。

使い方
    python test_tools.py                                     BIOS もゲームも要らない試験（数秒）
    python test_tools.py break 本物.rom E1F8-E7BA 60           本物の、この範囲の 60 か所を 1 バイトずつ変えた ROM を作り
                                                             （メモリーの中だけ）、cases_*.json が気付く数を数える
    python test_tools.py bootbreak 本物.rom EE24-EFF4 40       同じ事を boot_compare.py で行う（ゲーム 2 本で 6 場面）
break と bootbreak は、--seed 数 で変える所の選び方、--jobs 数 で同時に動かす数（10 まで）を決められる。
気付かなかった所は番地と、裏返したビットを出す。命令の働きが変わらない所（書く先が繰り返しの番地になるだけ、など）も
混じるので、1 つずつ逆アセンブルして理由を確かめる事。ROM の中身は画面に出さない。
"""
import json
import random
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boot_compare as bc  # noqa: E402
import difftest as dt  # noqa: E402
import hybrid  # noqa: E402
import local_settings as ls  # noqa: E402
from fds_sim import Disk, Machine, decode_side, make_side  # noqa: E402

HERE = Path(__file__).resolve().parent


def rom_of(parts, reset=0xE000):
    """小さなプログラム {番地: difftest.tiny の書き方} を並べた 8KB の ROM。残りは正式でない命令 $02。"""
    r = bytearray(b"\x02" * 0x2000)
    for a, text in parts.items():
        code = dt.tiny(text, a)
        r[a - 0xE000:a - 0xE000 + len(code)] = code
    r[0x1FFA:] = bytes((0, 0xE1, reset & 255, reset >> 8, 0, 0xE1))
    return bytes(r)


def fails(func, *arg, error=Exception):
    """func が、決まった種類のエラーで断るか。"""
    try:
        func(*arg)
    except error:
        return True
    return False


# ---------------------------------------------------------------- BIOS の要らない試験

def test_tiny():
    """小さなプログラムの書き方が、正しい機械語になる。"""
    want = "a901" "8d2540" "b10a" "d0f7" "6cfcdf" "0a" "eaeaea" "1234"
    got = dt.tiny("LDA #01; STA $4025; LDA (0A),Y; BNE 0400; JMP (DFFC); ASL; NOP *3; =12 34", 0x0400)
    assert got.hex() == want, got.hex()
    assert fails(dt.tiny, "LDA 123", 0) and fails(dt.tiny, "BNE 0600", 0x0400) and fails(dt.tiny, "XYZ", 0)
    return "8 通りの書き方"


def test_expand():
    """vary と drives を広げ、組の中は項目ごとに重なる。"""
    c = dict(name="n", ram={"00": 1, "01": 2}, vary=[{}, {"name": "v", "ram": {"01": 9}, "a": 5}], drives=["real", "block"])
    out = dt.expand(c)
    assert [x["name"] for x in out] == ["n", "n〔block〕", "n：v", "n：v〔block〕"]
    assert out[2]["ram"] == {"00": 1, "01": 9} and out[0]["ram"] == {"00": 1, "01": 2} and out[3]["drive"] == "block"
    return "4 つに広がる"


def test_harm():
    """ディスクの壊し方が狙いどおりで、crc と flip は 2 度で元に戻る。"""
    side = make_side([dict(id=0, name="A", addr=0x6000, type=0, data=bytes(range(1, 60)))])
    d = Disk(sides=[side])
    first = bytes(d.tracks[0])
    d.harm(0, 3, "crc")
    assert [b["crc_ok"] for b in decode_side(d.tracks[0])] == [True, True, True, False]
    d.harm(0, 3, "crc")
    d.harm(0, 3, "flip", 2, 0x80)
    b = decode_side(d.tracks[0])
    assert b[3]["crc_ok"] and b[3]["data"][2] == 2 ^ 0x80
    d.harm(0, 3, "flip", 2, 0x80)
    assert bytes(d.tracks[0]) == first
    where = decode_side(d.tracks[0])[2]["pos"]
    d.harm(0, 2, "gap", 60)                           # ふつうの 122 バイトから 60 バイトへ
    assert decode_side(d.tracks[0])[2]["pos"] == where - 62
    d.harm(0, 3, "cut", 10)
    assert len(d.tracks[0]) == decode_side(first)[3]["pos"] - 62 + 10
    return "crc・flip・gap・cut"


def test_before():
    """前の手順はいつも本物で動き、試したい処理だけが自作になる。狙い（aim）の外れも分かる。"""
    real = rom_of({0xE100: "LDA #11; STA 10; RTS", 0xE200: "LDA 10; CLC; ADC #01; STA 11; RTS"})
    mine = rom_of({0xE100: "LDA #77; STA 10; RTS", 0xE200: "LDA 10; CLC; ADC #02; STA 11; RTS"})
    c = dt.resolve(dict(name="t", entry="E200", before="JSR E100", aim={"a": "12"}), 1)
    a, b = dt.run_one(real, c, real), dt.run_one(mine, c, real)
    assert (a["a"], b["a"]) == (0x12, 0x13), (a["a"], b["a"])      # 自作の E100 が動いていれば 79 になる
    assert not dt.missed(a, c["aim"]) and dt.missed(b, c["aim"])
    assert set(dt.compare(a, b, c)[0]) == {"a", "ram"}
    c["before"] = "PHA"                               # スタックがずれる手順は断る
    assert fails(dt.run_one, real, c, real, error=dt.BeforeError)
    return "差し替えは試す処理だけ"


def test_cases():
    """試験の一覧が全部読めて、名前が重ならず、前の手順とプログラムが機械語に直る。"""
    text = []
    for f in sorted(HERE.glob("cases_*.json")):
        cases = [dt.resolve(c, 1) for c in dt.load_cases(f)]
        names = [c["name"] for c in cases]
        if f.name != "cases_basic.json":
            assert len(set(names)) == len(names), [n for n in names if names.count(n) > 1]
        for c in cases:
            dt.tiny(c.get("before", ""), dt.BEFORE)
            dt.allowed(c)
        text.append(f"{f.stem} {len(cases)}")
    return "、".join(text)


def test_hybrid():
    """範囲の中と、そこから使う自由な区画だけが自作になる。危ない置き場所と、命令の途中の端は断る。"""
    from asm6502 import assemble
    source = """.at $E100
One: JMP Body
.at $E105
.ds 251, 0
.at $E200
Two: LDA #1
 RTS
.at $E300
 JMP $E400
.segment body
Body: LDX #5
 RTS
.endsegment
"""
    with tempfile.TemporaryDirectory(dir=ls.setting("temp_dir")) as t:    # 設定が無ければ、OS の一時フォルダ
        (Path(t) / "a.asm").write_text(source, encoding="utf-8")
        r = assemble(str(Path(t) / "a.asm"))
    real, (seg, n, _) = b"\xbb" * 0x2000, r.segments[0]
    rom, info = hybrid.build(real, r, [(0xE100, 0xE104)])
    changed = {0xE000 + i for i in range(0x2000) if rom[i] != 0xBB}
    assert changed == {0xE100, 0xE101, 0xE102} | set(range(seg, seg + n)), sorted(map(hex, changed))
    assert info["missing"] == [(0xE103, 0xE104)] and not info["unsure"], info
    rom, info = hybrid.build(real, r, [(0xE100, 0xE104)], follow=False, blank=True)
    assert rom[0x103:0x105] == b"\x02\x02" and info["unsure"] == [(0xE100, seg)]
    assert hybrid.build(real, r, [(0xE300, 0xE302)])[1]["unsure"] == [(0xE300, 0xE400)]
    assert fails(hybrid.build, real, r, [(0xE100, 0xE101)], error=hybrid.HybridError)
    # 書いてよい場所の判断。設定ファイルの中身で結果が変わらないように、断るドライブはここで決める
    with tempfile.TemporaryDirectory(dir=ls.setting("temp_dir")) as t, mock.patch.dict(ls.SETTINGS, {"forbidden_drives": []}):
        t = Path(t)
        (t / "repo" / ".git").mkdir(parents=True)
        for bad in (HERE / "x.rom", HERE.parent / "x.rom", t / "repo" / "sub" / "x.rom"):
            assert fails(ls.check_place, bad, error=ls.PlaceError), bad
        assert fails(ls.check_place, t / "b.rom", t / "sub" / ".." / "b.rom", error=ls.PlaceError)
        assert ls.check_place(t / "b.rom", t / "a.rom") == Path(t / "b.rom").resolve()
        if t.drive:                                   # ドライブの名前があるのは Windows だけ
            ls.SETTINGS["forbidden_drives"] = [t.drive.lower()]
            assert fails(ls.check_place, t / "b.rom", error=ls.PlaceError)
    return f"入れた区画 {n} バイト"


def mini(tail="", error="00"):
    """boot_compare の試験用の、とても小さい「BIOS」。LoadFiles は何も読まずに、引数を飛ばして error を返す。"""
    return rom_of({0xE000: f"SEI; LDX #FF; TXS; LDA #2F; STA 4025; JSR E1F8; =00 00 00 00; {tail}; JMP (DFFC)",
                   0xE1F8: f"PLA; CLC; ADC #04; TAX; PLA; ADC #00; PHA; TXA; PHA; LDA #{error}; RTS"})


def test_boot():
    """起動の比べが、渡った瞬間の違いを見つけ、違ってよい所は名前を付けて分ける。"""
    disk = Disk(sides=[make_side([dict(id=0, name="A", addr=0x0200, type=0, data=bytes(range(100, 120)))])])
    old, bc.Disk = bc.Disk, lambda p: disk
    try:
        run = lambda rom, scene="normal": bc.boot(rom, "x", "real", scene, 3)
        base = run(mini())
        assert base["way"] == "A" and [x["error"] for x in base["loads"]] == [0], base["way"]
        cases = [("LDA #55; STA 0700", {"RAM", "フレームの中の時刻", "レジスター"}, set()),
                 ("STA 0250", {"フレームの中の時刻"}, {"起動画面のスプライトの表の残り"}),
                 ("STA 30", {"フレームの中の時刻", "RAM"}, set()),
                 ("STA 7000", {"フレームの中の時刻", "RAM（$6000〜）"}, set()),
                 ("STA 4001", {"フレームの中の時刻"}, {"起動画面の音"}),
                 ("STA 4026", {"フレームの中の時刻", "機器のレジスター"}, set()),
                 ("PHA", {"フレームの中の時刻", "スタックの位置"}, {"スタックの残り"})]
        for tail, want, fine in cases:
            d, f, _ = bc.compare(base, run(mini(tail)), [])
            assert set(d) == want and set(f) == fine, (tail, d, f)
        assert not bc.compare(base, run(mini()), [])[0]
        assert "読み込みの結果" in bc.compare(base, run(mini(error="27")), [])[0]
        # 小さな「BIOS」はファイルを読まないので、読まれた形を手で作る。残っているなら、違ってよい所には数えない
        a, b = dict(base), run(mini("STA 0205"))
        ram = bytearray(a["ram"])
        ram[0x200:0x214] = bytes(range(100, 120))
        a["ram"] = bytes(ram)
        assert "RAM" in bc.compare(a, b, bc.boot_files(disk))[0]
        assert "RAM" not in bc.compare(a, b, [])[0]
    finally:
        bc.Disk = old
    return f"{len(cases)} 通りの違い"


# ---------------------------------------------------------------- 本物の 1 バイトを変えて、気付くかを数える

def work_init(kind, real, data):
    """別のプロセスの初めに 1 回だけ、本物・試験・本物の結果を受け取る。"""
    global WORK
    WORK = SimpleNamespace(kind=kind, real=real, data=data)
    bc.GIVE_UP = 1700                                 # 渡らなくなった起動を早めに諦める。ここの場面は、本物なら 1450 までに渡る


def base_of(arg):
    """試験 1 つの、本物の結果。"""
    kind, real, c = arg
    return dt.run_one(real, c, real) if kind == "break" else bc.boot(real, c[0], c[1], c[2], 1)


def broken(arg):
    """番地 a のビット bit を裏返した ROM で試験を順に流し、初めて気付いた試験の名前を返す。気付かなければ None。"""
    a, bit = arg
    rom = bytearray(WORK.real)
    rom[a - 0xE000] ^= bit
    for c, r in WORK.data:
        if WORK.kind == "break":                      # 戻って来なくなった時に長く待たない。40 万サイクルの余裕
            c = {**c, "max_cycles": r["cycles"] + 400_000} if r["end"] == "戻った" else c
            got = dt.run_one(bytes(rom), c, WORK.real)
            diff = dt.compare(r, got, c, 0)[0]
            if diff or dt.undecided(r, got, c, diff):     # 「判定不能」も、同じとは言えないので気付いた方に数える
                return a, bit, c["name"]
        else:
            got = bc.boot(bytes(rom), c[0], c[1], c[2], 1)
            if bc.compare(r, got, bc.boot_files(Disk(c[0])), 0, c[2])[0]:
                return a, bit, f"{Path(c[0]).stem}・{c[2]}・{c[1]}"
    return a, bit, None


def break_test(kind, real, area, count, seed, jobs):
    """break・bootbreak の本体。気付いた数と、気付かなかった番地を出す。"""
    real, rnd = Path(real).read_bytes()[-8192:], random.Random(seed)
    if kind == "break":                               # 基本の試験は入力が乱数なので、種を変えて 8 回分使う
        cases = [dt.resolve(c, c.get("seed", 1 + k)) for f in sorted(HERE.glob("cases_*.json"))
                 for c in dt.load_cases(f) for k in range(8 if f.stem == "cases_basic" else 1)]
    else:                                             # 11＝起動がいちばん短い組、3＝NMI で抜けるゲーム
        names = json.loads(Path(bc.LIST).read_text(encoding="utf-8-sig"))
        cases = [(f"{bc.GAMES}/{names[n - 1]}", d, s) for n, s, d in (
            (11, "reset", "real"), (11, "normal", "block"), (3, "normal", "real"), (11, "license", "block"),
            (11, "crc", "block"), (11, "late", "real"))]
    lo, hi = hybrid.parse_range(area)
    spots = [(a, 1 << rnd.randrange(8)) for a in sorted(rnd.sample(range(lo, hi + 1), min(count, hi + 1 - lo)))]
    with ProcessPoolExecutor(jobs) as ex:
        base = list(ex.map(base_of, [(kind, real, c) for c in cases], chunksize=8 if kind == "break" else 1))
    data = sorted(zip(cases, base), key=lambda t: t[1]["cycles"])       # 速い試験から流す
    with ProcessPoolExecutor(jobs, initializer=work_init, initargs=(kind, real, data)) as ex:
        got = list(ex.map(broken, spots))
    miss = [f"${a:04X}（値 {bit:02X}）" for a, bit, name in got if name is None]
    print(f"{len(got)} か所を 1 つずつ変えた：気付いた {len(got) - len(miss)}、気付かない {len(miss)}　" + "、".join(miss))


def main():
    """引数に合わせて試験を選んで流す。"""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argv, opt = sys.argv[1:], {"--seed": 1, "--jobs": 6}
    for k in opt:
        if k in argv:
            i = argv.index(k)
            opt[k] = int(argv[i + 1])
            del argv[i:i + 2]
    if argv and argv[0] in ("break", "bootbreak"):
        break_test(argv[0], argv[1], argv[2], int(argv[3]), opt["--seed"], min(opt["--jobs"], 10))
        return 0
    tests = [(k, f) for k, f in globals().items() if k.startswith("test_")]
    for name, func in tests:
        t = time.time()
        text = func()
        print(f"合格 {name[5:]:8} {text}（{time.time() - t:.1f} 秒）：{func.__doc__.splitlines()[0]}")
    print(f"全部 {len(tests)} 種の試験が合格")
    return 0


if __name__ == "__main__":
    sys.exit(main())
