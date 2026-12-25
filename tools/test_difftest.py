"""difftest.py が、間違った自作の BIOS や間違った試験を「同じ」と言わない事を確かめる試験。

使い方
    python test_difftest.py                 自分で書いた小さな ROM だけで出来る試験（BIOS は要らない）
    python test_difftest.py bios 本物.rom     本物の ROM をわざと 1 バイトずつ壊して、比べる道具が気付く事も確かめる
本物の ROM の中身は、画面にもファイルにも出さない（壊した ROM は一時フォルダに書き、終わったら消す）。
"""
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import difftest  # noqa: E402
from fds_sim import decode_side  # noqa: E402

DISK = {"make": [[0, "A", "6000", 0, "0040"], [1, "B", "6100", 0, "0030"]]}   # 道具がその場で作るディスク


def rom_of(code, **more):
    """機械語 code を $E000 に置いた 8KB の ROM を作る。残りは NOP。more は at_E100=[…] の形で、ほかの番地に置く物。

    割り込みの入口は、NMI・IRQ とも $E1F0（$4030 を読んで片付け、A を元に戻して RTI）。
    """
    r = bytearray(b"\xea" * 0x2000)
    for a, c in {0xE000: code, 0xE1F0: [0x48, 0xAD, 0x30, 0x40, 0x68, 0x40],
                 **{int(k[3:], 16): v for k, v in more.items()}}.items():
        r[a - 0xE000:a - 0xE000 + len(c)] = bytes(c)
    r[0x1FFA:] = bytes((0xF0, 0xE1, 0, 0xE0, 0xF0, 0xE1))
    return bytes(r)


def run(a, b, /, touch=None, **case):
    """ROM a と b（命令の並びか 8KB）を同じ試験で比べ、job と同じ形の結果を返す。

    touch=(関数, 関数) を渡すと、動き始めて 2 サイクルの所で、それぞれの機械に関数をかける（ディスクに書いた事にする）。
    """
    case = difftest.resolve({"name": "t", "entry": "E000", "max_cycles": 100_000, **case}, 1)
    out = []
    keep = difftest.setup
    for i, rom in enumerate((a, b)):
        def setup(*args, i=i):
            """本物の setup の後に、touch の予定を足す。"""
            m, org = keep(*args)
            m.at(m.cyc + 2, touch[i])
            return m, org
        difftest.setup = setup if touch else keep
        try:
            out.append(difftest.run_one(rom if len(rom) == 8192 else rom_of(rom), case))
        finally:
            difftest.setup = keep
    diff, note = difftest.compare(*out, case)
    return dict(diff=diff, note=note, unsure=difftest.undecided(*out, case, diff))


def refused(**case):
    """試験の書き方の間違いとして断られる事を確かめる。"""
    try:
        run([0x60], [0x60], **case)
    except difftest.CaseError:
        return
    raise AssertionError(f"断られなかった：{case}")


