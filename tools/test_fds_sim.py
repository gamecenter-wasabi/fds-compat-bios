"""fds_sim.py と difftest.py が正しいかを確かめる試験。

使い方
    python test_fds_sim.py                         公開の仕様だけで出来る試験（BIOS もゲームも要らない。1 分以内）
    python test_fds_sim.py fuzz 始めの種 本数          2 つの動かし方を比べるでたらめ試験を、たくさん流す（5000 本で 35 秒ほど）
    python test_fds_sim.py bios 本物.rom 版59.rom    本物の BIOS での確認と、分かっている違いが見つかる事の確認
    python test_fds_sim.py load 本物.rom ディスク…    LoadFiles で読んだ中身が、画像の中身と 1 バイトずつ合うか
    python test_fds_sim.py boot 本物.rom run_fds.py 一時フォルダ ディスク…
                                                   電源を入れてゲームへ渡るまで。FCEUmm（run_fds.py）と比べる
fuzz・load・boot は、--jobs 数 で同時に動かす数（10 まで）を決められる。結果は 1 本 1 行。最後に合格の数。
ROM・ディスクの中身は画面に出さない。
"""
import json
import random
import subprocess
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import difftest  # noqa: E402
from fds_sim import (BLOCK_GAP, DOTS, FCEUMM, LEAD_GAP, LENGTH, MARK, OPS, SIDE, BadOpcode, Disk, Machine, crc16,  # noqa: E402
                     decode_side, encode_side, load_fds, make_side, split_blocks)

# 6502 の全 256 通りのサイクル数（公開の表。0＝正式でない命令）。命令の表とは別に、上の桁を行・下の桁を列にして書いた
CYCLES = """
7600035032200460 2500046024000470 6600335042204460 2500046024000470
6600035032203460 2500046024000470 6600035042205460 2500046024000470
0600333020204440 2600444025200500 2620333022204440 2500444024204440
2600335022204460 2500046024000470 2600335022204460 2500046024000470"""


def rom_of(code, at=0xE000, nmi=0xE000, irq=0xE000):
    """自分で書いた機械語 code を at に置いた 8KB の試験用 ROM を作る。残りは NOP（$EA）。"""
    r = bytearray(b"\xea" * 0x2000)
    r[at - 0xE000:at - 0xE000 + len(code)] = bytes(code)
    r[0x1FFA:] = bytes((nmi & 255, nmi >> 8, 0, 0xE0, irq & 255, irq >> 8))
    return bytes(r)


def machine(code, steps=0, **kw):
    """code を $E000 に置いた機械を用意し、$E000 から動かせる形にする。割り込みは禁じてある。"""
    m = Machine(rom_of(code, **{k: kw.pop(k) for k in ("nmi", "irq") if k in kw}), **kw)
    m.wr(0x4017, 0xC0, 0)                             # 音の部品の割り込みを止める
    m.log.clear()
    m.pc = 0xE000
    for _ in range(steps):
        step(m)
    return m


def step(m):
    """1 命令だけ動かして、かかったサイクルを返す（trace から例外で抜ける事で 1 命令で止める）。"""
    class Stop(Exception):
        pass
    before, seen = m.cyc, []

    def hook(_):
        if seen:
            raise Stop
        seen.append(1)
    try:
        m.run(before + 100_000, trace=hook)
    except Stop:
        pass
    return m.cyc - before


# ---------------------------------------------------------------- 公開の仕様だけの試験

def test_cycle_table():
    """正式な 151 命令が全部あり、基本のサイクル数が別に書いた表と合う。"""
    flat = [int(ch) for ch in "".join(CYCLES.split())]
    assert len(OPS) == 151 and len(flat) == 256
    bad = [(hex(op), OPS.get(op, ("無し", "", 0))[2], flat[op]) for op in range(256) if OPS.get(op, ("", "", 0))[2] != flat[op]]
    assert not bad, bad
    return "151 命令"


def test_run_cycles():
    """151 命令を実際に 1 つずつ動かし、かかったサイクルが、ページまたぎの有無・分岐の有無まで合う。"""
    n = 0
    for op, (name, mode, base) in OPS.items():
        for cross in (0, 1):
            m = machine([op, 0x10, 0x03])             # abs なら $0310、ゼロページなら $10
            m.S, m.X, m.Y = 0xF0, 0, 0
            m.m[0x10:0x12] = bytes((0x10, 0x03))      # (番地),Y の元
            if cross:
                m.X = m.Y = 0xF8                      # $0310+$F8 はページをまたぐ
            want = base
            reads = name not in ("STA", "INC", "DEC", "ASL", "LSR", "ROL", "ROR")
            if cross and mode in ("absx", "absy", "indy") and reads:
                want += 1
            if mode == "rel":                         # フラグを、cross=1 の時に飛ぶ形にする
                take = cross
                kind, on = {"BPL": ("n", 0), "BMI": ("n", 1), "BVC": ("v", 0), "BVS": ("v", 1), "BCC": ("c", 0),
                            "BCS": ("c", 1), "BNE": ("z", 0), "BEQ": ("z", 1)}[name]
                m.set_p({"n": 128, "v": 64, "c": 1, "z": 2}[kind] * (on if take else 1 - on) | 4)
                want += take
            got = step(m)
            assert got == want, (name, mode, cross, got, want)
            n += 1
    # 分岐の飛び先が別のページなら、更に +1（$E0FE の次は $E100、飛び先は $E090）
    m = Machine(rom_of([0xD0, 0x8E], at=0xE100))
    m.pc, m.Z = 0xE100, 1
    assert step(m) == 4 and m.pc == 0xE090
    return f"{n + 1} 通り"


def test_arithmetic():
    """足し算・引き算・比べる・回す命令の答えとフラグを、整数の計算（別の書き方）と比べる。"""
    rnd, n = random.Random(1), 0
    for _ in range(4000):
        a, v, c = rnd.randrange(256), rnd.randrange(256), rnd.randrange(2)
        for op in (0x69, 0xE9, 0xC9, 0x29, 0x09, 0x49):
            m = machine([op, v])
            m.A, m.C, m.V, m.D = a, c, 0, rnd.randrange(2)    # D を立てても 10 進にはならない（2A03）
            step(m)
            s = lambda x: x - 256 if x > 127 else x           # 符号つきに直す
            if op == 0x69:
                r, cc, vv = a + v + c & 255, a + v + c > 255, not -128 <= s(a) + s(v) + c <= 127
            elif op == 0xE9:
                r, cc, vv = a - v - 1 + c & 255, a - v - 1 + c >= 0, not -128 <= s(a) - s(v) - 1 + c <= 127
            elif op == 0xC9:
                r, cc, vv = a - v & 255, a >= v, 0
            else:
                r, cc, vv = {0x29: a & v, 0x09: a | v, 0x49: a ^ v}[op], c, 0
            p = m.p()
            assert m.A == (a if op == 0xC9 else r), (hex(op), a, v, c)
            assert (p >> 7, p >> 6 & 1, p >> 1 & 1, p & 1) == (r >> 7, int(vv), int(r == 0), int(cc)), (hex(op), a, v, c)
            n += 1
        for op, r, cc in ((0x0A, a << 1 & 255, a >> 7), (0x4A, a >> 1, a & 1), (0x2A, (a << 1 | c) & 255, a >> 7),
                          (0x6A, a >> 1 | c << 7, a & 1)):
            m = machine([op])
            m.A, m.C = a, c
            step(m)
            assert (m.A, m.C, m.p() >> 7, m.p() >> 1 & 1) == (r, cc, r >> 7, int(r == 0)), (hex(op), a, c)
            n += 1
    return f"{n} 回"


