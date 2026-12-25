"""本物と自作の BIOS に同じ入力を与え、処理 1 つずつの結果を比べて表にする道具。

使い方
    python difftest.py 本物.rom 自作.rom cases_basic.json                         （試験の一覧を全部流す）
    python difftest.py 本物.rom 自作.rom cases_basic.json --only MemFill --fuzz 200 （乱数の入力で 200 回ずつ）
    python difftest.py 本物.rom 自作.rom --entry EAD2 --a 55 --x 03 --y 05          （その場で 1 つだけ）
    python difftest.py 本物.rom 自作.rom 結果.json --replay                        （前の結果の、違った入力だけをやり直す）
    ほかの引数は --help。終わりの番号は、全部同じなら 0、違い・判定不能・狙い外れがあれば 1、引数の間違いは 2。

試験の一覧（JSON）の書き方
    {"defaults": {どの試験にも足す項目}, "cases": [{試験}, …]}。文字で書いた数は全部 16 進（"EAD2"・"$EAD2"）。
    name     名前                      entry   呼ぶ番地
    via      "jsr"（既定）・"jmp"・"nmi"・"irq"（割り込みとして入る）・"reset"（電源を入れてゲームへ渡るまで）
    a x y    レジスター                  p       フラグ 1 バイト（N V - - D I Z C）。既定は 04（割り込み禁止だけ）
    s        スタックの位置（既定 F0）      args    JSR の後ろに並べる引数（"00 03 FF" か [数, …]）
    org      JSR を置いた事にする番地（既定 5000。試験の道具だけにある窓なので、処理に上書きされない）
             5000 だと引数の番地の下のバイトが 2 になり、処理が使う回数の 2 と同じになる。回数の入れ忘れを
             見つけたい試験では、5005 などにずらす
    ram      {"番地": 値 か "並び"}        ram_fill  RAM の初めの値。"random"（既定。両方に同じ乱数）か数
             置けるのは $0000〜$07FF・$5000〜$5FFF（試験用の窓）・$6000〜$DFFF だけ（ROM に置くと両方が同じ物になる）
    vram     {"番地": …}（$0000〜$3FFF）   vram_fill 同じく、CHR・画面の表・パレット・OAM の初めの値
    oam      {"番地": …}                 regs    呼ぶ前にレジスターへ書く物 [["2000","90"], …]
    pads     {"p1":…,"p2":…,"e1":…,"e2":…}（上のビットから A B SELECT START 上 下 左 右）
    pads_at  [[サイクル, {pads と同じ}], …]  keyboard [[段,列,ビット], …]（キーボードをつなぐ。空の並びも可）
    disk     {"path": .fds/.zip, "side": 0, "inserted": true, "protect": false,
              "swap": [[サイクル, "eject"], [サイクル, "insert", 面], …]}
             path の代わりに "make": [[番号, "名前", "番地", 種類, 大きさ], …] で、中身が決まった乱数の
             ディスクをその場で作れる（"ident": 10 バイト、"boot": 番号の上限、"count": ファイル数も書ける）。
             大きさの後ろに 6 つ目として中身のバイトを書くと、乱数の頭をそれに替える
             "harm": [[ブロック, 壊し方, 値…], …] でわざと壊す（壊し方は fds_sim.py の Disk.harm。値は 10 進か "16 進"）。
             swap に [サイクル, "harm", ブロック, 壊し方, 値…] と書くと、その時刻に壊す・直す
    drive    "real"（既定）・"block"（FCEUmm に合わせた簡単なドライブ）    d1  true で $4030 のビット 1 にも転送の旗
    machine  Machine へそのまま渡す引数の組（{"battery": false} など。"FCEUMM" と書くと FCEUmm に合わせる組）
    dot      画面のどの点から始めるか（0〜89341）      max_cycles 打ち切り（既定 3000000）
    allow    RAM の中で動かしてよい範囲 [["6000","6FFF"], …]（BIOS から呼ばれる側のプログラムを ram に置く時）
    ignore   違っても数えない物 ["y", "flags:NV", "ram:0000-000F", "log", …]
    strict   「参考」の項目のうち、違いに数える物 ["reads", "timing", …]（全部の試験に付けるなら --strict）
    cycle_tol・log_tol  かかったサイクル・書き込みの時刻の差が、これを超えたら違いに数える（--cycle-tol・--log-tol が優先）
    code     {"番地": "LDA #FF; JSR E3E7; JMP 5040"}  試験用の窓（$5000〜$5FFF）などに置く小さなプログラム。
             命令は ; で区切り、数は 16 進。2 けたはゼロページ、4 けたは 16 ビットの番地。"JSR E7A3 *10" は
             10 回（ここだけ 10 進）くり返す。"=00 04" は、そのままのバイト。窓の中は allow が無くても動く
    before   前の手順。"LDA #03; JSR E68F" のように code と同じ書き方。試す処理を呼ぶ前に、**いつも本物の ROM で**
             動かして、途中の状態（ディスクの頭の位置・$0101 など）を作る。その後で試す ROM に差し替える。
             だから、違いが出たら必ず試した処理のせい。a x y p に "keep" と書くと、前の手順の残した値で呼ぶ。
             swap・pads_at の時刻と、かかったサイクル・書き込みの列は、前の手順が終わってから数える
    vary     [{"name": 付け足す名前, 替える項目…}, …]  1 つの試験を、少しずつ替えた幾つもの試験に分ける
    drives   ["real", "block"]  同じ試験を 2 つの形のドライブで流す（block の方は名前に〔block〕が付く）
    aim      {"a": "27", "end": "戻った"}  本物がこうなるはずの試験だという印。本物の結果が違えば「狙い外れ」として
             出し、違いがあった時と同じ番号で終わる（エラーを起こすつもりが起きていない試験を見つける）。
             書ける項目：a x y end（頭の文字だけでよい）ret count（書いた後のディスクのファイル数）。値は 16 進
             "end": "戻って来ない" と書いた試験だけ、両方が打ち切りまで待ち続けても「同じ」に出来る
    乱数：値の代わりに "*"（0〜255）、{"rand":[下,上]}、{"choice":[…]}、{"bytes": 個数} と書ける。

比べる物（結果の項目の名前）
    end 終わり方（戻った・外へ飛んだ・戻って来ない・命令の誤り）と行き先／ret 戻り番地（JSR の次から何バイト先か）
    a x y／flags／s／ram／chr・ciram・pal・oam／ppu（番地・$2000・$2001 など）／log 書き込みの列（番地・値・順番）
    irq・nmi 割り込みを受けた回数／state 次の処理から見える残り（ボタンの読み位置・$2007 の遅れの 1 バイト・
        $4020〜$4026 に書いた値・片付けていない割り込みなど。時刻だけでは変わらない物）
    disk 全部の面の、ディスクの上の生の並び。どのブロックの何が違うかを、位置と個数だけで出す
「参考」の項目（速さが少し違うだけでも変わるので、ふだんは違いに数えない。strict で数えられる）
    cycles   かかったサイクル（いつも表にも出す。cycle_tol か --cycle-tol の数を超えたら違いに数える）
    log_time 書き込みの時刻（処理の始まりから数える。log_tol か --log-tol の数を超えたら違いに数える）
    reads    読むだけで何かが変わるレジスター（$2002・$2007・$4015〜$4017・$4030・$4031）を読んだ回数
    timing   終わった瞬間の、時刻で変わる状態（画面の数・VBlank の旗・ディスクの頭の位置など）
    gaps     ディスクのブロックの前の空白の長さと、最後のブロックの後ろを 0 で消した長さ
    stack    処理が積んで使い終わったスタック（最後の S より下）の中身。積んでいない所は ram として比べる

判定不能：両方とも打ち切りまで戻って来ない、両方とも正式でない命令に当たった、試験の書き方が間違っている、の
どれか。処理の終わりまで比べていないので、「同じ」に数えない。

ROM の中身が混じり得る値（VRAM・ディスクの中身と $2007 に書いた値）は、番地と個数だけを出し、値は出さない。
"""
import argparse
import copy
import itertools
import json
import os
import random
import re
import sys
import unicodedata
import zlib
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asm6502 import OPCODES  # noqa: E402
from fds_sim import FCEUMM, OPS, BadOpcode, Disk, Machine, decode_side, make_side  # noqa: E402