def command(folder, *args):
    """difftest.py をコマンドとして動かし、（終わりの番号、画面の文字）を返す。"""
    p = subprocess.run([sys.executable, str(HERE / "difftest.py"), *map(str, args)], cwd=folder, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    return p.returncode, p.stdout + p.stderr


# ---------------------------------------------------------------- 合否の決め方

def test_undecided():
    """両方が戻って来ない・両方が正式でない命令に当たった時は、判定不能になる。書いてある時だけ、待ち続けてよい。"""
    a, b = rom_of([0x4C, 0, 0xE0]), rom_of([0x4C, 0x10, 0xE0], at_E010=[0x4C, 0x10, 0xE0])
    r = run(a, b)
    assert not r["diff"] and "戻って来ない" in r["unsure"]
    assert not run(a, b, aim={"end": "戻って来ない"})["unsure"]
    assert run(a, b, aim={"end": "戻った"})["unsure"]
    for x, y in ((0x02, 0x12), (0x02, 0x02)):         # 違う命令でも同じ命令でも、その先は試せていない
        r = run([x], [y])
        assert not r["diff"] and "命令の誤り" in r["unsure"]
        assert run([x], [y], aim={"end": "戻って来ない"})["unsure"]
    r = run([0x60], [0x02])                           # 片方だけなら、ふつうの違い
    assert "end" in r["diff"] and not r["unsure"]
    assert run([0x02], [0x60], ignore=["end", "ret", "s", "cycles"])["unsure"]   # 終わり方を見ない試験でも、同じとは言わない
    return "8 通り"


def test_bad_cases():
    """両方の ROM を同じ物に書き換えてしまう指定や、綴りの間違いを断る。"""
    refused(ram={"E000": "60"})
    refused(ram={"DFFF": "00 60"})
    refused(ram={"0800": "55"})                       # 本体の RAM のくり返し。CPU からは $0000 に見える所
    refused(ram={"4025": "00"})
    refused(ram={"5FFF": "00 00"})
    refused(code={"E000": "RTS"})
    refused(org="E000")
    refused(org="5FFE")
    refused(code={"5000": "RTS"})                     # JSR を置く所と重なる
    refused(oam={"F8": "00 " * 9})
    refused(vram={"3FFF": "00 00"})
    refused(regs=[["0100", "C0"]])
    refused(via="jsrr")
    refused(disk={**DISK, "swap": [[100, "ejct"]]})
    refused(machine={"log": False})
    refused(strict=["raeds"])
    try:
        difftest.expand(dict(name="t", vary=[]))
        raise AssertionError("空の vary が通った")
    except difftest.CaseError:
        pass
    ok = run([0x60], [0x60], ram={"DFFF": "00", "07FF": "00"}, oam={"F8": "00 " * 8}, vram={"3FFF": "00"}, regs=[["2000", "10"]])
    assert not ok["diff"] and not ok["unsure"]
    m, _ = difftest.setup(rom_of([0x60]), difftest.resolve(dict(name="t", via="reset", regs=[["2000", "90"]]), 1))
    assert m.ppuctrl == 0x90                          # 電源を入れる所からの試験でも、指定した書き込みは効く
    return "17 種を断る"


# ---------------------------------------------------------------- 比べる物

def test_disk():
    """ディスクの生の並びの違いを、種類ごとに見つける。書き始めの時刻のずれで変わる物だけは参考にする。"""
    nops = [0xEA] * 4 + [0x60]

    def both(f, g):
        """本物の側に f、自作の側に g の書き換えをした時の結果。"""
        def wrap(h):
            def change(m):
                h(m.disk)
                m.disk.dirty[0] = True
            return change
        return run(nops, nops, touch=(wrap(f), wrap(g)), disk=DISK)

    def poke(block, place, value):
        """ブロックの頭から place の所を value にする（−1 は印、中身の大きさより後ろは CRC）。"""
        def f(d):
            d.tracks[0][decode_side(d.tracks[0])[block]["pos"] + place] = value
        return f
    assert not both(lambda d: None, lambda d: None)["diff"]
    boot = both(lambda d: d.harm(0, 0, "set", 25, 15), lambda d: d.harm(0, 0, "set", 25, 1))["diff"]["disk"]
    assert "ブロック 0 の中身（25 バイト目から 1 バイト）" in boot
    assert "CRC" in both(poke(3, 65, 1), poke(3, 65, 2))["diff"]["disk"]      # どちらも合わない CRC でも、値の違いを見る
    assert "ブロック 1 の" in both(lambda d: None, poke(1, -1, 1))["diff"]["disk"]      # 空白の終わりの印が $80 でない
    assert "disk" in both(lambda d: None, lambda d: d.harm(0, 5, "cut", 10))["diff"]
    # 最後のブロックの後ろに、ブロックとして読めない物を書いた
    end = lambda d: decode_side(d.tracks[0])[-1]["pos"] + 0x31 + 2
    junk = lambda n: lambda d: d.tracks[0].__setitem__(slice(end(d) + 50, end(d) + 53), bytes((9, 9, n)))
    assert "後ろ" in both(lambda d: None, junk(1))["diff"]["disk"]
    assert "後ろ" in both(junk(1), junk(2))["diff"]["disk"]

    def later(d):
        """ブロック 2 からを、1 バイト遅れて書いた形にする。"""
        t = d.tracks[0]
        t.insert(decode_side(t)[2]["pos"] - 1, 0)
        del t[-1]
    r = both(lambda d: None, later)
    assert not r["diff"] and "123" in r["note"]["gaps"]
    assert "gaps" in difftest.NOTES

    # 面の取り違え：2 面とも同じ中身で、違う面に同じ物を書いた
    keep = difftest.made_disk
    difftest.made_disk = lambda text: difftest.Disk(sides=[difftest.make_side([])] * 2)
    try:
        def write(side):
            def f(m):
                m.disk.harm(side, 1, "set", 1, 5)
                m.disk.dirty[side] = True
            return f
        assert "書いた面 0/1" in run(nops, nops, touch=(write(0), write(1)), disk=DISK)["diff"]["disk"]
        assert not run(nops, nops, touch=(write(1), write(1)), disk=DISK)["diff"]
    finally:
        difftest.made_disk = keep
    # 試験の道具が壊しただけの違い（片方が先に終わった）は、BIOS の違いではない
    assert "disk" not in run([0x60], [0xEA] * 40 + [0x60], disk={**DISK, "swap": [[30, "harm", 1, "crc"]]})["diff"]
    return "10 種"


def test_side_effects():
    """割り込みの回数、読むだけで変わるレジスター、終わった後に残る状態の違いを見つける。"""
    timer = [["4020", "08"], ["4021", "00"], ["4022", "02"]]      # 8 サイクル後に 1 回だけのタイマー
    r = run([0x58] + [0xEA] * 12 + [0x78, 0x60], [0xEA] * 13 + [0x78, 0x60], regs=timer)
    assert r["diff"]["irq"] == "1 / 0 回" and "tflag 0/1" in r["diff"]["state"]
    r = run([0xAD, 0x16, 0x40, 0xA9, 0, 0x60], [0xAD, 0, 0x60, 0xA9, 0, 0x60], cycle_tol=0)   # LDA $4016 と LDA $6000
    assert set(r["diff"]) == {"state"} and "sh" in r["diff"]["state"] and "$4016 1/0" in r["note"]["reads"]
    r = run([0xAD, 7, 0x20, 0xA9, 0, 0x60], [0xAD, 0, 0x60, 0xA9, 0, 0x60], vram={"0000": "5A"}, ignore=["ppu"])
    assert r["diff"] == {"state": "rbuf"}             # VRAM の中身は出さない
    r = run([0xAD, 0x15, 0x40, 0xA9, 0, 0x60], [0xAD, 0, 0x60, 0xA9, 0, 0x60])
    assert not r["diff"] and "$4015 1/0" in r["note"]["reads"]
    assert "reads" in run([0xAD, 0x15, 0x40, 0xA9, 0, 0x60], [0xAD, 0, 0x60, 0xA9, 0, 0x60], strict=["reads"])["diff"]
    return "5 種"


def test_write_time():
    """書き込みの順番と値が同じでも、時刻のずれを出し、log_tol を超えたら違いに数える。"""
    a, b = [0x8D, 7, 0x20, 0xEA, 0x60], [0xEA, 0x8D, 7, 0x20, 0x60]      # STA $2007 と NOP の順番が逆
    r = run(a, b, cycle_tol=0)
    assert not r["diff"] and "+2 サイクル" in r["note"]["log_time"]
    assert not run(a, b, log_tol=2)["diff"]
    assert run([0x60], [0xEA, 0x60])["note"]["cycles"] == "6 / 8"          # RTS の 6 と、NOP の 2。数えない時も、参考には必ず出る
    assert set(run(a, b, log_tol=1)["diff"]) == {"log_time"}
    return "差 2 サイクル"


def test_stack():
    """積んで使い終わった所は参考に、積んでいない所を壊した時は RAM の違いにする。"""
    r = run([0xA9, 0, 0x60], [0xA9, 0x55, 0x8D, 4, 1, 0xA9, 0, 0x60])      # STA $0104
    assert "$0104" in r["diff"]["ram"]
    r = run([0x48, 0x68, 0x60], [0x09, 0, 0x60], a="77")                   # 積んですぐ取り出す（まとまりの中で終わる）
    assert not r["diff"] and "1 バイト" in r["note"]["stack"]
    nest = rom_of([0x20, 0, 0xE1, 0x60], at_E100=[0x48, 0x20, 0x10, 0xE1, 0x68, 0x60], at_E110=[0x60])
    r = run(nest, [0x09, 0, 0x60], a="77")                                  # 2 段の JSR と PHA
    assert not r["diff"] and "5 バイト" in r["note"]["stack"], r
    # TXS で大きく下げて、間の 1 バイトを STA で壊し、元へ戻す：TSX TXA LDX #$20 TXS LDX #$55 STX $0180 TAX TXS LDA #0 RTS
    low = [0xBA, 0x8A, 0xA2, 0x20, 0x9A, 0x58, 0xA2, 0x55, 0x8E, 0x80, 1, 0xAA, 0x9A, 0x78, 0xA9, 0, 0x60]
    ref = low[:8] + [0xEA, 0xEA, 0xEA] + low[11:]
    r = run(ref, low, ram={"0180": "00"})
    assert "$0180" in r["diff"]["ram"], r
    return "4 種"


def test_runaway():
    """自作の ROM がディスクを壊した時や、レジスターへ書き続けて戻らない時も、道具は止まらずに違いとして出す。"""
    # 30 サイクル後にブロック 1 を壊す試験で、片方は先にそのブロックを消している
    case = dict(disk={**DISK, "swap": [[30, "harm", 1, "crc"]]})
    nops, keep = [0xEA] * 40 + [0x60], lambda m: None
    wipe = lambda m: m.disk.harm(0, 0, "cut", 5)
    r = run(nops, nops, touch=(keep, wipe), **case)
    assert "unhurt 0/1" in r["diff"]["state"] and not r["unsure"]
    assert "ブロックが" in run(nops, nops, touch=(wipe, wipe), **case)["unsure"]     # 本物でも壊せないのは、試験の間違い
    loop, limit = [0x8D, 5, 0x20, 0x4C, 0, 0xE0], difftest.LOG_MAX     # STA $2005 ／ JMP $E000
    difftest.LOG_MAX = 1000
    try:
        r = run([0x60], loop, max_cycles=1_000_000)
        assert "戻って来ない" in r["diff"]["end"] and not r["unsure"]
        assert run(loop, loop, max_cycles=1_000_000)["unsure"]
        m, _ = difftest.setup(rom_of(loop), difftest.resolve(dict(name="t", entry="E000"), 1))
        try:
            m.run(1_000_000)
            raise AssertionError("上限で止まらなかった")
        except difftest.Endless:
            assert len(m.log) < 1000 + 30000 / 7 * 2   # 予定はいちばん遅くても 1 画面（約 29781 サイクル）に 1 回来る
    finally:
        difftest.LOG_MAX = limit
    return "4 種"


def test_basic_inputs():
    """基本の試験の一覧が、違いの出やすい入力になっている：フラグ、$2006 の書き込みの順番、引数の番地の下のバイト。"""
    case = next(c for c in difftest.load_cases(HERE / "cases_basic.json") if c["name"] == "LoadFiles（作ったディスク）")
    seen = [difftest.resolve(case, i) for i in range(40)]
    assert len({c["p"] for c in seen}) > 20 and {len(c["regs"]) for c in seen} == {0, 1}
    # 引数の番地の下が 0 や 2 だと、処理が使う 0 や回数の 2 と同じになり、入れ忘れや読み違いが結果に出ない
    assert (difftest.num(case["org"]) + 2) & 255 > 2 and all(b > 2 for b in difftest.as_bytes(case["args"]))
    return "4 項目"


def test_small():
    """長さの違う並び、同じ文字が 2 回あるフラグの指定。"""
    assert difftest.ranges(b"\1", b"\1\2") == [[1, 1]] and difftest.ranges(b"\1\2", b"\1") == [[1, 1]]
    assert not run([0x18, 0x60], [0x38, 0x60], ignore=["flags:CC"])["diff"]
    assert "flags" in run([0xA9, 0, 0x60], [0xA9, 1, 0x60], ignore=["flags:CC"])["diff"]
    return "3 種"


def test_seed_and_drive():
    """種の書いてある試験でも、回数の分だけ違う入力になる。試験で決めたドライブの形は、machine の組より強い。"""
    case = dict(name="t", entry="E000", seed=123, a="*")
    with tempfile.TemporaryDirectory(dir=HERE) as folder:
        rom = Path(folder, "a.rom")
        rom.write_bytes(rom_of([0x60]))
        rs = difftest.run_cases(rom, rom, [case], fuzz=40)
        assert len({r["case"]["a"] for r in rs}) > 20 and [r["case"]["seed"] for r in rs] == list(range(123, 163))
        again = difftest.run_cases(rom, rom, [rs[7]["case"]])
        assert again[0]["case"] == rs[7]["case"]
        for want in ("real", "block"):
            r = difftest.run_cases(rom, rom, [dict(name="t", entry="E000", machine="FCEUMM", drive=want, disk=DISK)])[0]
            assert r["real"]["drive"] == want
        assert difftest.run_cases(rom, rom, [dict(name="t", entry="E000", machine="FCEUMM")])[0]["real"]["drive"] == "block"
    return "40 個の種"


def test_command():
    """コマンドとして使った時の、終わりの番号と、条件の引き継ぎ。"""
    with tempfile.TemporaryDirectory(dir=HERE) as folder:
        at = lambda name: Path(folder, name)
        at("a.rom").write_bytes(rom_of([0xE6, 0x20, 0x60]))                 # INC $20
        at("b.rom").write_bytes(rom_of([0xEA, 0xE6, 0x20, 0x60]))           # 2 サイクル遅いだけ
        at("loop.rom").write_bytes(rom_of([0x4C, 0, 0xE0]))
        at("big.rom").write_bytes(bytes(8192) + rom_of([0xE6, 0x20, 0x60]))
        at("c.json").write_text(json.dumps({"cases": [{"name": "t", "entry": "E000", "max_cycles": 1000}]}), encoding="utf-8")
        at("stop.json").write_text(json.dumps({"cases": [{"name": "t", "entry": "E000", "ram": {"E000": "60"}}]}), encoding="utf-8")
        go = lambda *a: command(folder, *a)
        assert go("a.rom", "b.rom", "c.json")[0] == 0
        code, text = go("loop.rom", "loop.rom", "c.json")
        assert code == 1 and "判定不能 1" in text
        code, text = go("a.rom", "b.rom", "stop.json")
        assert code == 1 and "判定不能 1" in text and "置けない" in text
        for extra in (["--only", "無い名前"], ["--only", "t,無い名前"], ["--fuzz", 0], ["--fuzz", -1], ["--out", "b.rom"],
                      ["--out", "c.json"], ["--out", "無い/r.json"], ["--strict", "raeds"]):
            assert go("a.rom", "b.rom", "c.json", *extra)[0] == 2, extra
        assert at("b.rom").read_bytes() == rom_of([0xEA, 0xE6, 0x20, 0x60])
        assert go("a.rom", "big.rom", "c.json")[0] == 2                      # 末尾の 8KB だけが合うファイル
        assert go("a.rom", "b.rom", "c.json", "--cycle-tol", 0, "--out", "r.json")[0] == 1
        assert go("a.rom", "b.rom", "r.json", "--replay")[0] == 1           # やり直しでも、サイクルを数える
        assert go("a.rom", "b.rom", "r.json", "--replay", "--cycle-tol", 2)[0] == 0
        assert go("a.rom", "a.rom", "c.json", "--out", "r.json")[0] == 0
        code, text = go("a.rom", "a.rom", "r.json", "--replay")
        assert code == 0 and "やり直す物が無い" in text
    return "16 通り"


# ---------------------------------------------------------------- 本物の BIOS での確認

def broken_roms(path):
    """本物の ROM を 1 バイトずつ壊し、cases_basic.json の試験で気付く数を数える。

    壊す所は、試験が実際に動かした命令のバイトだけから選ぶ（動かない所や絵を壊しても、結果は変わらないため）。
    """
    rom = difftest.read_rom(path)
    cases = [difftest.resolve(c, 1) for c in difftest.load_cases(HERE / "cases_basic.json")
             if "disk" not in c]                      # 1 命令ずつ動かすので、短く終わる試験だけにする
    ran = {}
    for c in cases:                                   # どの試験が、どの番地の命令を動かすか
        m, _ = difftest.setup(rom, c, rom)
        seen = set()
        m.run(m.cyc + 3_000_000, allow=difftest.allowed(c), trace=lambda q, seen=seen: seen.add(q.pc))
        for pc in seen:
            if pc >= 0xE000:
                ran.setdefault(pc, []).append(c)
    rnd, found, missed = random.Random(1), 0, []
    spots = rnd.sample(sorted(ran), 150)
    for pc in spots:
        bad = bytearray(rom)
        bad[pc - 0xE000] ^= 1 << rnd.randrange(8)
        hit = False
        for c in ran[pc][:3]:                         # その命令を通る試験を 3 つまで
            c = {**c, "max_cycles": 200_000}
            a, b = difftest.run_one(rom, c, rom), difftest.run_one(bytes(bad), c, rom)
            diff, note = difftest.compare(a, b, c, 0, 0)
            hit = hit or bool(diff) or bool(difftest.undecided(a, b, c, diff))
        found += hit
        missed += [] if hit else [f"${pc:04X}"]
    print(f"命令のバイトを 1 ビット壊した ROM {len(spots)} 通り：気付いた {found}、気付かない {len(missed)}（{'、'.join(missed)}）")
    assert found >= len(spots) * 0.9


def main():
    """引数に合う試験を流す。失敗したら例外で止まり、終わりの番号が 0 以外になる。"""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    for name, func in [(k, f) for k, f in globals().items() if k.startswith("test_")]:
        t = time.time()
        text = func()
        print(f"合格 {name[5:]:15} {text}（{time.time() - t:.1f} 秒）：{func.__doc__.splitlines()[0]}")
    if sys.argv[1:2] == ["bios"]:
        broken_roms(sys.argv[2])
    return 0


if __name__ == "__main__":
    sys.exit(main())