def test_control():
    """サブルーチン・スタック・間接の飛び（番地の下が $FF の時の癖）・BRK／RTI・BIT。"""
    m = machine([0x20, 0x10, 0xE0, 0x6C, 0xFF, 0x03] + [0xEA] * 10 + [0x08, 0x28, 0x48, 0x68, 0x60])
    m.S = 0xFF
    m.m[0x3FF], m.m[0x300], m.m[0x400] = 0x34, 0x12, 0x99   # 上のバイトは $0400 ではなく $0300 から読む
    for _ in range(7):
        step(m)
    assert m.pc == 0x1234 and m.S == 0xFF and m.m[0x1FF] == 0xE0 and m.m[0x1FE] == 0x02
    m = machine([0x00, 0xEA, 0xEA] + [0xEA] * 13 + [0x40], irq=0xE010)
    m.S, m.C, m.I = 0xFF, 1, 0
    step(m)
    assert m.pc == 0xE010 and m.I == 1 and m.m[0x1FD] == 0x31 and m.m[0x1FE] == 0x02   # B と使わないビットが立つ
    step(m)
    assert m.pc == 0xE002 and m.I == 0 and m.C == 1
    m = machine([0x24, 0x10])
    m.m[0x10], m.A = 0xC0, 0x3F
    step(m)
    assert m.p() & 0xC2 == 0xC2
    return "4 種"


def test_blocks():
    """速くした動かし方（まとまりごと）と、1 命令ずつの動かし方が、同じ結果・同じサイクルになる。"""
    rnd, n = random.Random(7), 0
    ops = [o for o, (name, mode, _) in OPS.items() if mode not in ("rel", "ind") and name not in
           ("JMP", "JSR", "RTS", "RTI", "BRK", "TXS", "CLI", "PLP")]
    for case in range(300):
        code = []
        while len(code) < 120:                        # でたらめな命令の列に、短い前後の分岐を混ぜる
            if rnd.random() < 0.12:
                code += [rnd.choice([0x10, 0x30, 0x50, 0x70, 0x90, 0xB0, 0xD0, 0xF0]), rnd.choice([0, 1, 2, 0xF8, 0xF5])]
                continue
            op = rnd.choice(ops)
            size = {"imp": 0, "acc": 0, "abs": 2, "absx": 2, "absy": 2}.get(OPS[op][1], 1)
            hi = rnd.choice([0, 2, 3, 7, 0x60, 0x61, 0x20, 0xE0])
            code += [op] + ([rnd.randrange(256)] if size else []) + ([hi] if size == 2 else [])
        res = []
        for trace in (None, lambda _: None):
            m = machine(code, ram_fill=random.Random(case).randbytes(0x800))
            m.X, m.Y = case & 255, case * 7 & 255
            try:
                m.run(6000, trace=trace)
                end = "limit"
            except Exception as e:                    # 分岐で命令の途中に入り、正式でない命令に当たる事がある
                end = type(e).__name__
            res.append((end, m.cyc, m.pc, m.A, m.X, m.Y, m.S, m.p(), bytes(m.m), bytes(m.chr), bytes(m.ciram), m.log))
        assert res[0] == res[1], (case, res[0][:8], res[1][:8])
        n += 1
    return f"{n} 本"


class Recorder(Machine):
    """割り込みに入った時刻・ディスクの 1 バイトが流れた時刻も書き残す Machine（2 つの動かし方を比べるため）。"""

    def __init__(self, *a, **kw):
        self.seen = []
        super().__init__(*a, **kw)

    def interrupt(self, vector):
        """割り込みに入った時刻と、どの割り込みか・戻り番地を書き残す。"""
        self.seen.append(("割り込み", self.cyc, vector, self.pc))
        super().interrupt(vector)

    def tick(self, t):
        """ディスクの 1 バイトが流れた時刻と、頭の位置を書き残す。"""
        self.seen.append(("バイト", t, self.pos))
        super().tick(t)


def whole_state(m):
    """機械の中の、試験で比べる物を全部集める。ディスクの中身・予定の時刻・書き込みの記録も入る。"""
    skip = {"m", "chr", "ciram", "pal", "oam", "disk", "blocks", "singles", "user", "rom_stops", "_passed", "ne", "pads",
            "kbd", "attn", "late", "early"}               # 動かし方だけの控え（結果に出ない物）と、下で別に足す物
    out = {k: v for k, v in vars(m).items() if k not in skip}
    out["Z"] = m.Z != 0                               # 中の持ち方ではなく、フラグとして同じならよい
    out["N"] = m.N & 128
    for k in ("m", "chr", "ciram", "pal", "oam"):
        out[k] = bytes(getattr(m, k))
    if m.disk:
        out["tracks"], out["dirty"] = [bytes(t) for t in m.disk.tracks], list(m.disk.dirty)
    return out


# でたらめ試験で触るレジスター。番地と、書く時の値の候補（空なら何でもよい）
FUZZ_REGS = {0x2000: (0x80, 0x00, 0x90), 0x2001: (0, 0x18, 0x1E), 0x2002: (), 0x2005: (), 0x2006: (), 0x2007: (), 0x4014: (2, 3, 0x60),
             0x4015: (), 0x4016: (), 0x4017: (0, 0x40, 0xC0), 0x4020: (), 0x4021: (0, 0, 1), 0x4022: (0, 1, 2, 3),
             0x4023: (0x83, 0x83, 0x83, 0), 0x4024: (), 0x4025: (0xE5, 0xE1, 0x65, 0x25, 0xF5, 0xF1, 0xE2, 0x2E, 0x26),
             0x4026: (), 0x4030: (), 0x4031: (), 0x4032: (), 0x4033: ()}


def fuzz_program(rnd):
    """でたらめなプログラムの ROM と RAM を作る。レジスター・RAM・ROM への書き込み・短い繰り返し・呼び出しを混ぜる。

    返す物は（8KB の ROM、$0000〜$DFFF の中身）。NMI と IRQ の行き先（$E800・$E900）には、レジスターを触って RTI で
    戻る短い処理を置く。ROM の終わり（$FFF0〜）と RAM の中（鏡の番地も）にも命令を置き、時々そこへ飛ぶ。
    """
    plain = [o for o, (name, mode, _) in OPS.items() if mode not in ("rel", "ind") and name not in (
        "JMP", "JSR", "RTS", "RTI", "BRK", "TXS", "PLP", "CLI", "SEI", "PLA", "PHA", "PHP")]
    regs = list(FUZZ_REGS)

    def code(size, at, ram=False):
        out = []
        while len(out) < size:
            r = rnd.random()
            if r < 0.22:                              # 決まった番地のレジスターを読み書きする
                reg = rnd.choice(regs)
                out += [0xA9, rnd.choice(FUZZ_REGS[reg] or (rnd.randrange(256),)), rnd.choice([0x8D, 0x8D, 0xAD, 0xAD, 0x2C]),
                        reg & 255, reg >> 8]
            elif r < 0.32:                            # X・Y を足した番地や、ゼロページの番地の先でレジスターに当たる
                base = rnd.choice([0x4030, 0x4031, 0x4028, 0x3FF8, 0x2000, 0x4014, 0x40FF])
                x = rnd.choice([0, 1, 7, 9, 0x31, rnd.randrange(256)])
                op = rnd.choice([0xBD, 0x7D, 0xDD, 0xFE, 0x1E, 0x9D])
                out += rnd.choice([[0xA2, x, op, base & 255, base >> 8],
                                   [0xA9, base & 255, 0x85, 0x40, 0xA9, base >> 8, 0x85, 0x41, 0xA0, x,
                                    rnd.choice([0xB1, 0x71, 0x91]), 0x40]])
            elif r < 0.37:                            # 短い繰り返し。中身は読むだけか、RAM の足し算か、$4031 から先
                body = rnd.choice([[0xBD, 0x31, 0x40], [0xAD, 0x30, 0x40], [0xE6, 0x50], [0xAD, 0x31, 0x40, 0x85, 0x51],
                                   [0x7D, 0x00, 0x03], [0x8D, 0x00, 0xE0], [0xAD, 0x02, 0x20]])
                out += [0xA2, rnd.randrange(1, 60)] + body + [0xCA, 0xD0, 256 - len(body) - 3 & 255]
            elif r < 0.43:                            # 割り込みの許可・禁止、スタック
                out += rnd.choice([[0x58], [0x58], [0x78], [0x08, 0x28], [0x48, 0x68], [0xA9, 0, 0x48, 0x28], [0x00, 0xEA]])
            elif r < 0.50:                            # 前へ飛ぶ分岐。飛び越すのは 1 バイトの命令（INX・DEY・CLC・ROL A）
                n = rnd.choice([0, 0, 1, 2])
                out += [rnd.choice([0x10, 0x30, 0x50, 0x70, 0x90, 0xB0, 0xD0, 0xF0]), n] + rnd.choices([0xE8, 0x88, 0x18, 0x2A], k=n)
            elif r < 0.53 and not ram:                # RAM の中（鏡の番地も）の小さな処理を呼ぶ
                out += [0x20, 0x00, rnd.choice([0x04, 0x0C, 0x1C, 0x60])]
            elif r < 0.54 and not ram:                # 間接の飛び。すぐ次の番地へ
                t = at + len(out) + 13
                out += [0xA9, t & 255, 0x85, 0x60, 0xA9, t >> 8, 0x85, 0x61, 0x6C, 0x60, 0x00, 0xEA, 0xEA]
            else:
                op = rnd.choice(plain)
                size_ = LENGTH[OPS[op][1]] - 1
                hi = rnd.choice([0, 2, 3, 7, 0x0A, 0x61, 0x62, 0x20, 0xE0, 0xFF])
                out += [op] + ([rnd.randrange(256)] if size_ else []) + ([hi] if size_ == 2 else [])
        return out

    rom = bytearray(b"\xea" * 0x2000)
    main = code(700, 0xE000)
    end = rnd.choice([[0x4C, 0x00, 0xE0]] * 4 + [[0x4C, 0xF0, 0xFF]] * 2 + [[0x8D, 0x00, 0xE0]])   # 頭へ戻る／ROM の終わりへ／待つ
    main += end + ([0x4C, (len(main) + 3) & 255, 0xE0 + (len(main) + 3 >> 8)] if end[0] == 0x8D else [])
    rom[:len(main)] = bytes(main)
    for at in (0x800, 0x900):                         # 割り込みの処理。$4030・$4031 を読むので、線はたいてい下りる
        h = [0x48] + rnd.choice([[], [0xE6, 0x52], [0xAD, 0x02, 0x20]]) + [0xAD, 0x30, 0x40, 0xAD, rnd.choice([0x31, 0x15]), 0x40]
        h += rnd.choice([[], [0x8D, 0x24, 0x40], [0xA9, 2, 0x8D, 0x14, 0x40], [0x2C, 0x15, 0x40]]) + [0x68, 0x40]
        rom[at:at + len(h)] = bytes(h)
    rom[0x1FFA:] = bytes((0x00, 0xE8, 0x00, 0xE0, 0x00, 0xE9))
    ram = bytearray(rnd.randbytes(0xE000))
    ram[0x100:0x200] = bytes(256)
    for at in (0x400, 0x6000):
        sub = code(40, at, True) + [0x60]
        ram[at:at + len(sub)] = bytes(sub)
    ram[0:3] = bytes((0x4C, 0x00, 0xE0))              # ROM の終わりから落ちて来た時に戻る所
    return bytes(rom), bytes(ram)