ORG = 0x5000
WINDOW = (0x5000, 0x5FFF)      # 試験の道具だけにある窓（本物では何も無い番地）
BEFORE = 0x5C00                # 前の手順（before）を置く番地
PLACES = [(0, 0x7FF), WINDOW, (0x6000, 0xDFFF)]     # 試験の指定で書いてよい所（本体の RAM・窓・ディスクシステムの RAM）
# 読むだけで何かが変わるレジスター。読んだ回数を数える
TOUCHY = {0x2002, 0x2007, 0x4015, 0x4016, 0x4017, 0x4030, 0x4031}
LOG_MAX = 1_000_000                                  # 見積もり：書き込みの記録の上限。今ある試験の本物は、いちばん多くて約 13 万回
PUSHES = dict(JSR=2, BRK=3, PHA=1, PHP=1)            # スタックに積む命令と、積むバイト数
# 「参考」の項目の名前と、表に出す説明
NOTES = dict(cycles="かかったサイクル", log_time="書き込みの時刻", reads="読むと変わるレジスターを読んだ回数", timing="時刻で変わる状態",
             gaps="ディスクの空白の長さ", stack="使い終わったスタック")
# 終わった時に Machine から取る状態。初めの組は処理の中身だけで決まる物、次の組は速さが違うだけで変わる物
STATE = ("oamaddr", "rbuf", "strobe", "sh", "krow", "kout", "ctrl", "enable", "extout", "treload", "tflag", "apu_flag", "nmi",
         "unhurt")                                    # 初めの組の最後だけは試験の道具の物：swap の harm が効かなかった回数
TIMING = ("frame", "vbl", "pdb", "pos", "ready", "eoh", "synced", "flag", "crc", "rdata", "wdata", "tctl")
HIDDEN = {"rbuf", "pdb", "rdata", "wdata"}           # ROM やディスクの中身かもしれないので、値を出さない物
# 電源を入れた後の BIOS が置いている値（NESdev Wiki「FDS BIOS」の表）。乱数で埋めた後に、この形へ直す
WORK = {0xF9: 0xFF, 0xFA: 0x2E, 0xFB: 0, 0xFC: 0, 0xFD: 0, 0xFE: 6, 0xFF: 0x10,
        0x100: 0xC0, 0x101: 0x80, 0x102: 0x35, 0x103: 0xAC}


# ---------------------------------------------------------------- 入力を決める

def num(v):
    """数を読む。文字は 16 進（$ や 0x は付けても付けなくてもよい）。"""
    return int(v.replace("$", "").replace("0x", ""), 16) if isinstance(v, str) else int(v)


def pick(v, rnd):
    """乱数の書き方（"*"、rand、choice、bytes）を、実際の値に直す。ふつうの値はそのまま返す。"""
    if v == "*":
        return rnd.randrange(256)
    if isinstance(v, dict):
        if "rand" in v:
            return rnd.randint(num(v["rand"][0]), num(v["rand"][1]))
        if "choice" in v:
            return pick(rnd.choice(v["choice"]), rnd)
        if "bytes" in v:
            return [rnd.randrange(256) for _ in range(num(v["bytes"]))]
        return {k: pick(x, rnd) for k, x in v.items()}
    if isinstance(v, list):
        out = []
        for x in v:                                   # 並びの途中の {"bytes": n} は、広げてつなげる
            y = pick(x, rnd)
            out.extend(y) if isinstance(x, dict) and "bytes" in x else out.append(y)
        return out
    return v


def as_bytes(v):
    """数 1 つ、"00 11"、[数, …] のどれでも、バイトの並びにする。"""
    if isinstance(v, str):
        v = v.replace("$", " ").replace(",", " ")
        return bytes.fromhex(v if len(v.replace(" ", "")) % 2 == 0 else "0" + v)
    return bytes(num(x) for x in v) if isinstance(v, list) else bytes([num(v)])


def resolve(case, seed):
    """試験 1 つと種（seed）から、乱数を全部決めた試験を作る。同じ種なら必ず同じ物になる。"""
    rnd = random.Random(seed)
    out = {k: pick(v, rnd) if k not in ("name", "disk", "machine", "allow", "ignore", "strict", "aim") else v for k, v in case.items()}
    out.setdefault("seed", seed)                      # RAM を埋める乱数の種
    return out


def merge(base, patch):
    """試験 base に patch を重ねた写しを返す。ram・disk などの組は中の項目ごとに重ね、ほかの項目は置き換える。"""
    out = copy.deepcopy(base)
    for k, v in patch.items():
        both = k in ("ram", "vram", "disk", "machine", "pads", "code", "aim") and isinstance(v, dict) and isinstance(out.get(k), dict)
        out[k] = {**out[k], **copy.deepcopy(v)} if both else copy.deepcopy(v)
    return out


def expand(case):
    """vary と drives を広げて、試験の一覧にする。どちらも無ければ、そのまま 1 つだけ返す。"""
    case = dict(case)
    vary, drives, out = case.pop("vary", [{}]), case.pop("drives", [None]), []
    for patch in vary:
        for drive in drives:
            c = merge(case, {k: v for k, v in patch.items() if k != "name"})
            c["name"] = case["name"] + ("：" + patch["name"] if "name" in patch else "")
            if drive:
                c["drive"] = drive
                c["name"] += "〔block〕" if drive == "block" else ""
            out.append(c)
    if not out:                                       # vary か drives が空だと、試験が黙って消えてしまう
        raise CaseError(f"試験「{case['name']}」の vary か drives が空")
    return out


# 小さなプログラムの、値の書き方 → アドレス方式。上から順に当てはめる
SHAPES = [(r"", "imp"), (r"#([0-9A-F]{2})", "imm"), (r"\(([0-9A-F]{4})\)", "ind"), (r"\(([0-9A-F]{2}),X\)", "indx"),
          (r"\(([0-9A-F]{2})\),Y", "indy"), (r"([0-9A-F]{2})", "zp"), (r"([0-9A-F]{2}),X", "zpx"),
          (r"([0-9A-F]{2}),Y", "zpy"), (r"([0-9A-F]{4})", "abs"), (r"([0-9A-F]{4}),X", "absx"),
          (r"([0-9A-F]{4}),Y", "absy")]