def fuzz_pair(seed, cycles=60_000):
    """でたらめなプログラム 1 本を、まとまりごとと 1 命令ずつで動かし、違う所の名前の一覧を返す（同じなら空）。

    ドライブの 2 つの形・画面の始まる点・レジスターの初めの値・使う人の予定（抜き差しとボタン）も、でたらめに決める。
    途中で 3 回止めて比べるので、どの頃に食い違ったかも分かる。
    """
    rnd = random.Random(seed)
    rom, ram = fuzz_program(rnd)
    drive = rnd.choice(["real", "block"])
    kw = dict(drive=drive, ram_fill=ram, frame_dot=rnd.randrange(DOTS), ready_delay=rnd.choice([500, 3000]))
    if rnd.random() < 0.2:
        kw.update(vbl_race=False, odd_skip=False)
    side = make_side([dict(id=0, name="A", addr=0x6000, type=0, data=random.Random(seed).randbytes(40))])
    regs = [(0x4017, rnd.choice([0, 0x40, 0xC0])), (0x4023, 0x83), (0x4020, rnd.randrange(256)), (0x4021, rnd.choice([0, 1, 4])),
            (0x4022, rnd.choice([0, 2, 3])), (0x4025, rnd.choice([0x65, 0xE5, 0xE1])), (0x2000, rnd.choice([0, 0x80]))]
    I, marks = rnd.randrange(2), sorted(rnd.randrange(100, cycles) for _ in range(2)) + [cycles]
    swap = rnd.randrange(cycles) if rnd.random() < 0.4 else None
    ends = []
    for trace in (None, lambda _: None):
        m = Recorder(rom, Disk(sides=[side, side], lead=20, gap=10), **kw)   # 空白を短くして、早くデータが来るようにする
        for a, v in regs:
            m.wr(a, v, 0)
        m.pc, m.I, m.S, m.attn = 0xE000, I, 0xF0, 1
        if swap is not None:
            m.at(swap, lambda q: q.eject())
            m.at(swap + 700, lambda q: q.insert(1))
            m.at(swap + 900, lambda q: q.pads.update(p1=0x55))
        got = []
        for mark in marks:
            try:
                why = m.run(mark, trace=trace)
            except (BadOpcode, IndexError) as e:      # 分岐で命令の途中に入ると、正式でない命令に当たる事がある
                why = type(e).__name__
            got.append((why, whole_state(m)))
            if why != "limit":
                break
        ends.append(got)
    for i, ((wa, a), (wb, b)) in enumerate(zip(*ends)):
        bad = [k for k in a if a[k] != b.get(k)]
        if wa != wb or bad:
            return [f"{i + 1} 回目", f"{wa}/{wb}", f"cyc {a['cyc']}/{b['cyc']} pc {a['pc']:04X}/{b['pc']:04X}"] + bad
    return [] if len(ends[0]) == len(ends[1]) else ["止まった回数"]


def test_fast_slow():
    """割り込み・タイマー・ディスク・抜き差しを混ぜたでたらめなプログラムと、違いが出やすい短い例で、2 つの動かし方を比べる。"""
    for seed in range(120):
        bad = fuzz_pair(seed)
        assert not bad, (seed, bad)

    def both(setup, limit, **run):
        """同じ用意の機械を 2 つの動かし方で動かし、（結果、時刻、PC、A、X）が同じ事を見て、返す。"""
        out = []
        for trace in (None, lambda _: None):
            m = setup()
            out.append((m.run(limit, trace=trace, **run), m.cyc, m.pc, m.A, m.X))
        assert out[0] == out[1], out
        return out[0]

    def edge(start, ram):
        """ROM の終わりの start（$FFFF か $FFFE）から始める機械。続きの命令は RAM の頭の ram に置く。"""
        rom = bytearray(rom_of([]))
        rom[start - 0xE000] = 0xEA if start == 0xFFFF else 0xAD    # NOP、または LDA $xx12（引数の上が $0000 にはみ出す）
        rom[0x1FFF] = 0xEA if start == 0xFFFF else 0x12
        m = Machine(bytes(rom))
        m.wr(0x4017, 0xC0, 0)
        m.m[0:len(ram)], m.m[0x312], m.m[0x412] = bytes(ram), 0x33, 0x44
        m.pc = start
        return m
    assert both(lambda: edge(0xFFFF, [0xE8, 0x4C, 0, 0x60]), 900, allow=())[2::2] == (0, 0)    # RAM に出た所で止まる
    for hi, want in ((3, 0x33), (4, 0x44)):           # 同じ ROM で RAM だけを替えても、古い関数を使わない
        assert both(lambda: edge(0xFFFE, [hi, 0x4C, 1, 0]), 50)[3] == want
    assert both(lambda: machine([0x8D, 0, 0xE0, 0x4C, 3, 0xE0]), 30)[1] == 31      # ROM へ書いた後の、自分への飛び

    def disk_loop():
        """drive="block" で $4031,X を読む繰り返し。読むたびに次の 1 バイトの予定が変わる。"""
        m = machine([0xBD, 0x31, 0x40, 0xE8, 0xD0, 0xFA], irq=0xE040, drive="block",
                    disk=Disk(sides=[make_side([])]))
        m.wr(0x4023, 0x83, 0), m.wr(0x4025, 0x25, 0), m.events(0), m.wr(0x4025, 0xE5, 0)
        m.I = 0
        return m
    seen = both(disk_loop, 170)
    assert seen[2] >= 0xE040 and seen[4] == 17, seen  # 1 回目の読み（3）の 150 サイクル後の IRQ で、17 回目に抜ける

    m = machine([0x20, 0x00, 0x08])                   # RAM の鏡：$0800 から動かしても、PC は $0801 と進む
    m.m[0:2], m.m[0x7FF] = bytes((0x55, 0x60)), 0xA9
    step(m)
    m.pc = 0x07FF                                     # LDA #$55 の引数は、$0800 に見えている $0000 の値
    step(m)
    assert (m.A, m.pc) == (0x55, 0x0801), (m.A, hex(m.pc))
    return "120 本と 5 例"


def test_frame():
    """VBlank の間隔が 29780.67（絵を消した時）と 29780.5（出した時）サイクルで、NMI が 1 画面に 1 回来る。"""
    out = []
    for mask, want in ((0, 89342 / 3), (0x18, 89341.5 / 3)):
        m = machine([0x4C, 0x00, 0xE0], nmi=0xE010)   # 自分へ飛び続ける
        m.m[0xE010] = 0x40
        m = Machine(bytes(m.m[0xE000:]))
        m.wr(0x4017, 0xC0, 0)
        m.wr(0x2000, 0x80, 0)
        m.wr(0x2001, mask, 0)
        m.pc, times = 0xE000, []
        m.run(29781 * 101, trace=lambda q: times.append(q.cyc) if q.pc == 0xE010 else None)
        gap = (times[-1] - times[0]) / (len(times) - 1)
        assert len(times) == 101 and abs(gap - want) < 0.05, (len(times), gap)
        out.append(f"{gap:.2f}")
    return "・".join(out) + " サイクル"


def test_ppu():
    """$2002 で順番が戻る・$2007 の遅れ・番地の加算 1 と 32・パレットの鏡・画面の表の並べ方。"""
    m = machine([])
    w, r = (lambda a, v: m.wr(a, v, 10)), (lambda a: m.rd(a, 10))
    w(0x2006, 0x3F), r(0x2002), w(0x2006, 0x21), w(0x2006, 0x08)     # 1 回目を書いた後に読むと、初めから
    assert m.vaddr == 0x2108
    for v in (1, 2, 3):
        w(0x2007, v)
    w(0x2006, 0x21), w(0x2006, 0x08)
    assert [r(0x2007) for _ in range(4)][1:] == [1, 2, 3]            # 1 個目は前の値
    w(0x2000, 4), w(0x2006, 0x20), w(0x2006, 0x00), w(0x2007, 9), w(0x2007, 8)
    assert m.ciram[0] == 9 and m.ciram[32] == 8
    w(0x2000, 0), w(0x2006, 0x3F), w(0x2006, 0x10), w(0x2007, 0x2A)
    assert m.pal[0] == 0x2A
    w(0x2006, 0x3F), w(0x2006, 0x00)
    assert r(0x2007) & 0x3F == 0x2A                                  # パレットは遅れない
    w(0x4023, 1), w(0x4025, 0x26)                                    # 左右 2 枚：$2000 と $2800 が同じ
    assert m.nt(0x2005) == m.nt(0x2805) != m.nt(0x2405)
    w(0x4025, 0x2E)                                                  # 上下 2 枚：$2000 と $2400 が同じ
    assert m.nt(0x2005) == m.nt(0x2405) != m.nt(0x2805)
    return "6 種"


def test_dma():
    """OAM の転送が 256 バイト写り、偶数・奇数のサイクルで 513／514 かかる。"""
    got = set()
    for pre in (0, 1):
        m = machine([0xA9, 0x02, 0x8D, 0x14, 0x40])
        m.cyc += pre
        m.m[0x200:0x300] = bytes(range(256))
        step(m)
        got.add(step(m) - 4)
        assert bytes(m.oam) == bytes(range(256))
    assert got == {513, 514}, got
    return "513・514"


def test_pads():
    """ボタンが A から順に 1 つずつ出る。2P・拡張ポート・8 個の後の 1。キーボードの段と列。"""
    m = machine([], pads=dict(p1=0b10010001, p2=0b01000000, e1=0b11110000, e2=0b00001111))
    m.wr(0x4016, 1, 5), m.wr(0x4016, 0, 5)
    one = [m.rd(0x4016, 5) for _ in range(9)]
    two = [m.rd(0x4017, 5) for _ in range(9)]
    bits = lambda xs, b: int("".join(str(x >> b & 1) for x in xs), 2)
    assert (bits(one, 0), bits(one, 1), bits(two, 0), bits(two, 1)) == (0x123, 0x1E1, 0x81, 0x1F), (one, two)
    m = machine([], keyboard={(2, 1, 3)})
    m.wr(0x4016, 5, 5)
    got = []
    for row in range(3):
        for v in (4, 6):                              # 列 0、列 1。次の段の 4 で 1 段進む
            m.wr(0x4016, v, 5)
            got.append(m.rd(0x4017, 5) & 0x1E)
    assert got == [0x1E] * 5 + [0x16], got
    m.wr(0x4016, 0, 5)
    assert m.rd(0x4017, 5) & 0x1E == 0
    return "3 種"


def test_irq():
    """$4020 のタイマーが決めた時刻に来る事と、CLI の直後の 1 命令は割り込みより先に動く事。"""
    # LDA #1／STA $4023／LDA #100／STA $4020／LDA #0／STA $4021／LDA #2／STA $4022／CLI／待ち。割り込み先は $E040
    code = [0xA9, 1, 0x8D, 0x23, 0x40, 0xA9, 100, 0x8D, 0x20, 0x40, 0xA9, 0, 0x8D, 0x21, 0x40, 0xA9, 2, 0x8D, 0x22, 0x40,
            0x58, 0x4C, 0x15, 0xE0]
    m = machine(code, irq=0xE040)
    times = []
    m.run(2000, trace=lambda q: times.append(q.cyc) if q.pc == 0xE040 else None)
    wrote = m.log[-1][0]                              # $4022 に書いた時刻
    assert 101 <= times[0] - wrote - 7 <= 101 + 4, times[0] - wrote
    m = machine([0x58, 0xE8, 0xE8], irq=0xE040)       # 割り込みがもう来ている時に CLI／INX／INX
    m.tflag = 1
    m.update_irq(0)
    m.cyc = 50
    m.run(100, trace=lambda q: times.append((q.pc, q.X)))
    assert (0xE040, 1) in times and (0xE040, 0) not in times
    return f"{times[0] - wrote - 7} サイクル後"


def test_disk_format():
    """CRC の公開の検査値、並びへの変換と読み直しの往復、空白の長さ、見出しの有り無し。"""
    assert crc16(b"123456789") == 0x2189              # CRC-16/KERMIT の検査値
    files = [dict(id=i, name=f"F{i}", addr=0x6000, type=i % 3, data=random.Random(i).randbytes(100 * i)) for i in range(6)]
    side = make_side(files)
    track = encode_side(side)
    blocks = decode_side(track)
    assert len(blocks) == 14 and all(b["crc_ok"] for b in blocks)
    assert b"".join(b["data"] for b in blocks).ljust(SIDE, b"\0") == side
    assert track[:LEAD_GAP] == bytes(LEAD_GAP) and track[LEAD_GAP] == MARK
    end = blocks[0]["pos"] + 56 + 2
    assert blocks[1]["pos"] - 1 - end == BLOCK_GAP
    track[blocks[3]["pos"] + 5 if len(blocks[3]["data"]) > 5 else blocks[2]["pos"] + 5] ^= 1   # 1 ビット壊すと分かる
    assert sum(not b["crc_ok"] for b in decode_side(track)) == 1
    d = Disk(sides=[side])
    assert [f["size"] for f in d.files(0)["files"]] == [0, 100, 200, 300, 400, 500] and d.side_image(0) == side
    return "14 ブロック"