def tiny(text, org):
    """code・before の小さなプログラムを、番地 org に置くバイト列に直す。書き方は頭の説明。"""
    out = b""
    for line in filter(None, (s.strip() for s in text.replace("$", "").upper().split(";"))):
        if line[0] == "=":
            out += bytes.fromhex(line[1:])
            continue
        line, _, times = line.partition("*")
        name, _, value = line.strip().partition(" ")
        for _ in range(int(times or 1)):
            for shape, mode in SHAPES:
                got = re.fullmatch(shape, value.replace(" ", ""))
                if not got:
                    continue
                if mode == "abs" and "rel" in OPCODES[name]:      # 分岐は行き先の番地で書く
                    step = int(got[1], 16) - (org + len(out) + 2)
                    if not -128 <= step <= 127:
                        raise ValueError(f"{line} の行き先が遠すぎる")
                    out += bytes((OPCODES[name]["rel"], step & 255))
                    break
                if mode == "imp" and "acc" in OPCODES[name]:
                    mode = "acc"
                if mode in OPCODES[name]:
                    out += bytes([OPCODES[name][mode]]) + (int(got[1], 16).to_bytes(len(got[1]) // 2, "little") if got.groups() else b"")
                    break
            else:
                raise ValueError(f"小さなプログラムの「{line}」が読めない")
    return out


class CaseError(ValueError):
    """試験の書き方の間違いの知らせ。その試験は「判定不能」になる。"""


class BeforeError(CaseError):
    """前の手順が最後まで行かなかった時の知らせ。試験の書き方の間違い。"""


class Endless(Exception):
    """レジスターへの書き込みが LOG_MAX を超えた時の知らせ。戻って来ないのと同じに扱う。"""


class Probe(Machine):
    """比べるための記録を足した Machine。動きは変えない。

    low     スタックの位置 S が、いちばん下がった所。ROM は幾つかの命令をまとめて動かすので、まとまりの中で
            積んですぐ取り出した分は見えない（その時は pushed_exactly で 1 命令ずつ調べ直す）
    jumped  S が一度に大きく下がった印（TXS で動かした時。間の所は積んでいないので、調べ直す）
    pushed  割り込みと試験の用意で積んだ、スタックの中の位置
    reads   {読むと変わるレジスターの番地: 読んだ回数}
    """

    def __init__(self, *a, **kw):
        """引数は Machine と同じ。"""
        self._s, self.reads = 0xFF, {}
        self.watch()
        super().__init__(*a, **kw)

    def watch(self):
        """今の S から、スタックの記録を始め直す。"""
        self.low, self.jumped, self.pushed = self._s, False, set()

    @property
    def S(self):
        """スタックの位置（Machine の S と同じ物）。"""
        return self._s

    @S.setter
    def S(self, v):
        if v < self.low:
            self.jumped |= self._s - v > 24           # 1 つのまとまりは 24 命令まで。ふつうの処理はこんなに積まない
            self.low = v
        self._s = v

    def events(self, now):
        """予定を片付ける。ついでに記録の数を見て、書き続けて戻らない ROM が記憶を使い切る前に Endless で止める。"""
        super().events(now)
        if len(self.log) > LOG_MAX:
            raise Endless

    def push(self, v):
        """スタックに 1 バイト積み、積んだ位置を覚える（割り込みの時に呼ばれる）。"""
        self.pushed.add(self._s)
        super().push(v)

    def rd(self, a, t):
        """レジスターの読み。読むと変わる物だけ、回数を数える。"""
        reg = 0x2000 | a & 7 if a < 0x4000 else a     # $2008〜$3FFF は $2000〜$2007 のくり返し
        if reg in TOUCHY:
            self.reads[reg] = self.reads.get(reg, 0) + 1
        return super().rd(a, t)


# ---------------------------------------------------------------- 1 回動かす

def made_disk(text):
    """disk の "make" の指定（JSON の文字）から、自作の中身のディスクを作る。中身は番号ごとに決まった乱数。"""
    d, files = json.loads(text), []
    for i, (fid, name, addr, kind, size, *head) in enumerate(d["make"]):
        data = bytearray(random.Random(i + 1).randbytes(num(size)))
        for h in head:                                # 中身を決めたい時（割り込みを起こすファイルなど）
            data[:len(as_bytes(h))] = as_bytes(h)
        files.append(dict(id=num(fid), name=name, addr=num(addr), type=kind, data=bytes(data)))
    kw = {k: num(d[k]) for k in ("boot", "count") if k in d}
    if "ident" in d:
        kw["ident"] = as_bytes(d["ident"])
    return Disk(sides=[make_side(files, **kw)], protect=d.get("protect", False))


def allowed(c):
    """RAM の中で動かしてよい範囲。小さなプログラムを使う試験では、それを置いた範囲も足す。"""
    out = [(num(a), num(b)) for a, b in c.get("allow", [])]
    return out + [(num(a), num(a) + len(tiny(t, num(a))) - 1) for a, t in c.get("code", {}).items()]


def put(m, a, data, what):
    """試験の指定のバイト列を番地 a に置く。書いてよい所（PLACES）からはみ出す時は CaseError。"""
    if not any(lo <= a and a + len(data) - 1 <= hi for lo, hi in PLACES):
        raise CaseError(f"{what} は ${a:04X} に置けない（$0000〜$07FF・$5000〜$5FFF・$6000〜$DFFF のどれかの中だけ）")
    m.m[a:a + len(data)] = data


def check_window(parts):
    """置いた物の一覧 [(名前, 番地, 長さ), …] に重なりがあれば CaseError。後から置いた物が、前の物を黙って壊すため。"""
    parts = sorted(parts, key=lambda p: p[1])
    for (n1, a1, size), (n2, a2, _) in zip(parts, parts[1:]):
        if a1 + size > a2:
            raise CaseError(f"{n1}（${a1:04X}〜）と {n2}（${a2:04X}〜）が重なる")


def run_before(m, c):
    """前の手順 before を動かし、途中の状態を作る。最後まで行かなければ BeforeError。"""
    code = tiny(c["before"], BEFORE)
    put(m, BEFORE, code, "before")
    m.A = m.X = m.Y = 0
    m.S, m.pc, m.attn, m.idl = num(c.get("s", 0xF0)), BEFORE, 1, -1
    m.set_p(4)
    try:
        why = m.run(m.cyc + 60_000_000, stops=(BEFORE + len(code),), allow=allowed(c) + [(BEFORE, BEFORE + len(code))])
    except BadOpcode as e:
        why = f"命令の誤り：{e}"
    if why != "stop":
        raise BeforeError(f"前の手順が最後まで行かない（{why}、${m.pc:04X}）")
    if m.S != num(c.get("s", 0xF0)):
        raise BeforeError(f"前の手順でスタックの位置がずれた（${m.S:02X}）")


def setup(rom, c, base=None):
    """決まった試験 c のとおりに Machine を用意し、（機械、JSR を置いた番地）を返す。

    base は、前の手順 before を動かす ROM（本物）。before があれば、それを動かしてから rom に差し替える。
    """
    d = c.get("disk")
    disk = None
    via, org, entry = c.get("via", "jsr"), num(c.get("org", ORG)), num(c.get("entry", 0))
    if via not in ("jsr", "jmp", "nmi", "irq", "reset"):
        raise CaseError(f"via の {via} は無い")
    if set(c.get("strict", [])) - set(NOTES):
        raise CaseError(f"strict に書けるのは {'・'.join(NOTES)} だけ")
    if d and "make" in d:
        disk = made_disk(json.dumps(d, sort_keys=True))
    elif d:
        disk = Disk(d["path"], protect=d.get("protect", False))
    hurt = lambda k, n, what, *v: k.harm(d.get("side", 0), n, what, *(num(x) for x in v))

    def hurt_later(q, v):
        """swap の harm。試す ROM が先に面を壊していて相手のブロックが無い時は、止まらずに回数だけを数える。"""
        try:
            hurt(q.disk, *v)
        except ValueError:
            q.unhurt += 1
    for spec in (d or {}).get("harm", []):
        hurt(disk, *spec)
    kbd = {tuple(k) for k in c["keyboard"]} if "keyboard" in c else None
    kw = dict(FCEUMM) if c.get("machine") == "FCEUMM" else dict(c.get("machine") or {})
    if "drive" in c:                                  # 試験や --drive で決めた形を、machine の組より優先する
        kw["drive"] = c["drive"]
    if kw.get("log", True) is not True:
        raise CaseError("machine の log は切れない（書き込みの列を比べるため）")
    kw.setdefault("d1_transfer", c.get("d1"))
    kw.setdefault("frame_dot", num(c.get("dot", 0)))
    fill, rnd = c.get("ram_fill", "random"), random.Random(c["seed"])
    if fill == "random":
        ram = bytearray(0xE000)
        ram[0:0x800], ram[0x6000:0xE000] = rnd.randbytes(0x800), rnd.randbytes(0x8000)
        fill = bytes(ram)
    m = Probe(rom, disk, side=d.get("side", 0) if d else 0, inserted=d.get("inserted", True) if d else False,
              pads={k: num(v) for k, v in c.get("pads", {}).items()}, keyboard=kbd,
              ram_fill=kw.pop("ram_fill", num(fill) if isinstance(fill, str) else fill), **kw)
    vf = c.get("vram_fill", "random")
    for store in (m.chr, m.ciram, m.pal, m.oam):      # 初めの VRAM・パレット（6 ビット）・OAM
        store[:] = rnd.randbytes(len(store)) if vf == "random" else bytes([num(vf)]) * len(store)
    m.pal[:] = bytes(b & 63 for b in m.pal)
    if via != "reset":
        for a, v in WORK.items():
            m.m[a] = v
    for a, v in c.get("ram", {}).items():
        put(m, num(a), as_bytes(v), "ram")
    parts = []                                        # 置いたプログラムどうしの重なりを調べるための一覧
    for a, text in c.get("code", {}).items():
        b, a = tiny(text, num(a)), num(a)
        put(m, a, b, "code")
        parts.append(("code", a, len(b)))
    first = [(0x4017, 0xC0), (0x4023, 0), (0x4023, 0x83), (0x4025, m.m[0xFA]), (0x4026, m.m[0xF9]),
             (0x2000, m.m[0xFF]), (0x2001, m.m[0xFE])]
    if via == "reset":                                # 電源を入れる所からの時は、試験で指定した物だけを書く
        first = []
    for a, v in first + [(num(a), num(v)) for a, v in c.get("regs", [])]:   # 起動が済んだ後の形に、レジスターもそろえる
        if not 0x2000 <= a < WINDOW[0]:
            raise CaseError(f"regs の ${a:04X} はレジスターでない")
        m.wr(a, v, m.cyc)
    for a, v in c.get("vram", {}).items():
        if num(a) + len(as_bytes(v)) > 0x4000:
            raise CaseError(f"vram の ${num(a):04X} からの並びが $3FFF を越える")
        for i, b in enumerate(as_bytes(v)):
            e = num(a) + i & 0x3FFF
            if e < 0x2000:
                m.chr[e] = b
            elif e < 0x3F00:
                m.ciram[m.nt(e)] = b
            else:
                m.pal[m.pal_index(e)] = b & 63
    for a, v in c.get("oam", {}).items():
        b = as_bytes(v)
        if num(a) + len(b) > 256:
            raise CaseError(f"oam の ${num(a):02X} からの並びが 256 バイトを越える")
        m.oam[num(a):num(a) + len(b)] = b
    args = as_bytes(c.get("args", []))
    if "before" in c:
        parts.append(("before", BEFORE, len(tiny(c["before"], BEFORE))))
    if via == "jsr" or args:
        parts.append(("JSR と引数", org, 3 + len(args)))
    check_window(parts)
    if "before" in c:                                 # 途中の状態は、いつも本物で作る
        m.change_rom(base or rom)
        run_before(m, c)
        m.change_rom(rom)
    for when, act, *v in (d or {}).get("swap", []):
        if act not in ("eject", "insert", "harm"):
            raise CaseError(f"swap の {act} は無い")
        what = {"eject": lambda q: q.eject(), "insert": lambda q, v=v: q.insert(num(v[0])),
                "harm": lambda q, v=v: hurt_later(q, v)}[act]
        m.at(m.cyc + num(when), what)
    for when, state in c.get("pads_at", []):
        m.at(m.cyc + num(when), lambda q, s=state: q.pads.update({k: num(v) for k, v in s.items()}))
    m.log.clear()
    m.reads.clear()
    m.irq_count = m.nmi_count = m.unhurt = 0
    m.watch()
    if via == "reset":
        m.reset()
        return m, org
    for k, start in (("A", 0), ("X", 0), ("Y", 0), ("S", 0xF0)):
        if c.get(k.lower()) != "keep":
            setattr(m, k, num(c.get(k.lower(), start)))
    if c.get("p") != "keep":
        m.set_p(num(c.get("p", 4)))
    m.attn, m.idl = 1, -1
    m.watch()                                         # ここから積んだ所だけを、処理が使ったスタックと見る
    if via == "jsr" or args:
        put(m, org, bytes((0x20, entry & 255, entry >> 8)) + args, "JSR と引数")
    if via in ("jsr", "jmp"):
        if via == "jsr":                              # JSR と同じく、JSR の最後のバイトの番地を積む
            m.push(org + 2 >> 8)
            m.push(org + 2 & 255)
        m.pc = num(c["entry"])
    else:                                             # 割り込み。org で実行中だった事にする
        m.pc = org
        m.interrupt(0xFFFA if via == "nmi" else 0xFFFE)
    return m, org


def pushed_exactly(rom, c, base=None):
    """試験 c を 1 命令ずつ動かし直し、積む命令と割り込みが本当に書いたスタックの位置（0〜255）の集まりを返す。

    遅い（まとめて動かす時の数倍）ので、ふつうの記録（Probe の low）だけでは決まらない違いがある時だけ使う。
    """
    m, _ = setup(rom, c, base)

    def hook(m):
        """命令を動かす直前に呼ばれる。積む命令なら、これから書く位置を覚える。"""
        op = m.m[m.pc & 0x7FF if m.pc < 0x2000 else m.pc]
        for i in range(PUSHES.get(OPS[op][0], 0) if op in OPS else 0):
            m.pushed.add(m.S - i & 255)
    try:
        m.run(m.cyc + num(c.get("max_cycles", 3_000_000)), allow=allowed(c), trace=hook)
    except (BadOpcode, Endless):
        pass
    return m.pushed


def run_one(rom, c, base=None):
    """試験 c を 1 つの ROM で動かし、比べるための結果をまとめて返す。base は前の手順を動かす ROM（setup と同じ）。"""
    m, org = setup(rom, c, base)
    fresh = [bytes(t) for t in m.disk.tracks] if m.disk else []   # 処理が書いた所を見分けるための、始める前の並び
    page = bytes(m.m[0x100:0x200])                    # 始める前のスタックのページ
    start, limit = m.cyc, m.cyc + num(c.get("max_cycles", 3_000_000))
    allow, fail = allowed(c), ""                      # fail：終わりまで行けなかった時の種類
    try:
        why = m.run(limit, allow=allow)
    except BadOpcode as e:
        fail = "bad"
        why = f"命令の誤り（{e}）" if m.pc < 0xE000 else f"命令の誤り（${m.pc:04X}）"
    except Endless:
        why = "limit"
    r = dict(cycles=m.cyc - start, ret=None, pc=m.pc)
    if why == "outside" and org <= m.pc < org + 0x100 and c.get("via", "jsr") != "reset":
        r["end"], r["ret"] = "戻った", m.pc - org - (3 if c.get("via", "jsr") == "jsr" else 0)
    elif why == "outside":
        r["end"] = f"外へ飛んだ ${m.pc:04X}"
    elif why == "limit":
        fail = "limit"
        r["end"] = "戻って来ない"                          # 止まった番地は ROM ごとに違うので、end には入れない
    else:
        r["end"] = why
    # pushed は、要る時だけ呼ぶ重い調べ。名前の無い関数だと別のプロセスへ渡せず、test_tools.py の break が止まるので partial にする
    r.update(a=m.A, x=m.X, y=m.Y, s=m.S, flags=m.p() & 0xCF, ram=bytes(m.m[:0x800]) + bytes(0x5800) + bytes(m.m[0x6000:0xE000]),
             chr=bytes(m.chr), ciram=bytes(m.ciram), pal=bytes(m.pal), oam=bytes(m.oam),
             ppu=dict(v=m.vaddr, t=m.taddr, w=m.w, fine=m.finex, ctrl=m.ppuctrl, mask=m.ppumask),
             log=[(a, v) for _, a, v in m.log], irq=m.irq_count, nmi=m.nmi_count, frame=m.frame, disk=None,
             log_at=[t - start for t, _, _ in m.log], reads=dict(m.reads), fail=fail, drive="block" if m.block else "real",
             state={k: copy.copy(getattr(m, k, None)) for k in STATE}, timing={k: getattr(m, k, None) for k in TIMING},
             page=page, low=m.low, jumped=m.jumped, pushed=partial(pushed_exactly, rom, c, base),
             tracks=[bytes(t) for t in m.disk.tracks] if m.disk else [], fresh=fresh)
    if m.disk:                                        # BIOS が書いた面だけの、ファイルの一覧
        r["disk"] = [dict(m.disk.files(i), side=i) for i in range(len(m.disk.tracks)) if m.disk.dirty[i]]
    return r


def split_track(track, fresh):
    """面の生の並びを、比べるための部品に分ける。fresh は、処理を始める前の同じ面の並び。

    返す物：(ブロックの一覧 [(印, 中身, CRC の 2 バイト), …]、ブロックの前の空白の長さの一覧、最後のブロックの終わりの位置、
    その後ろに処理が書いた、0 でないバイトの始めから終わりまで)
    後ろの部分は、前から残っていた物（書きかけの所で切れた古いファイルなど）と、処理が書いた物を分けて見る。
    """
    blocks, gaps, end = [], [], 0
    for b in decode_side(track):
        pos, stop = b["pos"], b["pos"] + len(b["data"])
        blocks.append((track[pos - 1], b["data"], track[stop:stop + 2]))
        gaps.append(pos - 1 - end)                    # 印の 1 バイトの手前まで
        end = stop + 2
    old = fresh if len(fresh) == len(track) else bytes(len(track))   # 途中で長さを変える壊し方をした時は、全部を書いた物と見る
    wrote = [i for i in range(end, len(track)) if track[i] and track[i] != old[i]]
    return blocks, gaps, end, track[wrote[0]:wrote[-1] + 1] if wrote else b""


# ---------------------------------------------------------------- 比べる

def ranges(a, b, skip=()):
    """2 つのバイト列の違う所を、続いた範囲 [(始め, 終わり), …] にまとめる。skip の範囲は飛ばす。"""
    if a == b:
        return []
    out = []
    for i, (p, q) in enumerate(itertools.zip_longest(a, b)):   # 長さが違う時は、余った所も違いにする
        if p != q and not any(lo <= i <= hi for lo, hi in skip):
            if out and out[-1][1] == i - 1:
                out[-1][1] = i
            else:
                out.append([i, i])
    return out


def flag_text(v):
    """フラグを「NvdiZc」のように書く（大文字＝1）。"""
    return "".join(n if v & b else n.lower() for n, b in (("N", 128), ("V", 64), ("D", 8), ("I", 4), ("Z", 2), ("C", 1)))


def log_text(e):
    """書き込みの 1 つを文字にする。$2007 の値は、ROM の絵の中身かもしれないので出さない。"""
    return "（無し）" if e is None else f"${e[0]:04X}" + ("" if e[0] == 0x2007 else f"={e[1]:02X}")


def values_text(a, b):
    """状態の組 a と b の違う所を文字にする。同じなら空。中身かもしれない値（HIDDEN）は、名前だけにする。"""
    return "、".join(k + ("" if k in HIDDEN else f" {a[k]}/{b[k]}") for k in a if a[k] != b[k])


def undecided(a, b, c, diff):
    """両方とも処理の終わりまで行っていない時に、その理由を返す（「同じ」と言えないため）。判定できるなら空。"""
    if a["state"]["unhurt"]:                          # 本物でも壊せないのは、試験の書き方の間違い
        return "swap の harm で壊すブロックが、その時刻のディスクに無い"
    if not a["fail"] and not b["fail"] or a["fail"] != b["fail"] and diff:
        return ""                                     # 片方だけなら、ふつうの違い（end）として出る
    if a["fail"] == b["fail"] == "limit":
        if str(c.get("aim", {}).get("end", "")).startswith("戻って来ない"):
            return ""                                 # 待ち続ける事を試すと、はっきり書いてある試験
        return "両方とも打ち切りまで戻って来ない（max_cycles を増やす。待ち続ける試験なら aim の end に「戻って来ない」と書く）"
    return f"終わりまで行かない：{a['end']}（pc ${a['pc']:04X}）/ {b['end']}（pc ${b['pc']:04X}）"


def compare(a, b, c, tol=None, log_tol=None):
    """2 つの結果を比べ、（違いの {項目: 説明}、参考の {項目: 説明}）を返す。a が本物、b が自作。

    tol・log_tol は、かかったサイクル・書き込みの時刻の許す差。None なら試験の cycle_tol・log_tol を使う。
    両方とも終わりまで行かなかった時は違いが出ない事があるので、合否は undecided と合わせて決める。
    """
    tol, log_tol = (num(c[k]) if v is None and k in c else v for v, k in ((tol, "cycle_tol"), (log_tol, "log_tol")))
    diff, note = {}, {}
    ignore = c.get("ignore", [])
    skip = [tuple(num(x) for x in i[4:].split("-")) for i in ignore if i.startswith("ram:")]
    mask = 0xCF
    for i in ignore:
        if i.startswith("flags:"):
            for f in i[6:]:                           # 同じ文字が 2 回あっても、そのフラグだけを外す
                mask &= ~dict(N=128, V=64, D=8, I=4, Z=2, C=1)[f]
    if a["end"] != b["end"]:
        diff["end"] = f"{a['end']}（pc ${a['pc']:04X}）/ {b['end']}（pc ${b['pc']:04X}）"
    if a["ret"] != b["ret"]:
        diff["ret"] = f"{a['ret']} / {b['ret']}"
    for k in "axys":
        if a[k] != b[k]:
            diff[k] = f"{a[k]:02X} / {b[k]:02X}"
    if (a["flags"] ^ b["flags"]) & mask:
        diff["flags"] = f"{flag_text(a['flags'])} / {flag_text(b['flags'])}"
    low = min(a["s"], b["s"])                         # 使い終わったスタック（S より下）は、参考だけにする
    old = [i for i in range(4, low + 1) if a["ram"][0x100 + i] != b["ram"][0x100 + i]]   # $0100〜$0103 は BIOS の設定なので、必ず比べる
    deep = min(a["low"], b["low"])                    # どちらかが積んだ、いちばん下の位置の 1 つ下
    vague = [i for i in old if i <= deep or a["jumped"] or b["jumped"]]   # 積んだとは限らない所。1 命令ずつ調べ直して決める
    if vague:
        used = set()
        for r in (a, b):                              # 遅いので、そこを書き換えた方の ROM だけを調べ直す
            if any(i not in used and r["ram"][0x100 + i] != r["page"][i] for i in vague):
                used |= r["pushed"]()
        old = [i for i in old if i not in vague or i in used]
    if old:
        note["stack"] = f"{len(old)} バイト違う"
    got = ranges(a["ram"], b["ram"], skip + [(0x100 + i, 0x100 + i) for i in old])
    if got:
        text = []
        for p, q in got[:12]:
            va, vb = a["ram"][p:q + 1], b["ram"][p:q + 1]
            text.append(f"${p:04X}" + (f"-${q:04X}" if q > p else "") + f" {va[:4].hex()}/{vb[:4].hex()}"
                        + ("…" if q - p > 3 else ""))
        more = f" ほか {len(got) - 12} か所" if len(got) > 12 else ""
        diff["ram"] = f"{sum(q - p + 1 for p, q in got)} バイト：" + "、".join(text) + more
    for k, base in (("chr", 0), ("ciram", 0x2000), ("pal", 0x3F00), ("oam", 0)):
        got = ranges(a[k], b[k])
        if got:
            diff[k] = f"{sum(q - p + 1 for p, q in got)} バイト：" + "、".join(
                f"${base + p:04X}-${base + q:04X}" for p, q in got[:8]) + ("…" if len(got) > 8 else "")
    bad = [f"{k} {a['ppu'][k]:X}/{b['ppu'][k]:X}" for k in a["ppu"] if a["ppu"][k] != b["ppu"][k]]
    if bad:
        diff["ppu"] = "、".join(bad)
    la, lb = a["log"], b["log"]
    i = next((i for i, (p, q) in enumerate(zip(la, lb)) if p != q), min(len(la), len(lb)))   # 同じ書き込みが続く個数
    if la != lb:
        diff["log"] = (f"{len(la)} / {len(lb)} 個。初めの違いは {i + 1} 個目：{log_text(la[i] if i < len(la) else None)}"
                       f" / {log_text(lb[i] if i < len(lb) else None)}")
    late = [(abs(q - p), -n, q - p) for n, (p, q) in enumerate(zip(a["log_at"][:i], b["log_at"][:i])) if p != q]
    if late:                                          # 同じ書き込みどうしの、時刻のずれ。いちばん大きい物を出す
        far, n, step = max(late)
        text = f"{i} 個のうち {len(late)} 個がずれる。最大は {1 - n} 個目（{log_text(la[-n])}）の {step:+d} サイクル"
        (diff if log_tol is not None and far > log_tol else note)["log_time"] = text
    for k in ("irq", "nmi"):
        if a[k] != b[k]:
            diff[k] = f"{a[k]} / {b[k]} 回"
    text = values_text(a["state"], b["state"])
    if text:
        diff["state"] = text
    text = values_text(a["timing"], b["timing"])
    if text:
        note["timing"] = text
    if a["reads"] != b["reads"]:
        note["reads"] = "、".join(f"${k:04X} {a['reads'].get(k, 0)}/{b['reads'].get(k, 0)} 回" for k in sorted({*a["reads"], *b["reads"]})
                                 if a["reads"].get(k) != b["reads"].get(k))
    where, gaps = disk_where(a, b)
    if where:
        diff["disk"] = f"{disk_text(a['disk'])} / {disk_text(b['disk'])}（{'、'.join(where[:6])}{'…' if len(where) > 6 else ''}）"
    if gaps:
        note["gaps"] = "、".join(gaps[:6]) + ("…" if len(gaps) > 6 else "")
    if a["cycles"] != b["cycles"]:                    # 乱数で何回も流すと、表の「下〜上」には出ない事があるので、参考にも出す
        over = tol is not None and abs(a["cycles"] - b["cycles"]) > tol
        (diff if over else note)["cycles"] = f"{a['cycles']} / {b['cycles']}"
    for key in c.get("strict", []):                   # 試験で「数える」と決めた参考の項目を、違いへ移す
        if key in note:
            diff[key] = note.pop(key)
    for key in list(diff):
        if key in ignore:
            note[key] = diff.pop(key)
    return diff, note


def disk_where(a, b):
    """2 つの結果の、ディスクの全部の面の生の並びを比べ、（違いの一覧、参考の一覧）を返す。位置と個数だけで、中身は出さない。

    参考にするのは、書き始め・書き終わりの時刻が少しずれただけで変わる物（空白の長さと、後ろを 0 で消した長さ）だけ。
    """
    out, gaps = [], []
    wrote = ["・".join(str(s["side"]) for s in r["disk"] or []) or "無し" for r in (a, b)]
    if wrote[0] != wrote[1]:
        out.append(f"書いた面 {wrote[0]}/{wrote[1]}")
    for side, (p, q) in enumerate(zip(a["tracks"], b["tracks"])):
        if p == q or wrote == ["無し", "無し"]:       # どちらも書いていない時の違いは、swap の harm の前に終わったかどうかだけ
            continue
        (ba, ga, ea, ta), (bb, gb, eb, tb) = (split_track(r["tracks"][side], r["fresh"][side]) for r in (a, b))
        found = len(out) + len(gaps)
        for n, (x, y) in enumerate(itertools.zip_longest(ba, bb)):
            what = []
            if not x or not y:
                what = ["有る・無い"]
            elif len(x[1]) != len(y[1]):
                what = [f"大きさ {len(x[1])}/{len(y[1])}"]
            elif x != y:
                bad = ranges(x[1], y[1])
                what = [f"中身（{bad[0][0]} バイト目から {sum(v - u + 1 for u, v in bad)} バイト）"] if bad else []
                what += [name for name, k in (("印", 0), ("CRC", 2)) if x[k] != y[k]]
            if what:
                out.append(f"面 {side} ブロック {n} の" + "と".join(what))
        for n, (x, y) in enumerate(zip(ga, gb)):
            if x != y:
                gaps.append(f"面 {side} ブロック {n} の前 {x}/{y} バイト")
        if ta != tb:                                  # ブロックとして読めない物を書いた。書いた中身が違う
            out.append(f"面 {side} の最後のブロックの後ろに書いた物 {len(ta)}/{len(tb)} バイト")
        end = max(ea, eb)
        rest = ranges(p[end:], q[end:])
        if rest and ta == tb:
            gaps.append(f"面 {side} の {end + rest[0][0]} バイト目から後ろの残り {sum(v - u + 1 for u, v in rest)} バイト")
        if len(out) + len(gaps) == found:             # 上のどれにも当たらない違いも、必ず知らせる
            out.append(f"面 {side} の並び")
    return out, gaps


def missed(r, aim):
    """本物の結果 r が、試験の狙い aim のとおりかを見る。違えば、その説明を返す。合っていれば空の文字。"""
    got = {**{k: r[k] for k in "axy"}, "ret": r["ret"], "count": r["disk"][0]["count"] if r["disk"] else None}
    bad = []
    for k, want in aim.items():
        if k == "end":
            if not r["end"].startswith(want):
                bad.append(f"終わり方 {r['end']}（狙いは {want}）")
        elif got[k] != num(want):
            bad.append(f"{k} {'無し' if got[k] is None else format(got[k], '02X')}（狙いは {num(want):02X}）")
    return "、".join(bad)


def disk_text(d):
    """書き換わった面の、ファイルの数と、CRC の合わないファイルの数。"""
    return "、".join(f"{s['count']} 個（CRC 違い {sum(not f['crc_ok'] for f in s['files'])}）" for s in d or []) or "書き換え無し"


# ---------------------------------------------------------------- まとめて流す

def read_rom(path):
    """BIOS を読む。8192 バイトちょうどでなければ ValueError（違うファイルの一部だけを試すのを防ぐ）。"""
    data = Path(path).read_bytes()
    if len(data) != 8192:
        raise ValueError(f"{path} は {len(data)} バイト。BIOS は 8192 バイトでなければならない")
    return data


def job(arg):
    """1 つの入力を両方の ROM で動かして比べる（別のプロセスで動く）。"""
    real, mine, c = arg
    roms = [read_rom(p) for p in (real, mine)]
    try:
        a, b = run_one(roms[0], c, roms[0]), run_one(roms[1], c, roms[0])
    except ValueError as e:                           # 試験の書き方の間違い（本物で途中の状態が作れない時も）
        r = dict(end="動かせない", pc=0, ret=None, a=0, x=0, y=0, s=0, flags=0, cycles=0, irq=0, nmi=0, frame=0, drive="")
        return dict(name=c["name"], same=False, unsure=str(e), diff={}, note={}, missed="", real=r, mine=r, case=c)
    diff, note = compare(a, b, c)
    unsure = undecided(a, b, c, diff)
    brief = lambda r: {k: r[k] for k in ("end", "pc", "ret", "a", "x", "y", "s", "flags", "cycles", "irq", "nmi", "frame", "drive")}
    return dict(name=c["name"], same=not diff and not unsure, unsure=unsure, diff=diff, note=note, missed=missed(a, c.get("aim", {})),
                real=brief(a), mine=brief(b), case=c)


def width(s):
    """画面での文字の幅（全角は 2）。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WFA" else 1 for ch in s)


def table(rows):
    """表を、桁をそろえた文字にする。1 行目は見出し。"""
    w = [max(width(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(x + " " * (w[i] - width(x)) for i, x in enumerate(r)).rstrip() for r in rows)


def report(results, show=3):
    """名前ごとにまとめた表と、違いの例（名前ごとに show 件まで）の文字を返す。"""
    groups = {}
    for r in results:
        groups.setdefault(r["name"], []).append(r)
    rows, detail = [["試験", "回数", "同じ", "違う項目（回数）", "サイクル 本物", "自作"]], []
    for name, rs in groups.items():
        count = {}
        for r in rs:
            for k in ["判定不能"] if r["unsure"] else r["diff"]:
                count[k] = count.get(k, 0) + 1
        span = lambda who: (lambda v: f"{min(v)}" if min(v) == max(v) else f"{min(v)}〜{max(v)}")([r[who]["cycles"] for r in rs])
        rows.append([name, str(len(rs)), str(sum(r["same"] for r in rs)),
                     "、".join(f"{k}({n})" for k, n in count.items()) or "－", span("real"), span("mine")])
        for r in [r for r in rs if not r["same"]][:show]:
            c = r["case"]
            detail.append(f"[{name}] 種 {c['seed']}　入力 A={num(c.get('a', 0)):02X} X={num(c.get('x', 0)):02X} "
                          f"Y={num(c.get('y', 0)):02X}　終わり方：{r['real']['end']} / {r['mine']['end']}")
            detail += [f"    判定不能: {r['unsure']}"] if r["unsure"] else []
            detail += [f"    {k}: {v}" for k, v in r["diff"].items()] + [f"    （参考）{k} {NOTES.get(k, '')}: {v}" for k, v in r["note"].items()]
    for r in results:
        if r["missed"]:
            detail.append(f"[{r['name']}] 種 {r['case']['seed']}　狙い外れ：本物の {r['missed']}")
    # 参考の項目は、同じと判定した試験にもあるので、項目ごとに試験の名前をまとめて出す
    hints = []
    for k in NOTES:
        names = [r["name"] for r in results if k in r["note"]]
        kinds = list(dict.fromkeys(names))
        if names:
            hints.append(f"    {k} {NOTES[k]}：{len(names)} 回（{'、'.join(kinds[:4])}{f' ほか {len(kinds) - 4} 種' if len(kinds) > 4 else ''}）")
    return (table(rows) + ("\n\n違いの例（本物 / 自作）\n" + "\n".join(detail) if detail else "")
            + ("\n\n参考の違い（合否には入れていない。入れるには --strict 項目）\n" + "\n".join(hints) if hints else ""))


def load_cases(path):
    """試験の一覧を読み、defaults を足す。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    base = data.get("defaults", {})
    return [x for c in data["cases"] for x in expand(merge(base, c))]


def run_cases(real, mine, cases, fuzz=1, seed=1, jobs=1, tol=None, log_tol=None):
    """試験を fuzz 回ずつ（1 回ごとに種を変えて）流し、結果の一覧を返す。ほかの道具からも呼べる。"""
    if fuzz < 1:
        raise ValueError("回数（fuzz）は 1 以上")
    for p in (real, mine):                            # 始める前に、大きさを確かめる
        read_rom(p)
    # 許す差は試験の中に入れておく。結果の JSON にも残り、やり直し（--replay）が同じ条件になる
    limits = {k: v for k, v in (("cycle_tol", tol), ("log_tol", log_tol)) if v is not None}
    work = []
    for c in cases:
        for i in range(fuzz):                         # 試験に種が書いてある時も、そこから 1 つずつ進める
            n = c.get("seed", seed) + i
            work.append((str(real), str(mine), {**resolve(c, n), **limits, "seed": n}))
    if jobs <= 1 or len(work) < 4:
        return [job(w) for w in work]
    with ProcessPoolExecutor(min(jobs, 10)) as ex:
        return list(ex.map(job, work, chunksize=max(1, len(work) // (jobs * 8))))


def main():
    """コマンドの引数を読み、試験を流して、表を画面に、全部の結果を JSON に出す。"""
    ap = argparse.ArgumentParser(description="本物と自作の BIOS の処理を 1 つずつ比べる")
    ap.add_argument("real", help="本物の BIOS（読むだけ）")
    ap.add_argument("mine", help="自作の BIOS")
    ap.add_argument("cases", nargs="?", help="試験の一覧（JSON）")
    ap.add_argument("--entry", help="一覧の代わりに、この番地（16 進）だけを試す")
    for k in ("a", "x", "y", "p", "s", "args"):
        ap.add_argument("--" + k, help="--entry の時の値（16 進。* で乱数）")
    ap.add_argument("--ram", action="append", default=[], metavar="番地=並び", help="--entry の時の RAM（何度でも）")
    ap.add_argument("--disk", help="--entry の時のディスク（.fds か .zip）")
    ap.add_argument("--drive", choices=("real", "block"), help="ドライブの形（一覧の指定より優先）")
    ap.add_argument("--only", help="名前にこの文字を含む試験だけ（, で区切って幾つでも）")
    ap.add_argument("--fuzz", type=int, default=1, help="1 つの試験を、種を変えて何回流すか")
    ap.add_argument("--seed", type=int, default=1, help="初めの種")
    ap.add_argument("--jobs", type=int, default=4, help="同時に動かす数（10 まで）")
    ap.add_argument("--cycle-tol", type=int, help="サイクルの差がこれを超えたら違いに数える")
    ap.add_argument("--log-tol", type=int, help="レジスターへの書き込みの時刻の差がこれを超えたら違いに数える")
    ap.add_argument("--strict", help=f"参考の項目のうち、違いに数える物（{'・'.join(NOTES)}。, で区切って幾つでも）")
    ap.add_argument("--show", type=int, default=3, help="違いの例を、試験ごとに何件まで出すか")
    ap.add_argument("--out", help="結果の JSON を書くファイル")
    ap.add_argument("--replay", action="store_true", help="cases に前の結果を渡し、違った入力だけをやり直す")
    o = ap.parse_args()
    if o.fuzz < 1:
        ap.error("--fuzz は 1 以上")
    try:
        prints = [f"{zlib.crc32(read_rom(p)):08x}" for p in (o.real, o.mine)]   # どの ROM で試したかの指紋
    except (OSError, ValueError) as e:
        ap.error(str(e))
    if o.out:                                         # 書く時になって失敗したり、入力を消したりしないように、先に見る
        if any(p and os.path.exists(p) and os.path.exists(o.out) and os.path.samefile(p, o.out)
               for p in (o.real, o.mine, o.cases, o.disk)):
            ap.error("--out が入力のファイルと同じ")
        if not Path(o.out).absolute().parent.is_dir():
            ap.error("--out のフォルダが無い")
    if o.replay:
        if not o.cases:
            ap.error("--replay には前の結果の JSON が要ります")
        last = json.loads(Path(o.cases).read_text(encoding="utf-8"))
        cases = [r["case"] for r in last["results"] if not r["same"] or r.get("missed")]
        if last.get("prints", prints)[0] != prints[0]:
            print("注意：本物の ROM が、前の結果の時と違う")
        if not cases:
            print("前の結果に、やり直す物が無い（全部同じだった）")
            return 0
    elif o.entry:
        c = dict(name="$" + o.entry.upper().strip("$"), entry=o.entry)
        c.update({k: getattr(o, k) for k in ("a", "x", "y", "p", "s", "args") if getattr(o, k) is not None})
        c["ram"] = dict(r.split("=", 1) for r in o.ram)
        if o.disk:
            c.update(disk={"path": o.disk}, max_cycles=60_000_000)
        cases = [c]
    elif o.cases:
        cases = load_cases(o.cases)
    else:
        ap.error("試験の一覧か --entry が要ります")
    if o.only:
        words = [w for w in o.only.split(",") if w]
        none = [w for w in words if not any(w in c["name"] for c in cases)]
        if none:                                      # 名前の打ち間違いで、試したつもりになるのを防ぐ
            ap.error(f"名前に「{'」「'.join(none)}」を含む試験が無い")
        cases = [c for c in cases if any(w in c["name"] for w in words)]
    if o.drive:                                       # 2 つの形で流す試験は、同じ物が 2 回になるので 1 つにする
        tag, was, cases = "〔block〕", cases, []
        for c in was:
            c = {**c, "drive": o.drive, "name": c["name"].replace(tag, "") + (tag if o.drive == "block" else "")}
            cases += [c] if c not in cases else []
    if o.strict:
        extra = o.strict.split(",")
        if set(extra) - set(NOTES):
            ap.error(f"--strict に書けるのは {'・'.join(NOTES)} だけ")
        cases = [{**c, "strict": sorted({*c.get("strict", []), *extra})} for c in cases]
    if not cases:
        ap.error("試験が 1 つも無い")
    results = run_cases(o.real, o.mine, cases, 1 if o.replay else o.fuzz, o.seed, o.jobs, o.cycle_tol, o.log_tol)
    print(report(results, o.show))
    unsure = sum(bool(r["unsure"]) for r in results)
    bad = sum(not r["same"] for r in results) - unsure
    off = sum(bool(r["missed"]) for r in results)
    print(f"\n合計 {len(results)} 回：同じ {len(results) - bad - unsure}、違う {bad}" + (f"、判定不能 {unsure}" if unsure else "") + (f"、狙い外れ {off}" if off else ""))
    if o.out:
        Path(o.out).write_text(json.dumps(dict(real=Path(o.real).parent.name, mine=Path(o.mine).parent.name,
                                               prints=prints, total=len(results), different=bad, undecided=unsure, results=results),
                                          ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if bad or unsure or off else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")      # Windows の画面でも、日本語がそのまま出るように
    sys.exit(main())