def test_drive():
    """BIOS を使わずにレジスターだけでドライブを動かす。届く間隔・中身・CRC・書き込み・抜き差し・終わりの印。"""
    side = make_side([dict(id=0, name="A", addr=0x6000, type=0, data=bytes(range(256)))])
    m = machine([0x4C, 0, 0xE0], disk=Disk(sides=[side]))
    w, go = (lambda a, v: m.wr(a, v, m.cyc)), (lambda n: m.run(m.cyc + n))
    w(0x4023, 0x83)
    assert m.rd(0x4032, m.cyc) & 7 == 2               # 入っているが、まだ準備できていない
    w(0x4025, 0x27), w(0x4025, 0x25)                  # 止めたまま走査を選び、モーターを回す
    go(50100)
    assert m.rd(0x4032, m.cyc) & 7 == 0
    w(0x4025, 0x65)                                   # CRC を使う＝印を探す
    got, times = [], []

    def take(n):
        for _ in range(n):
            while not m.rd(0x4030, m.cyc) & 0x80:
                go(3)
            times.append(m.cyc)
            got.append(m.rd(0x4031, m.cyc))
    take(56)
    assert bytes(got) == side[:56]
    gap = (times[-1] - times[0]) / 55
    assert 149 <= gap <= 150, gap
    take(2)
    assert not m.rd(0x4030, m.cyc) & 0x10             # CRC の 2 バイトまで読むと、合っている印になる
    w(0x4025, 0x25), go(3000), w(0x4025, 0x65)
    got.clear(), take(2)
    assert got == [2, 1]
    # 次のブロックの場所へ、自分で 1 ブロック書く（種類 3 の見出し 16 バイト）
    take(2), w(0x4025, 0x25), w(0x4025, 0x21), go(17900), w(0x4024, 0), w(0x4025, 0x61)
    block = bytes((3, 0, 7)) + b"NEWFILE " + bytes((0, 0x60, 0, 1, 0))
    for b in bytes((MARK,)) + block:
        while not m.rd(0x4030, m.cyc) & 0x80:
            go(3)
        w(0x4024, b)
    while not m.rd(0x4030, m.cyc) & 0x80:             # 最後の 1 バイトが流れ始めるのを待つ
        go(3)
    w(0x4025, 0x71), go(900), w(0x4025, 0x25)
    back = decode_side(m.disk.tracks[0])
    assert back[2]["data"] == block and back[2]["crc_ok"], len(back)
    m.eject()
    assert m.rd(0x4032, m.cyc) & 7 == 7
    m.insert(0)
    m.disk.protect = True
    go(60000)
    assert m.rd(0x4032, m.cyc) & 7 == 4
    while m.pos < len(m.disk.tracks[0]):
        go(2_000_000)
    go(200)
    assert m.eoh and m.rd(0x4032, m.cyc) & 2          # 端まで行くと、終わりの印が立ち、準備できていない形になる
    assert m.rd(0x4033, m.cyc) & 0x80
    m.battery = False
    assert not m.rd(0x4033, m.cyc) & 0x80
    return f"1 バイト {gap:.2f} サイクル"


def test_irq_edges():
    """割り込みを調べる時刻：分岐・最後のサイクルでの片付け・OAM の転送・BRK の途中の NMI・入った直後の 1 命令。"""
    def when(code, t, kind="irq", at=0xE000, **kw):
        """code を時刻 100 から動かし、時刻 t に割り込みを起こす。割り込みの処理の頭に来た時の（どちら、X）を返す。"""
        m = Machine(rom_of(code, at=at, nmi=0xE840, irq=0xE850), **kw)
        m.wr(0x4017, 0xC0, 0)
        m.pc, m.cyc, m.I, m.X, m.Z = at, 100, 0, 0, 1

        def fire(q):
            if kind == "irq":
                q.tflag = 1
                q.update_irq(t)
            else:
                q.raise_nmi(t)
        m.at(t, fire)
        seen = []
        m.run(900, trace=lambda q: seen.append((q.pc, q.X, q.m[0x100 + q.S + 1 & 0x1FF])) if q.pc in (0xE840, 0xE850) else None)
        return ("nmi" if seen[0][0] == 0xE840 else "irq",) + seen[0][1:] if seen else None
    x = lambda *a, **kw: (when(*a, **kw) or (0, None))[1]
    for kind in ("irq", "nmi"):
        assert [x([0xEA, 0xE8, 0xE8], t, kind) for t in (100, 101)] == [0, 1]             # ふつうの 2 サイクル：終わりの 1 つ前まで
        assert [x([0xF0, 0, 0xE8, 0xE8], t, kind) for t in (100, 101)] == [0, 1]          # 飛ばない分岐も同じ
        assert [x([0xD0, 0, 0xE8, 0xE8], t, kind) for t in (100, 101, 102)] == [0, 1, 1]  # 同じページへ飛ぶ 3 サイクル：初めの 1 つだけ
        assert [x([0xD0, 1, 0xEA, 0xE8, 0xE8], t, kind, at=0xE0FD) for t in (102, 103)] == [0, 1]   # 別のページへ飛ぶ 4 サイクル
        assert [x([0x8D, 0x14, 0x40, 0xE8, 0xE8], t, kind) for t in (102, 103, 300)] == [0, 1, 1]   # 転送の間に来たら、次の命令の後
    assert [x([0xAD, 0x30, 0x40, 0xE8], t) for t in (102, 103)] == [0, None]   # 最後のサイクルに片付けても、その前に来た分は受ける
    # BRK の初めの 4 サイクルに NMI が来ると、飛び先だけが替わる（積んだフラグの B は 1 のまま）
    assert [when([0x00], t, "nmi")[::2] for t in (100, 103)] == [("nmi", 0x34 & 0xFB)] * 2
    m = Machine(rom_of([0xEA] * 9, nmi=0xE840, irq=0xE850))
    m.wr(0x4017, 0xC0, 0)
    m.pc, m.I, m.cyc, m.tflag, seen = 0xE000, 0, 100, 1, []
    m.update_irq(0)
    m.at(105, lambda q: q.raise_nmi(105))             # IRQ に入る 100〜106 の途中（もう飛び先は決まった後）
    m.run(130, trace=lambda q: seen.append(q.pc))
    assert seen[:2] == [0xE850, 0xE840], [hex(p) for p in seen[:4]]    # 飛び先の 1 命令が先に動く
    return "5 種"


def test_bus():
    """余分な読み・レジスターの上の間接の飛び・$4014 を読んで変えて書く命令・リセットのスタック。"""
    m = machine([0xFE, 0x07, 0x20])                   # INC $2007,X：読み 2 回・書き 2 回で、番地が 4 進む
    m.vaddr = 0x2000
    assert step(m) == 7 and m.vaddr == 0x2004, hex(m.vaddr)
    m = machine([0xFE, 0xFF, 0x40])                   # X＝$31 なら、足し切る前の $4030 が読まれ、タイマーの旗が下りる
    m.X, m.tflag = 0x31, 1
    step(m)
    assert m.tflag == 0
    m = machine([0x6C, 0x30, 0x40])                   # JMP ($4030)：$4030 と $4031 をふつうに読む
    m.tflag, m.flag, m.rdata = 1, 1, 0x61
    step(m)
    assert (m.pc, m.tflag, m.flag) == (0x6181, 0, 0), hex(m.pc)
    m = machine([0x0E, 0x14, 0x40])                   # ASL $4014：読める値は $40 なので、転送は $8000 からの 1 回だけ
    m.m[0x8000:0x8100] = bytes(range(256))
    assert step(m) in (6 + 513, 6 + 514) and bytes(m.oam) == bytes(range(256))
    assert [v for a, v in ((a, v) for _, a, v in m.log) if a == 0x4014] == [0x40, 0x80]
    m = Machine(rom_of([]))
    m.reset()
    first, m.S = m.S, 0x80
    m.reset()
    assert (first, m.S) == (0xFD, 0x7D)               # 電源を入れた時は $FD、動いている途中は 3 減る
    return "5 種"


def test_ppu_edges():
    """VBlank の旗が立つ前後に $2002 を読んだ時の旗と NMI・途中から始めた画面・白黒の読み・電源を入れてすぐの書き。"""
    got = []
    for d in (2, 1, 0, -1, -2):                       # 時刻 10 に読む。d は、旗が立つまでの点の数
        m = Machine(rom_of([]), frame_dot=241 * 341 + 1 - 30 - d)
        m.wr(0x2000, 0x80, 0)
        flag = m.rd(0x2002, 10) >> 7
        m.events(12)
        got.append((flag, m.nmi))
    assert got == [(0, 1), (0, 0), (1, 0), (1, 0), (1, 1)], got
    assert [Machine(rom_of([]), frame_dot=d).rd(0x2002, 0) >> 7 for d in (82000, 83000, 261 * 341 + 9)] == [0, 1, 0]
    m = machine([])
    m.pal[1], m.vaddr, m.ppumask = 0x2F, 0x3F01, 1
    assert m.rd(0x2007, 5) & 0x3F == 0x20 and m.pal[1] == 0x2F
    m = Machine(rom_of([]), ppu_warmup=29658)
    for a in (0x2000, 0x2001, 0x2005, 0x2006, 0x2003):
        m.wr(a, 0x15, 100)
    assert (m.ppuctrl, m.ppumask, m.w, m.oamaddr) == (0, 0, 0, 0x15)
    m.wr(0x2000, 0x15, 29700)
    assert m.ppuctrl == 0x15
    return "4 種"


def test_fds_registers():
    """タイマーの割り込みの片付け方・DRAM の見張りの旗・モーターに関係なく進む書く向きの時計・$4025 のビット 5。"""
    m = machine([0x4C, 0, 0xE0])
    w, r = (lambda a, v: m.wr(a, v, m.cyc)), (lambda a: m.rd(a, m.cyc))
    w(0x4023, 0x83), w(0x4020, 5), w(0x4022, 2), m.run(20)
    assert m.tflag and m.irq
    w(0x4022, 2)
    assert m.tflag and m.irq                          # 動かし直しても、待っている割り込みは残る
    w(0x4022, 0)
    assert not m.tflag and not m.irq                  # 止めると片付く
    m.watchdog()
    assert m.irq and r(0x4030) & 3 == 2 and not m.irq and r(0x4030) & 3 == 0
    m.watchdog(), w(0x4023, 0x03)                     # ビット 7 を 0 にすると片付き、次も起きない
    assert not m.irq
    m.watchdog()
    assert not m.irq
    for v, want in ((0xE2, 10), (0xC2, 0), (0xE6, 0)):     # 書く向き・ビット 5 が 0・読む向き。どれもモーターは止まっている
        m = machine([0x4C, 0, 0xE0], irq=0xE040)      # ディスクも入っていない
        m.m[0xE040:0xE044] = bytes((0x8D, 0x24, 0x40, 0x40))
        m = Machine(bytes(m.m[0xE000:]))
        m.wr(0x4017, 0xC0, 0), m.wr(0x4023, 0x83, 0), m.wr(0x4025, v, 0)
        m.pc, m.I = 0xE000, 0
        m.run(1500)
        assert m.irq_count == want, (hex(v), m.irq_count)  # 149.33 サイクルごと
    return "3 種"


def test_swap():
    """面を替えた時に、前の面の続きとして読まない事と、命令の途中に来た予定でも、準備の時刻がずれない事。"""
    sides = [make_side([], ident=bytes([k]) * 10) for k in (1, 2)]
    m = machine([0x4C, 0, 0xE0], disk=Disk(sides=sides), ready_delay=1000)
    m.wr(0x4023, 0x83, 0), m.wr(0x4025, 0x65, 0)
    m.run(1000 + (LEAD_GAP + 5) * 150)
    assert m.synced and m.flag                        # 前の面の 1 番目のブロックを読んでいる途中
    m.insert(1)                                       # 抜かずに、すぐ替える
    m.rd(0x4031, m.cyc)                               # 前の面から届いていた 1 バイト（旗は残る）を片付ける
    start, got = m.cyc, []
    while len(got) < 20:
        m.run(m.cyc + 10)
        if m.rd(0x4030, m.cyc) & 0x80:
            got.append((m.cyc - start, m.rd(0x4031, m.cyc)))
    assert bytes(b for _, b in got) == sides[1][:20] and got[0][0] > 1000 + LEAD_GAP * 149, got[:3]
    m = machine([], disk=Disk(sides=sides), inserted=False, ready_delay=1000)
    m.wr(0x4023, 0x83, 0), m.wr(0x4025, 0x25, 0)
    m.at(2, lambda q: q.insert(0))                    # 時刻 0 から始まる 4 サイクルの命令の途中
    m.rd(0x4032, 3)
    assert m.ev_ready == 1002, m.ev_ready
    return "2 種"


def test_bad_disk():
    """壊れたディスク・形の合わない画像を、正しい物として扱わない事。読めた数・印・保存・並びの端・書いた終わりの 1 バイト。"""
    def refuses(func, *a, **kw):
        try:
            func(*a, **kw)
        except ValueError:
            return True
        return False
    side = make_side([dict(id=i, name=f"F{i}", addr=0x6000, type=0, data=bytes(50)) for i in range(2)])

    def hurt(change):
        """面を壊し、（crc_ok, complete, 画像に戻すのを断るか）を返す。"""
        d = Disk(sides=[side])
        change(d.tracks[0], [b["pos"] for b in decode_side(d.tracks[0])])
        d.dirty[0] = True
        f = d.files(0)
        return f["crc_ok"], f["complete"], refuses(d.side_image, 0)
    assert hurt(lambda t, p: None) == (True, True, False)
    assert hurt(lambda t, p: t.__setitem__(slice(None), bytes(len(t)))) == (False, False, True)              # 全部 0
    assert hurt(lambda t, p: t.__setitem__(slice(p[1], None), bytes(len(t) - p[1]))) == (False, False, True)  # 2 番のブロックが無い
    assert hurt(lambda t, p: t.__setitem__(slice(p[5], None), bytes(len(t) - p[5]))) == (True, False, True)   # 終わりの中身が無い
    assert hurt(lambda t, p: t.__setitem__(p[0] - 1, 1)) == (False, False, True)                             # 印が $80 でない
    # 形の合わない画像と、同じ名前のまま書き換わった画像。一時ファイルはこの試験のフォルダに作り、すぐ消す
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        p, z = Path(tmp) / "a.fds", Path(tmp) / "a.zip"
        head = lambda n: b"FDS\x1a" + bytes([n]) + bytes(11)
        for data, bad in ((side[:1000], True), (head(2) + side, True), (b"", True), (head(1) + side, False), (side * 2, False)):
            p.write_bytes(data)
            assert refuses(load_fds, p) == bad, len(data)
        p.write_bytes(side[:1000])
        assert refuses(Disk, p) and len(load_fds(p, loose=True)[1][0]) == SIDE
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("a.fds", side), f.writestr("b.fds", side)
        assert refuses(load_fds, z)
        p.write_bytes(side)
        one = Disk(p).files(0)["count"]
        p.write_bytes(make_side([]) * 2)
        assert (one, Disk(p).files(0)["count"], len(Disk(p).tracks)) == (2, 0, 2)
    assert refuses(make_side, [], ident=b"123") and refuses(Disk, sides=[side + b"\0"])
    assert refuses(Disk(sides=[side]).harm, 0, 6, "crc") and refuses(Disk(sides=[side]).harm, 0, -1, "crc")   # 無いブロック
    assert refuses(make_side, [dict(id=0, name="A", addr=0, type=0, data=bytes(65500))])

    def ready(drive, track):
        """並び track を入れて、読む準備ができた機械を返す。"""
        m = machine([0x4C, 0, 0xE0], drive=drive, disk=Disk(sides=[side]), ready_delay=10)
        m.disk.tracks[0][:] = track
        m.wr(0x4023, 0x83, 0), m.wr(0x4025, 0x25, 0), m.run(20)
        return m
    # 印の 1 のビットがバイトの途中にある並びでは、その次のビットからの 8 個ずつが届き、CRC も合う
    block = side[:56] + crc16(side[:56], crc16([MARK])).to_bytes(2, "little")
    for k in (0, 3, 7):
        n = (1 | int.from_bytes(block, "little") << 1) << 80 + k
        m, got = ready("real", n.to_bytes(100, "little")), []
        m.wr(0x4025, 0x65, m.cyc)
        while len(got) < 58:
            m.run(m.cyc + 10)
            if m.rd(0x4030, m.cyc) & 0x80:
                got.append(m.rd(0x4031, m.cyc))
        assert bytes(got) == block and not m.rd(0x4030, m.cyc) & 0x10, k
    for tail in (b"", b"\3", b"\3" + bytes(12)):      # 並びの終わりのすぐ前に印がある
        m = ready("block", bytes(30) + bytes([MARK]) + tail)
        m.wr(0x4025, 0x65, m.cyc), m.run(m.cyc + 400)
        assert m.rd(0x4031, m.cyc) == (tail[0] if tail else 0)
    # 終わりの 1 バイトの後に、捨てられる 1 バイトを書いても書かなくても、次を求められてから CRC に替えれば同じ物が書ける
    for drive in ("real", "block"):
        for extra in (b"", b"\x5a"):
            m = ready(drive, encode_side(side))
            m.wr(0x4025, 0x21, m.cyc), m.run(m.cyc + LEAD_GAP * 150), m.wr(0x4024, 0, m.cyc), m.wr(0x4025, 0x61, m.cyc)
            for b in bytes([MARK]) + side[:15] + bytes([7]) * 10 + side[25:56] + extra:
                while not m.rd(0x4030, m.cyc) & 0x80:
                    m.run(m.cyc + 3)
                m.wr(0x4024, b, m.cyc)
            while not extra and not m.rd(0x4030, m.cyc) & 0x80:
                m.run(m.cyc + 3)
            m.wr(0x4025, 0x71, m.cyc), m.run(m.cyc + 900), m.wr(0x4025, 0x25, m.cyc)
            first = decode_side(m.disk.tracks[0])[0]
            assert first["data"] == side[:15] + bytes([7]) * 10 + side[25:56] and first["crc_ok"], (drive, extra)
    return "5 種"


def test_difftest():
    """自分で書いた 2 つの ROM に、わざと違いを入れて、比べる道具が全部見つける事を確かめる。"""
    base = [0x85, 0x20, 0xA9, 0x20, 0x8D, 6, 0x20, 0xA9, 0x00, 0x8D, 6, 0x20, 0x86, 0x21, 0xA9, 5, 0x8D, 7, 0x20, 0x60]
    # A を $20 へ／VRAM $2000 へ 5 を書く／X を $21 へ／戻る
    cases = [dict(name="t", entry="E000", a="*", x="*", y="*")]

    def diffs(change, keys):
        code = list(base)
        change(code)
        c = [difftest.resolve(cases[0], 3)]
        a, b = (difftest.run_one(rom_of(x), c[0]) for x in (base, code))
        got = set(difftest.compare(a, b, c[0], 0)[0])
        assert got == set(keys), (got, keys)
    diffs(lambda c: None, [])
    diffs(lambda c: c.__setitem__(1, 0x30), ["ram"])                                  # 書く番地
    diffs(lambda c: c.__setitem__(8, 0x01), ["ciram", "log", "ppu"])   # VRAM の番地
    diffs(lambda c: c.__setitem__(15, 6), ["a", "ciram", "log"])                      # 書く値
    diffs(lambda c: c.__setitem__(-1, 0xE8) or c.append(0x60), ["x", "cycles"])  # X を 1 増やしてから戻る
    diffs(lambda c: c.__setitem__(-1, 0x4C) or c.extend((0x13, 0xE0)), ["end", "ret", "s", "cycles"])   # 戻って来ない
    diffs(lambda c: c.__setitem__(-1, 0x68) or c.extend((0x18, 0x69, 1, 0x48, 0x60)), ["ret", "a", "cycles"])
    a = difftest.resolve(dict(name="r", a="*", ram={"0300": {"bytes": 8}}), 5)
    assert a == difftest.resolve(dict(name="r", a="*", ram={"0300": {"bytes": 8}}), 5) and len(a["ram"]["0300"]) == 8
    return "7 種"


# ---------------------------------------------------------------- 本物の BIOS での確認

def bios_checks(real, v59):
    """本物と本物で違い 0、版 59 と本物の MemFill で分かっている違いが出る事、小さな処理の答えを確かめる。"""
    cases = difftest.load_cases(Path(__file__).with_name("cases_basic.json"))
    rs = difftest.run_cases(real, real, cases, fuzz=20, seed=100, jobs=8, tol=0)
    bad = [r["name"] for r in rs if not r["same"]]
    print(f"本物と本物：{len(rs)} 回、違い {len(bad)}（サイクルも比べた）")
    assert not bad
    stuck = sorted({r["name"] for r in rs if r["real"]["end"] == "戻って来ない"})
    print("本物で戻って来なかった試験：", "、".join(stuck) or "無し")
    n = 0
    for seed in range(50):                            # MemFill：本物の答えそのもの
        c = difftest.resolve(dict(name="MemFill", entry="EAD2", a="*", x={"rand": [2, 4]}, y={"rand": [4, 7]}), seed)
        a, b = (difftest.run_one(Path(p).read_bytes()[-8192:], c) for p in (real, v59))
        want = bytes([c["a"]]) * ((c["y"] - c["x"] + 1) * 256)
        for r in (a, b):
            assert r["ram"][c["x"] << 8:(c["y"] + 1) << 8] == want
        assert (a["a"], a["x"], a["y"], a["ram"][0], a["ram"][1]) == (c["a"], 0, 0, 0, c["x"] - 1)
        assert (b["a"], b["ram"][1], b["x"]) == (c["y"], c["y"], c["a"])
        d = difftest.compare(a, b, c)[0]
        assert "ram" in d and {"a", "x"} & set(d)
        n += 1
    print(f"MemFill：本物 A＝値・X＝0・Y＝0・$00＝0・$01＝初めのページ−1、版 59 A と $01＝終わりのページ・X＝値（{n} 回とも）")
    rom = Path(real).read_bytes()[-8192:]
    for page, rows in ((0x20, 7), (0x00, 3), (0x24, 1)):   # VRAMFill：A が $20 以上なら画面の表と色、下なら絵
        c = difftest.resolve(dict(name="VRAMFill", entry="EA84", a=page, x=0x5A, y=rows), 1)
        r = difftest.run_one(rom, c)
        if page < 0x20:
            assert r["chr"][page << 8:(page << 8) + rows * 256] == b"\x5a" * (rows * 256)
        else:
            at = (page - 0x20) * 256 if page == 0x20 else 0        # $FA の初めの値では $2000 と $2400 は同じ所
            assert r["ciram"][at:at + 0x3C0] == b"\x5a" * 0x3C0 and r["ciram"][at + 0x3C0:at + 0x400] == bytes([rows]) * 64
    print("VRAMFill：3 通りとも埋まった")


def load_one(arg):
    """1 枚のディスクの各面を LoadFiles（起動の時と同じ「上限の番号まで全部」）で読み、中身を画像と比べる。"""
    rom, path, drive = arg
    rom, out = Path(rom).read_bytes()[-8192:], []
    _, sides = load_fds(path)
    for i, side in enumerate(sides):
        blocks, _ = split_blocks(side)
        if len(blocks) < 2:
            out.append(f"{i}:形が違う")
            continue
        c = difftest.resolve(dict(name="", entry="E1F8", args="00 5E 10 5E", max_cycles=90_000_000, drive=drive,
                                  ram={"5E00": "FF " * 10, "5E10": "FF"}, disk=dict(path=str(path), side=i), vram_fill=0), 1)
        r = difftest.run_one(rom, c)
        ram, chr_, nt, n = bytearray(r["ram"]), bytearray(r["chr"]), {}, 0
        for h, body in list(zip(blocks[2::2], blocks[3::2]))[:blocks[1][1]]:   # 読むはずの物を、順に重ねる
            if h[2] > blocks[0][25]:
                continue
            n += 1
            a, d = h[11] | h[12] << 8, body[1:]
            if h[15] == 0:
                for k, b in enumerate(d):
                    e = a + k & 0xFFFF
                    if 0x6000 <= e < 0xE000 or 0x200 <= e < 0x800 and a >= 0x200:
                        ram[e] = b
            else:
                for k, b in enumerate(d):
                    e = a + k & 0x3FFF
                    if e < 0x2000:
                        chr_[e] = b
        if r["end"] != "戻った":                      # 読んだファイルが割り込みを起こして、途中でゲームが動き出した
            out.append(f"{i}:ok 読む途中でゲームへ飛んだ（${r['pc']:04X}、{r['cycles'] / 1789773:.2f} 秒）")
            continue
        bad = sum(p != q for p, q in zip(ram[0x200:], r["ram"][0x200:])) + sum(p != q for p, q in zip(chr_, r["chr"]))
        out.append(f"{i}:{'ok' if r['a'] == 0 and r['y'] == n and bad == 0 else 'NG'} エラー {r['a']:02X} "
                   f"数 {r['y']}/{n} 違うバイト {bad} {r['cycles'] / 1789773:.2f} 秒")
    return Path(path).stem, all(":ok" in o for o in out), " ｜ ".join(out)


def patched(path, out):
    """ゲームへ渡った所で止まるように、起動のファイルを少し替えた写しを作る。

    初めに読まれる方のプログラムの頭を「自分へ飛び続ける」3 バイトに、$DFF6〜$DFFF（入口の番地の表）を全部
    そこを指す形に替える。ゲームの初めの命令が動く前の作業 RAM を、FCEUmm と比べるため。書く先は一時フォルダだけ。
    入口の表か、3 バイトを置ける所が見つからない時は False を返す。
    """
    head, sides = load_fds(path)
    s, found, spot, pos, files = bytearray(sides[0]), False, None, 0, []
    blocks, _ = split_blocks(s)
    for i, b in enumerate(blocks):                    # 起動の時に読まれる PRG を、(番地, 大きさ, 画像の中の位置) で集める
        h = blocks[i - 1] if i % 2 and i > 2 else None
        if h and h[15] == 0 and h[2] <= blocks[0][25]:
            files.append((h[11] | h[12] << 8, len(b) - 1, pos + 1))
        pos += len(b)
    for n, (a, size, at) in enumerate(files):         # 後のファイルに上書きされない、初めの 3 バイトを探す
        if size >= 3 and (0x200 <= a < 0x7F0 or 0x6000 <= a < 0xDFF0) and not any(
                p < a + 3 and a < p + q for p, q, _ in files[n + 1:]):
            spot = a
            s[at:at + 3] = bytes((0x4C, a & 255, a >> 8))
            break
    if spot is None:
        return False
    for a, size, at in files:
        for k in range(0xDFF6, 0xE000):
            if a <= k < a + size:
                s[at + k - a] = spot >> 8 if k & 1 else spot & 255
                found = True
    out.write_bytes(head + bytes(s) + b"".join(sides[1:]))
    return found


def boot_one(arg):
    """1 枚を電源を入れた所からゲームへ渡るまで動かし、FCEUmm と、渡るフレーム・作業 RAM を比べる。"""
    real, runner, tmp, path, k = arg
    rom, name = Path(real).read_bytes()[-8192:], Path(path).stem
    work = Path(tmp) / f"boot{k}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        m = Machine(rom, Disk(path), log=False)
        m.reset()
        why = m.run(90_000_000, allow=())             # 本物の長さのドライブで、最後まで行くか
        text = f"本物の長さ {'渡った' if why == 'outside' else '渡らない'} {m.cyc / 1789773:.2f} 秒"
        ok = patched(path, work / "p.fds")
        if not ok:
            return name, why == "outside", text + "、止める細工が出来ない（入口のファイルが無い）"
        m = Machine(rom, Disk(sides=load_fds(work / "p.fds")[1]), log=False, **FCEUMM)
        m.reset()
        hit = m.run(60_000_000, allow=())
        frame = m.cyc * 3 // DOTS + 1                 # FCEUmm と同じく 1 から数える
        if hit != "outside":
            return name, False, text + "、FCEUmm の形で渡らない"
        end = frame + 5
        (work / "s.json").write_text(json.dumps(dict(end=end, keys=[], shots=[], ram_from=1)))
        subprocess.run([sys.executable, str(runner), str(Path(real).parent), str(work / "p.fds"), str(work / "s.json"),
                        str(work / "out")], check=True, capture_output=True, timeout=120, cwd=Path(runner).parent)
        ram = (work / "out" / "ram.bin").read_bytes()
        at = lambda f: ram[(f - 1) * 2048:f * 2048]
        fc = next((f for f in range(1, end + 1) if at(f)[0x102] == 0x35), None)   # 起動済みの印（$0102）が付くフレーム
        n = Machine(rom, Disk(sides=load_fds(work / "p.fds")[1]), log=False, **FCEUMM)
        n.reset()
        mine = None
        for f in range(max(1, frame - 6), end + 1):   # 同じ印を、こちらでもフレームの終わりごとに見る
            n.run(-(-f * DOTS // 3))
            if mine is None and n.m[0x102] == 0x35:
                mine = f
        last = at(end)                                # 渡った後の、止まった形の作業 RAM
        # スタックの使い終わった所には、割り込みがどの命令で入ったかの跡が残るので、分けて数える
        diff = [a for a in range(0x800) if last[a] != n.m[a]]
        live = [a for a in diff if not 0x104 <= a <= 0x1FF]
        # 読む途中で乗っ取るゲームは、割り込みが来た瞬間の「読んだ数」（$000A〜$000D）が 3 バイトまでずれてよい。
        # 印のフレームは、画面の切れ目のすぐ近くで付く時だけ 1 ずれてよい。どちらも「ほぼ」と書いて分ける
        gap = max(((last[lo] | last[lo + 1] << 8) - (n.m[lo] | n.m[lo + 1] << 8) + 0x8000 & 0xFFFF) - 0x8000 for lo in (10, 12))
        near = set(live) <= {10, 11, 12, 13} and abs(gap) <= 3 and (fc is None) == (mine is None) and abs((fc or 0) - (mine or 0)) <= 1
        exact = fc == mine and not live
        return name, why == "outside" and (exact or near), (
            f"{'一致' if exact else 'ほぼ' if near else '違う'}：{text}、印のフレーム FCEUmm {fc}／こちら {mine}、渡るフレーム {frame}、RAM の違い {len(live)}"
            f"（{' '.join(f'{a:04X}:{last[a]:02X}/{n.m[a]:02X}' for a in live[:6])}）、スタックの跡 {len(diff) - len(live)}")
    finally:
        for p in list((work / "out").glob("*")) + list(work.glob("*")):   # 自分の一時ファイルだけを消す
            if p.is_file():
                p.unlink()


def many(func, args, jobs):
    """たくさんのディスクを同時に流し、1 本 1 行で出す。違いのあった数を返す。"""
    bad, near, start = 0, 0, time.time()
    with ProcessPoolExecutor(min(jobs, 10)) as ex:
        for name, ok, text in ex.map(func, args):
            bad += not ok
            near += text.startswith("ほぼ")
            print("ok " if ok else "NG ", name, text, flush=True)
    print(f"\n{len(args)} 本：合格 {len(args) - bad}（うち「ほぼ」{near}）、違い {bad}（{time.time() - start:.0f} 秒）")
    return bad


def main():
    """引数に合わせて試験を選んで流す。違いがあれば 1 で終わる。"""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argv, jobs = sys.argv[1:], 8
    if "--jobs" in argv:
        i = argv.index("--jobs")
        jobs = int(argv[i + 1])
        del argv[i:i + 2]
    if argv and argv[0] == "fuzz":
        seeds, bad = range(int(argv[1]), int(argv[1]) + int(argv[2])), 0
        with ProcessPoolExecutor(min(jobs, 10)) as ex:
            for seed, got in zip(seeds, ex.map(fuzz_pair, seeds, chunksize=8)):
                if got:                               # 違った種と、違った項目の名前だけを出す
                    bad += 1
                    print(f"NG 種 {seed}", *got)
        print(f"{len(seeds)} 本：違い {bad}")
        return 1 if bad or not seeds else 0
    if argv and argv[0] == "bios":
        bios_checks(argv[1], argv[2])
        return 0
    if argv and argv[0] == "load":
        drive = "real"
        if "--block" in argv:                         # FCEUmm に合わせた簡単なドライブで読む
            argv.remove("--block")
            drive = "block"
        return 1 if many(load_one, [(argv[1], p, drive) for p in argv[2:]], jobs) else 0
    if argv and argv[0] == "boot":
        return 1 if many(boot_one, [(argv[1], argv[2], argv[3], p, k) for k, p in enumerate(argv[4:])], jobs) else 0
    tests = [(k, f) for k, f in globals().items() if k.startswith("test_")]
    for name, func in tests:
        t = time.time()
        text = func()
        print(f"合格 {name[5:]:12} {text}（{time.time() - t:.1f} 秒）：{func.__doc__.splitlines()[0]}")
    print(f"全部 {len(tests)} 種の試験が合格")
    return 0


if __name__ == "__main__":
    sys.exit(main())
