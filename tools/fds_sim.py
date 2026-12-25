"""ディスクシステムの BIOS を試すための、画面も音も出さない小さなエミュレーター（Python の標準の部品だけで動く）。

何のためか
    本物と自作の BIOS に同じ入力を与えて結果を比べる difftest.py と、起動の試験の土台。
    ゲームを遊ぶための物ではない（画面の絵・音・スプライト 0 番の当たりは作らない）。

中に入っている物（上から順）
    1. ディスクの画像（.fds）の読み書き … load_fds / Disk / decode_side
    2. 6502（2A03）の命令の表と、命令を Python の関数へ直す部分 … OPS / _Compiler
    3. 機械そのもの（CPU・PPU・コントローラー・ディスクドライブ・割り込み） … Machine

速くする工夫
    1 命令ずつ「読む→分ける→動かす」をすると Python では遅い。そこで、BIOS の ROM（中身が変わらない）は、
    分岐から分岐までのひとまとまりを Python の関数に直して使い回す。RAM の中のプログラムは書き換わる事が
    あるので、1 命令ずつ、番地とバイトの組を鍵にして使い回す。どちらも、次の出来事（画面の切れ目・ディスクの
    1 バイト・タイマー）をまたぎそうな時は 1 命令ずつに落とすので、割り込みの時刻は命令の単位で正しい。

数の出どころ
    特に断りが無い数は NESdev Wiki（CPU・PPU frame timing・PPU registers・Family Computer Disk System・
    FDS disk format・FDS file format・Family BASIC Keyboard）の公開の説明から。「見積もり」と書いた数は、
    説明に無いのでこちらで決めた値（Machine の引数で変えられる）。

ROM・ディスクの中身は、この道具からは書き出さない。
"""
import re
import zipfile
import zlib
from pathlib import Path

SIDE = 65500          # .fds の画像の、片面の大きさ（FDS file format）
MASTER = 12           # CPU の 1 サイクルは、大元の時計で 12 個分
BYTE_MASTER = 1792    # ディスクの 1 バイトは、大元の時計で 1792 個分（CPU で約 149.33 サイクル）
LEAD_GAP = 28300 // 8  # ディスクの先頭の空白（ふつう 28300 ビット）をバイトで数えた値
BLOCK_GAP = 976 // 8   # ブロックの間の空白（ふつう 976 ビット）をバイトで数えた値
MARK = 0x80           # 空白の終わりの印（1 のビット 1 個。下のビットから流れるので $80）
TAIL_GAP = 4000       # 見積もり：最後のブロックの後ろに残す空き（バイト）。ファイルを足す試験のため
MIN_TRACK = 74000     # 見積もり：片面を端まで流した時のバイト数の下限


# ---------------------------------------------------------------- 1. ディスク

def _crc_table():
    """CRC-16/KERMIT（右送り、式 $8408）を 1 バイトずつ計算するための 256 個の表を作る。"""
    out = []
    for n in range(256):
        for _ in range(8):                       # 1 ビットずつ、こぼれた 1 があれば式を重ねる
            n = (n >> 1) ^ 0x8408 if n & 1 else n >> 1
        out.append(n)
    return out


CRC_TABLE = _crc_table()


def crc16(data, crc=0):
    """data（バイトの並び）の CRC を返す。crc は続きから計算する時の途中の値。"""
    for b in data:
        crc = (crc >> 8) ^ CRC_TABLE[(crc ^ b) & 0xFF]
    return crc


def load_fds(path, loose=False):
    """.fds か、.fds を 1 つ含む .zip を読み、（見出しの 16 バイト、[片面 65500 バイト, …]）を返す。

    見出し（"FDS" と $1A で始まる 16 バイト）は無い画像もあるので、あれば外す。元のファイルは変えない。
    途中で切れた画像や、見出しの面数が合わない画像を、気付かずに正しいディスクとして試さないように ValueError で
    止める。わざと読みたい時は loose=True（足りない所は 0 で埋める。ZIP は初めの .fds を使う）。
    """
    path = Path(path)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".fds")]
            if not names or len(names) > 1 and not loose:
                raise ValueError(f"{path.name}：中に .fds が {len(names)} 個ある（1 個でなければならない）")
            data = z.read(names[0])
    else:
        data = path.read_bytes()
    head = b""
    if data[:4] == b"FDS\x1a":
        head, data = data[:16], data[16:]
    if not loose:
        if not data or len(data) % SIDE:
            raise ValueError(f"{path.name}：大きさ {len(data)} が、片面 {SIDE} バイトの倍数でない")
        if head and head[4] != len(data) // SIDE:     # 見出しの 5 バイト目が面の数（FDS file format）
            raise ValueError(f"{path.name}：見出しの面数 {head[4]} と、中身の {len(data) // SIDE} 面が合わない")
    # 端数は 0 で埋めて、必ず片面の大きさにそろえる
    sides = [data[i:i + SIDE].ljust(SIDE, b"\0") for i in range(0, len(data), SIDE)]
    return head, sides


def split_blocks(side):
    """片面の画像（65500 バイト）を、先頭から [ブロックのバイト列, …] と、残りの開始位置に分ける。

    並びは 1（ディスク情報 56 バイト）、2（ファイル数 2 バイト）、その後 3（見出し 16 バイト）と
    4（中身。大きさは直前の見出しの $0D〜$0E）の繰り返し。種類の番号が合わない所で止める。
    ファイル数より後ろの、隠れたファイルも読む（書き換えの試験で要る）。
    """
    blocks, pos, size = [], 0, 0
    while pos < len(side):
        kind = side[pos]
        if len(blocks) == 0:
            want, length = 1, 56
        elif len(blocks) == 1:
            want, length = 2, 2
        elif len(blocks) % 2 == 0:
            want, length = 3, 16
        else:
            want, length = 4, 1 + size
        if kind != want or pos + length > len(side):
            break
        block = bytes(side[pos:pos + length])
        if kind == 3:
            size = block[13] | block[14] << 8        # 次の中身のブロックの大きさ
        blocks.append(block)
        pos += length
    return blocks, pos


def make_side(files, ident=b"\1TST \0\0\0\0\0", boot=0x0F, count=None):
    """自分で作ったファイルから、片面の画像（65500 バイト）を作る。ゲームのデータを使わない試験のため。

    files  [{"id": 番号, "name": 8 文字まで, "addr": 置く番地, "type": 0 PRG／1 CHR／2 画面の表, "data": バイト列}, …]
    ident  ディスク情報の $0F〜$18 の 10 バイト（メーカー・名前・種類・版・面・枚数など。DiskID と比べられる所）
    boot   起動の時に読むファイルの番号の上限    count  2 番のブロックに書くファイル数（既定は files の数）
    ident の長さが違う時と、片面に収まらない時は ValueError。
    """
    if len(ident) != 10:
        raise ValueError(f"ident は 10 バイトでなければならない（{len(ident)} バイト）")
    info = bytearray(56)                              # 分からない所は 0 のまま。文字列は公開の形式の決まり
    info[0], info[1:15], info[15:25], info[25] = 1, b"*NINTENDO-HVC*", ident, boot
    out = bytes(info) + bytes((2, len(files) if count is None else count))
    for i, f in enumerate(files):
        d = bytes(f["data"])
        out += bytes((3, i, f["id"])) + f["name"].encode("ascii").ljust(8)[:8]
        out += bytes((f["addr"] & 255, f["addr"] >> 8, len(d) & 255, len(d) >> 8, f["type"], 4)) + d
    if len(out) > SIDE:
        raise ValueError(f"片面 {SIDE} バイトに収まらない（{len(out)} バイト）")
    return out.ljust(SIDE, b"\0")


def encode_side(side, lead=LEAD_GAP, gap=BLOCK_GAP):
    """片面の画像を、実際のディスクの並び（空白・印・ブロック・CRC）に直した bytearray を返す。"""
    blocks, pos = split_blocks(side)
    rest = bytes(side[pos:]).rstrip(b"\0")            # ふつうの形でない残り。あれば最後に 1 かたまりで置く
    if rest:
        blocks = blocks + [rest]
    track = bytearray()
    for i, block in enumerate(blocks):
        track += bytes(lead if i == 0 else gap)       # 空白は 0
        track.append(MARK)
        track += block
        c = crc16(block, crc16([MARK]))               # CRC には印の 1 ビットも入る
        track += bytes((c & 0xFF, c >> 8))            # 下のバイトが先
    track += bytes(max(TAIL_GAP, MIN_TRACK - len(track)))
    return track


def decode_side(track):
    """並び（encode_side の形。BIOS が書き換えた物も可）を、ブロックの一覧に読み直す。

    返す物：[{"data": ブロックのバイト列, "crc_ok": CRC が合うか, "pos": 並びの中の位置}, …]
    書き換えた所の後ろに古いデータの切れ端が残る事があるので、印が $80 でない所・種類の番号が合わない所で止める。
    """
    out, pos, size, n = [], 0, 0, len(track)
    while True:
        while pos < n and track[pos] == 0:            # 空白を飛ばす
            pos += 1
        if pos < n and track[pos] != MARK:            # 印の 1 のビットがバイトの途中にあると、後ろの区切りも全部ずれる
            return out
        pos += 1                                      # 印の 1 バイトを飛ばす
        i = len(out)
        want, length = (1, 56) if i == 0 else (2, 2) if i == 1 else (3, 16) if i % 2 == 0 else (4, 1 + size)
        if pos + length + 2 > n or track[pos] != want:
            return out
        block = bytes(track[pos:pos + length])
        got = track[pos + length] | track[pos + length + 1] << 8
        out.append({"data": block, "crc_ok": got == crc16(block, crc16([MARK])), "pos": pos})
        if want == 3:
            size = block[13] | block[14] << 8
        pos += length + 2


class Disk:
    """ドライブに入れるディスク 1 組。画像を読み、面ごとの並びを持ち、書いた結果を画像へ戻せる。"""

    _cache = {}                                       # 同じ画像を何度も試すので、直した並びを取っておく

    def __init__(self, path=None, sides=None, protect=False, lead=LEAD_GAP, gap=BLOCK_GAP, loose=False):
        """path（.fds／.zip）か sides（65500 バイトの面の一覧）のどちらかを渡す。protect は書き込み禁止。

        大きさの合わない画像・面は ValueError。loose=True なら、load_fds と同じく大目に見る。
        """
        if path is not None:                          # 時刻と大きさも鍵に入れ、書き換わったファイルは読み直す
            st = Path(path).stat()
            key = (str(path), st.st_mtime_ns, st.st_size, lead, gap, loose)
        elif not loose and any(len(s) != SIDE for s in sides):
            raise ValueError(f"面の大きさは {SIDE} バイトでなければならない")
        if path is not None and key in Disk._cache:
            self.head, self.sides, tracks = Disk._cache[key]
        else:
            self.head, self.sides = load_fds(path, loose) if path is not None else (b"", [bytes(s) for s in sides])
            tracks = [bytes(encode_side(s, lead, gap)) for s in self.sides]
            if path is not None:
                Disk._cache[key] = (self.head, self.sides, tracks)
        self.tracks = [bytearray(t) for t in tracks]
        self.dirty = [False] * len(tracks)            # BIOS が書いた面だけ True になる
        self.protect = protect

    def files(self, side):
        """面のファイルの一覧を返す。中身は出さず、大きさと指紋（CRC-32）だけにする。

        crc_ok    初めの 2 つのブロック（ディスク情報・ファイル数）が両方あって、CRC も合う
        complete  その上で、書いてある数だけのファイルが、見出しと中身の両方そろい、CRC も合う
        """
        blocks, out = decode_side(self.tracks[side]), []
        count = blocks[1]["data"][1] if len(blocks) > 1 else 0
        for i in range(2, len(blocks), 2):            # 見出しと中身の 2 つ 1 組
            h = blocks[i]["data"]
            body = blocks[i + 1] if i + 1 < len(blocks) else None
            out.append({"index": (i - 2) // 2, "hidden": (i - 2) // 2 >= count, "number": h[1], "id": h[2],
                        "name": h[3:11].decode("latin-1"), "addr": h[11] | h[12] << 8, "size": h[13] | h[14] << 8,
                        "type": h[15], "crc_ok": blocks[i]["crc_ok"] and bool(body and body["crc_ok"]),
                        "crc32": f"{zlib.crc32(body['data'][1:]):08x}" if body else None})
        ok = len(blocks) > 1 and all(b["crc_ok"] for b in blocks[:2])
        return {"count": count, "crc_ok": ok, "files": out,
                "complete": ok and len(out) >= count and all(f["crc_ok"] for f in out[:count])}

    def harm(self, side, block, what, *v):
        """面をわざと壊す（エラーの試験用）。メモリーの中の並びだけを変え、元のファイルは変えない。

        block は先頭から数えたブロックの番号（0＝ディスク情報、1＝ファイル数、2＝初めの見出し、3＝その中身…）。
          "crc"            CRC の下のバイトを裏返す。もう 1 度呼ぶと元に戻る
          "flip", 位置, 値   中の 1 バイトを値と排他的論理和にし、CRC を正しく付け直す（もう 1 度で元に戻る）
          "set", 位置, 値    中の 1 バイトを値にし、CRC を正しく付け直す
          "gap", 数         ブロックの前の空白を、この数のバイトにする
          "cut", 位置       ブロックの頭から、この数のバイトの所でディスクを終わらせる（CRC の後ろまで数えてよい）
        その番号のブロックが読めない時（番号の間違いや、BIOS が先に面を壊した時）は ValueError。
        """
        track = self.tracks[side]
        blocks = decode_side(track)
        if not 0 <= block < len(blocks):
            raise ValueError(f"面 {side} にブロック {block} が無い")
        pos, size = blocks[block]["pos"], len(blocks[block]["data"])
        if what == "crc":
            track[pos + size] ^= 0xFF
        elif what in ("flip", "set"):
            track[pos + v[0]] = track[pos + v[0]] ^ v[1] if what == "flip" else v[1]
            c = crc16(track[pos:pos + size], crc16([MARK]))
            track[pos + size:pos + size + 2] = bytes((c & 255, c >> 8))
        elif what == "gap":
            start = blocks[block - 1]["pos"] + len(blocks[block - 1]["data"]) + 2 if block else 0
            track[start:pos - 1] = bytes(v[0])
        elif what == "cut":
            del track[pos + v[0]:]
        else:
            raise ValueError(f"壊し方 {what} は無い")

    def side_image(self, side, broken_ok=False):
        """面を .fds の形（65500 バイト）に戻して返す。書いていない面は元のまま返す。

        .fds には CRC も空白も入らないので、壊れた面を戻すと、壊れた事が消えて、読めない所は 0 になる。
        気付かずに保存しないよう、ファイルがそろっていない面は ValueError。broken_ok=True なら読めた所だけで作る。
        """
        if not self.dirty[side]:
            return self.sides[side]
        if not broken_ok and not self.files(side)["complete"]:
            raise ValueError(f"面 {side} は壊れているので、.fds の形に戻せない")
        return b"".join(b["data"] for b in decode_side(self.tracks[side]))[:SIDE].ljust(SIDE, b"\0")

    def save(self, path):
        """今の中身を .fds として保存する（一時フォルダに書くための物。元の画像の場所は渡さない事）。"""
        Path(path).write_bytes(self.head + b"".join(self.side_image(i) for i in range(len(self.sides))))


# ---------------------------------------------------------------- 2. 命令

def _ops():
    """正式な 151 命令の表 {命令のバイト: (名前, 番地の指定の形, サイクル数)} を作る。

    サイクル数はページまたぎと分岐の加算を含まない基本の数。形の名前：imm（値そのもの）zp・zpx・zpy
    （ゼロページ）abs・absx・absy（16 ビット）indx＝(番地,X) indy＝(番地),Y ind＝(番地) rel（分岐）acc（A）imp（無し）
    """
    t = {}
    # 8 つの演算は、形ごとの足し算（bbb の部分）が全部同じ
    for name, base in dict(ORA=0x01, AND=0x21, EOR=0x41, ADC=0x61, STA=0x81, LDA=0xA1, CMP=0xC1, SBC=0xE1).items():
        for add, mode, cyc in ((0, "indx", 6), (4, "zp", 3), (8, "imm", 2), (12, "abs", 4), (16, "indy", 5),
                               (20, "zpx", 4), (24, "absy", 4), (28, "absx", 4)):
            if name == "STA":
                if mode == "imm":
                    continue                          # 値への書き込みは無い
                if mode in ("indy", "absy", "absx"):
                    cyc += 1                          # 書き込みは、またぎの有無に関わらずいつも 1 多い
            t[base + add] = (name, mode, cyc)
    # 読んで・変えて・書く命令
    for name, base in dict(ASL=0x06, ROL=0x26, LSR=0x46, ROR=0x66, DEC=0xC6, INC=0xE6).items():
        t[base], t[base + 8] = (name, "zp", 5), (name, "abs", 6)
        t[base + 16], t[base + 24] = (name, "zpx", 6), (name, "absx", 7)
    for name, op in dict(ASL=0x0A, ROL=0x2A, LSR=0x4A, ROR=0x6A).items():
        t[op] = (name, "acc", 2)
    for name, items in dict(
            LDX=((0xA2, "imm", 2), (0xA6, "zp", 3), (0xAE, "abs", 4), (0xB6, "zpy", 4), (0xBE, "absy", 4)),
            LDY=((0xA0, "imm", 2), (0xA4, "zp", 3), (0xAC, "abs", 4), (0xB4, "zpx", 4), (0xBC, "absx", 4)),
            STX=((0x86, "zp", 3), (0x8E, "abs", 4), (0x96, "zpy", 4)),
            STY=((0x84, "zp", 3), (0x8C, "abs", 4), (0x94, "zpx", 4)),
            CPX=((0xE0, "imm", 2), (0xE4, "zp", 3), (0xEC, "abs", 4)),
            CPY=((0xC0, "imm", 2), (0xC4, "zp", 3), (0xCC, "abs", 4)),
            BIT=((0x24, "zp", 3), (0x2C, "abs", 4)),
            JMP=((0x4C, "abs", 3), (0x6C, "ind", 5)), JSR=((0x20, "abs", 6),)).items():
        for op, mode, cyc in items:
            t[op] = (name, mode, cyc)
    for name, op in dict(BPL=0x10, BMI=0x30, BVC=0x50, BVS=0x70, BCC=0x90, BCS=0xB0, BNE=0xD0, BEQ=0xF0).items():
        t[op] = (name, "rel", 2)
    for name, op, cyc in (("BRK", 0x00, 7), ("RTI", 0x40, 6), ("RTS", 0x60, 6), ("PHP", 0x08, 3), ("PLP", 0x28, 4),
                          ("PHA", 0x48, 3), ("PLA", 0x68, 4)):
        t[op] = (name, "imp", cyc)
    for name, op in dict(DEY=0x88, TAY=0xA8, INY=0xC8, INX=0xE8, CLC=0x18, SEC=0x38, CLI=0x58, SEI=0x78, TYA=0x98,
                         CLV=0xB8, CLD=0xD8, SED=0xF8, TXA=0x8A, TXS=0x9A, TAX=0xAA, TSX=0xBA, DEX=0xCA,
                         NOP=0xEA).items():
        t[op] = (name, "imp", 2)
    return t


OPS = _ops()
LENGTH = dict(imp=1, acc=1, imm=2, zp=2, zpx=2, zpy=2, indx=2, indy=2, rel=2, abs=3, absx=3, absy=3, ind=3)
READS = {"ORA", "AND", "EOR", "ADC", "LDA", "CMP", "SBC", "LDX", "LDY", "CPX", "CPY", "BIT"}
STORES = {"STA": "A", "STX": "X", "STY": "Y"}
RMW = {"ASL", "ROL", "LSR", "ROR", "INC", "DEC"}
# 書いた時に「次の出来事」や割り込みが変わるレジスター。書いたら、まとまりをそこで切る
SCHED = {0x2000, 0x2001, 0x4014, 0x4017, 0x4020, 0x4021, 0x4022, 0x4023, 0x4024, 0x4025}
BRANCH = dict(BPL="N<128", BMI="N>127", BVC="not V", BVS="V", BCC="not C", BCS="C", BNE="Z", BEQ="not Z")
_REG = re.compile(r"\b[AXYSCZNVID]\b")
_SET = re.compile(r"\b([AXYSCZNVID])\b(?==(?!=))")


class BadOpcode(Exception):
    """正式な命令でないバイトに当たった時の知らせ。"""


class _Compiler:
    """番地 pc からの命令を、Python の関数 1 つに直す。

    関数の中の名前：A X Y S ＝レジスター、C V I D ＝ 0 か 1 のフラグ、Z ＝「0 ならゼロのフラグが立つ」値、
    N ＝「ビット 7 がマイナスのフラグ」の値、m ＝ 64KB の並び、t ＝今の命令の列が始まった時のサイクル。
    K（ここでは self.k）は、組み立てる時に分かっているサイクルの積み立て。実行の時に足す回数を減らす。
    """

    def __init__(self, m, pc, limit, stops=()):
        """m：メモリー、pc：始まり、limit：直す命令の数の上限、stops：手前で必ず切る番地。"""
        self.m, self.start, self.limit, self.stops = m, pc, limit, stops
        self.k = self.maxc = 0
        self.out, self.loop = [], False
        self.cut = None                               # 予定が変わる読みをした印（after_read を見る）

    def fetch(self, a):
        """命令のバイトを読む。RAM は 2KB ごとに同じ物が見えるので、番地（PC）はそのままで、読む所だけを直す。"""
        return self.m[a & 0x7FF if a < 0x2000 else a & 0xFFFF]

    def exit(self, ind, pc):
        """レジスターを機械へ書き戻して関数から出る行を足す。@ の行は、使った物が決まってから作る。"""
        self.out.append(f"{ind}@{pc}@{self.k}")

    def compile(self):
        """（関数、最大のサイクル数）を返す。"""
        pc = self.start
        for count in range(self.limit):
            # ROM の外（$FFFF の次の $0000 など）と、引数が外にはみ出し得る終わりの 2 バイトは、まとまりに入れない
            if count and (pc in self.stops or pc < 0xE000 or pc >= 0xFFFE):
                self.exit("", pc)
                break
            op = self.fetch(pc)
            if op not in OPS:
                if count == 0:
                    raise BadOpcode(f"${pc:04X} に正式でない命令 ${op:02X}")
                self.exit("", pc)
                break
            name, mode, cyc = OPS[op]
            n = LENGTH[mode]
            b1, b2 = self.fetch(pc + 1), self.fetch(pc + 2)
            nxt = (pc + n) & 0xFFFF
            self.maxc += cyc + 2                      # 加算は多くても 2（分岐のまたぎ）
            if self.one(name, mode, cyc, b1, b1 | b2 << 8, pc, nxt):
                break                                 # 飛ぶ命令などで、まとまりが終わった
            pc = nxt
        else:
            self.exit("", pc)
        return self.link(), self.maxc

    def link(self):
        """集めた行から関数の文を作り、Python に読ませて関数にする。"""
        body = "\n".join(self.out)
        text = re.sub(r"@.*", lambda g: g.group(0).split("@")[1], body)
        used = sorted(set(_REG.findall(text)))
        dirty = sorted(set(g for line in self.out for g in _SET.findall(line)))
        save = "".join(f"s.{r}={r};" for r in dirty)
        lines = ["def f(s):", " m=s.m;t=s.cyc" + ("" if not self.loop else ";ne=s.ne")]
        if used:
            lines.append(" " + ";".join(f"{r}=s.{r}" for r in used))
        pad = " "
        if self.loop:                                 # 自分の先頭へ戻る繰り返しは、関数の中で回す
            lines.append(" while 1:")
            pad = "  "
        for line in self.out:
            bare = line.lstrip()
            ind = pad + line[:len(line) - len(bare)]
            if bare.startswith("@"):
                _, target, k = bare.split("@")
                lines.append(f"{ind}{save}s.pc={target};s.cyc=t+{k};return")
            else:
                lines.append(ind + bare)
        env = {}
        exec("\n".join(lines), env)
        return env["f"]

    def address(self, mode, b, w, store):
        """番地を求める行を足し、（番地の式、固定の番地なら数、またぎの前の番地の式）を返す。

        読む命令は、ページをまたぐと 1 サイクル増える。store（書く命令）は基本の数に入っている。
        """
        out = self.out
        if mode == "zp":
            return str(b), b, None
        if mode == "abs":
            return str(w), w, None
        if mode in ("zpx", "zpy"):
            return f"({b}+{mode[2].upper()})&255", None, "zp"
        if mode == "indx":
            out.append(f"e=(X+{b})&255;e=m[e]|m[(e+1)&255]<<8")
            return "e", None, None
        if mode in ("absx", "absy"):
            reg = mode[3].upper()
            out.append(f"e={w}+{reg}")
            base = str(w)
        else:                                         # indy：ゼロページの 2 バイトの番地に Y を足す
            out.append(f"b=m[{b}]|m[{(b + 1) & 255}]<<8;e=b+Y")
            base = "b"
        if not store:
            out.append(f"if (e^{base})&0xff00:t+=1")
        if base == "b" or w > 0xFF00:
            out.append("e&=0xffff")
        return "e", None, f"({base}&0xff00|e&255)"

    def load(self, mode, cyc, b, w):
        """命令が使う値を読む行を足し、その値の式を返す。"""
        out = self.out
        if mode == "imm":
            return str(b)
        e, fixed, dummy = self.address(mode, b, w, False)
        when = f"t+{self.k + cyc - 1}"                # 読むのは命令の最後のサイクル
        if fixed is not None:
            if fixed < 0x2000:
                return f"m[{fixed & 0x7FF}]"
            if fixed >= 0x6000:
                return f"m[{fixed}]"
            out.append(f"w=s.rd({fixed},{when})")
            self.cut = len(out) if fixed == 0x4031 else None
            return "w"
        if dummy == "zp":
            return f"m[{e}]"
        if mode in ("absx", "absy"):                  # 表の場所が RAM か ROM に決まっている時は、行き先を調べない
            if w + 255 < 0x800 or 0x6000 <= w <= 0xFF00:
                return "m[e]"
            if w + 255 < 0x2000:
                return "m[e&0x7ff]"
        slow = f"s.rd2(e,{dummy},{when})" if dummy else f"s.rd(e,{when})"
        out += ["if e<0x2000:w=m[e&0x7ff]", "elif e>=0x6000:w=m[e]", "else:", f" w={slow}"]
        self.cut = -len(out)
        return "w"

    def after_read(self, nxt):
        """読む命令の終わり。$4031 を読むと次の 1 バイトの予定が変わる事があるので、まとまりをそこで切る。

        固定の番地なら、いつも切って True を返す。実行するまで行き先が分からない読みは、レジスターだった時の枝
        （else: の中）にだけ、残りの行の写しと、関数から出る行を足す。RAM と ROM を読む時は遅くならない。
        """
        cut, self.cut = self.cut, None
        if cut is None or self.limit == 1:            # 1 命令だけの関数は、どのみちここで終わる
            return False
        if cut > 0:
            self.exit("", nxt)
            return True
        rest = [" " + line for line in self.out[-cut:]]
        self.out[-cut:-cut] = rest + [f" @{nxt}@{self.k}"]
        return False

    def store(self, e, fixed, dummy, value, cyc, nxt, mode, w):
        """値を番地へ書く行を足す。レジスターに書いて予定が変わる時は、そこでまとまりを切る（True を返す）。"""
        out = self.out
        when = f"t+{self.k + cyc - 1}"                # 書くのも命令の最後のサイクル
        self.k += cyc
        if fixed is not None:
            if fixed < 0x2000:
                out.append(f"m[{fixed & 0x7FF}]={value}")
            elif fixed >= 0xE000:
                pass                                  # BIOS の ROM への書き込みは何も起きない
            elif fixed >= 0x6000:
                out.append(f"m[{fixed}]={value}")
            else:
                out.append(f"t+=s.wr({fixed},{value},{when})")
                reg = 0x2000 | fixed & 7 if fixed < 0x4000 else fixed
                if reg in SCHED:
                    self.exit("", nxt)
                    return True
            return False
        if dummy == "zp":
            out.append(f"m[{e}]={value}")
            return False
        if mode in ("absx", "absy"):
            if w + 255 < 0x800 or 0x6000 <= w and w + 255 < 0xE000:
                out.append(f"m[e]={value}")
                return False
            if w + 255 < 0x2000:
                out.append(f"m[e&0x7ff]={value}")
                return False
        out.append(f"if e<0x2000:m[e&0x7ff]={value}")
        out.append("elif e>=0x6000:")
        out.append(f" if e<0xe000:m[e]={value}")
        out.append("else:")
        out.append(f" t+=s.wr2(e,{dummy if dummy else -1},{value},{when})")
        self.exit(" ", nxt)
        return False

    def one(self, name, mode, cyc, b, w, pc, nxt):
        """命令 1 つ分の行を足す。まとまりがここで終わる時は True を返す。"""
        out = self.out
        if name in READS:
            v = self.load(mode, cyc, b, w)
            if name in ("LDA", "LDX", "LDY"):
                out.append(f"{name[2]}=Z=N={v}")
            elif name == "AND":
                out.append(f"A=Z=N=A&{v}")
            elif name == "ORA":
                out.append(f"A=Z=N=A|{v}")
            elif name == "EOR":
                out.append(f"A=Z=N=A^{v}")
            elif name == "ADC":
                out.append(f"q={v};w=A+q+C;V=(~(A^q)&(A^w))>>7&1;C=w>>8;A=Z=N=w&255")
            elif name == "SBC":                       # 引き算は、反対の値を足すのと同じ（10 進は無い）
                out.append(f"q={v}^255;w=A+q+C;V=(~(A^q)&(A^w))>>7&1;C=w>>8;A=Z=N=w&255")
            elif name == "BIT":
                out.append(f"N={v};Z=N&A;V=N>>6&1")
            else:                                     # CMP・CPX・CPY
                reg = "A" if name == "CMP" else name[2]
                out.append(f"w={reg}-{v};C=1 if w>=0 else 0;Z=N=w&255")
            self.k += cyc
            return self.after_read(nxt)
        elif name in STORES:
            e, fixed, dummy = self.address(mode, b, w, True)
            return self.store(e, fixed, dummy, STORES[name], cyc, nxt, mode, w)
        elif name in RMW:
            calc = dict(ASL="C=q>>7;w=q<<1&255", LSR="C=q&1;w=q>>1", ROL="w=(q<<1|C)&255;C=q>>7",
                        ROR="w=q>>1|C<<7;C=q&1", INC="w=(q+1)&255", DEC="w=(q-1)&255")[name]
            if mode == "acc":
                out.append(f"q=A;{calc};A=Z=N=w")
                self.k += cyc
                return False
            e, fixed, dummy = self.address(mode, b, w, True)
            early = f",{dummy}" if mode == "absx" else ""     # X を足す形は、足し切る前の番地も 1 サイクル前に読む
            out.append(f"g={e};q=s.peek_rmw(g,t+{self.k + cyc - 3}{early})" if fixed is None or 0x2000 <= fixed < 0x6000
                       else f"g={fixed if fixed >= 0x2000 else fixed & 0x7FF};q=m[g]")
            out.append(f"{calc};Z=N=w")
            if fixed is None or 0x2000 <= fixed < 0x6000:
                self.k += cyc
                out.append(f"t+=s.poke_rmw(g,q,w,t+{self.k - 1})")
                if dummy == "zp":
                    return False
                self.exit("", nxt)                    # 行き先がレジスターかもしれないので、ここで切る
                return True
            if fixed < 0xE000:
                out.append("m[g]=w")
            self.k += cyc
        elif mode == "rel":
            return self.branch(name, cyc, b, pc, nxt)
        elif name == "JMP":
            self.k += cyc
            if mode == "ind":                         # 番地の下が $FF の時、上のバイトは同じページの頭から読む
                hi = w & 0xFF00 | (w + 1) & 0xFF
                if 0x2000 <= w < 0x6000:              # レジスターの上に置いた番地。ふつうの読みと同じ事が起きる
                    out.append(f"w=s.rd({w},t+{self.k - 2})|s.rd({hi},t+{self.k - 1})<<8")
                    self.exit("", "w")
                    return True
                lo_, hi_ = (a & 0x7FF if a < 0x2000 else a for a in (w, hi))
                self.exit("", f"m[{lo_}]|m[{hi_}]<<8")
            elif w == pc == self.start:               # まとまりの初めで、自分へ飛び続ける待ち。次の出来事の手前まで一気に進める
                out.append("w=(s.ne-t)//3")
                out.append("if w>1:t+=3*(w-1)")
                self.exit("", w)
            else:
                self.exit("", w)
            return True
        elif name == "JSR":                           # 戻り番地 − 1 を積む
            r = (pc + 2) & 0xFFFF
            out.append(f"m[256+S]={r >> 8};m[256+(S-1&255)]={r & 255};S=S-2&255")
            self.k += cyc
            self.exit("", w)
            return True
        elif name == "RTS":
            out.append("w=m[256+(S+1&255)]|m[256+(S+2&255)]<<8;S=S+2&255")
            self.k += cyc
            self.exit("", "(w+1)&0xffff")
            return True
        elif name in ("RTI", "PLP"):
            out.append("q=m[256+(S+1&255)]")
            if name == "PLP":
                out.append("s.idl=I;s.attn=1")        # 割り込みの許可は、次の命令が終わるまで前のまま
            out.append("C=q&1;Z=q&2^2;I=q>>2&1;D=q>>3&1;V=q>>6&1;N=q&128")
            self.k += cyc
            if name == "RTI":
                out.append("w=m[256+(S+2&255)]|m[256+(S+3&255)]<<8;S=S+3&255")
                self.exit("", "w")
            else:
                out.append("S=S+1&255")
                self.exit("", nxt)
            return True
        elif name == "BRK":
            r = (pc + 2) & 0xFFFF
            out.append(f"m[256+S]={r >> 8};m[256+(S-1&255)]={r & 255}")
            out.append(f"m[256+(S-2&255)]={self.flags(0x30)};S=S-3&255;I=1")
            self.k += cyc
            out.append(f"w=s.vector(t+{self.k})")
            self.exit("", "w")
            return True
        elif name in ("PHA", "PHP"):
            out.append(f"m[256+S]={'A' if name == 'PHA' else self.flags(0x30)};S=S-1&255")
            self.k += cyc
        elif name == "PLA":
            out.append("S=S+1&255;A=Z=N=m[256+S]")
            self.k += cyc
        elif name in ("CLI", "SEI"):
            out.append(f"s.idl=I;s.attn=1;I={int(name == 'SEI')}")
            self.k += cyc
            self.exit("", nxt)
            return True
        else:
            out.append(dict(TAX="X=Z=N=A", TAY="Y=Z=N=A", TXA="A=Z=N=X", TYA="A=Z=N=Y", TSX="X=Z=N=S", TXS="S=X",
                            INX="X=Z=N=X+1&255", INY="Y=Z=N=Y+1&255", DEX="X=Z=N=X-1&255", DEY="Y=Z=N=Y-1&255",
                            CLC="C=0", SEC="C=1", CLV="V=0", CLD="D=0", SED="D=1", NOP="pass")[name])
            self.k += cyc
        return False

    @staticmethod
    def flags(extra):
        """フラグを 1 バイトにまとめる式。extra はスタックに積む時だけ立つビット（$20 と、BRK・PHP の $10）。"""
        return f"(N&128|V<<6|{extra}|D<<3|I<<2|(0 if Z else 2)|C)"

    def branch(self, name, cyc, b, pc, nxt):
        """分岐。飛ばない時 2、飛ぶと +1、飛び先が次の命令と違うページなら更に +1 サイクル。"""
        out = self.out
        target = (nxt + (b ^ 128) - 128) & 0xFFFF
        self.k += cyc
        extra = 1 + ((target ^ nxt) & 0xFF00 != 0)
        out.append(f"if {BRANCH[name]}:")
        k = self.k
        if target == self.start and self.limit > 1:   # まとまりの先頭へ戻る繰り返し
            self.loop = True
            out.append(f" t+={k + extra}")
            out.append(f" if t+{self.maxc}<=ne:continue")
            self.k = 0
        else:
            self.k += extra
        if self.limit == 1 and extra == 1:            # 同じページへ飛んだ時だけ、割り込みを調べるのが 1 サイクル早い
            out.append(f" s.late=t+{self.k};s.early=t+{self.k - 3}")
        self.exit(" ", target)
        self.k = k
        self.exit("", nxt)
        return True


# ---------------------------------------------------------------- 3. 機械

NEVER = 1 << 62                    # 「予定なし」を表す、とても先の時刻
DOTS = 341 * 262                   # NTSC の 1 画面の点の数。CPU の 1 サイクルは 3 点
VSET, VCLR = 241 * 341 + 1, 261 * 341 + 1   # VBlank の旗が立つ点・下りる点（走査線 241 と 261 の 1 点目）
APU_FRAME = 29830                  # 音の部品の「フレームの割り込み」の間隔（4 段の並び）


# FCEUmm（画面なしの確認で使っているエミュレーター）に合わせる時に Machine へ渡す引数の組。
# 画面は VBlank の頭から始まり、初めの 2 画面は VBlank の旗が出ず、RAM は $FF で始まる。
# 作業 RAM を 1 フレームずつ比べて決めた（test_fds_sim.py の boot で確かめられる）。
FCEUMM = dict(drive="block", frame_dot=241 * 341, dead_frames=2, vbl_race=False, odd_skip=False, ram_fill=0xFF)


class Machine:
    """ディスクシステムを付けたファミコン 1 台。

    主な使い方：
        m = Machine(rom, disk=Disk("…fds"))
        m.reset(); m.run(30_000_000, allow=())  # 電源を入れて、BIOS の外へ飛ぶまで動かす
    読める物：A X Y S pc cyc（サイクル）、p()（フラグ）、m（64KB）、chr（8KB）、ciram（2KB）、pal、oam、log。
    """

    _blocks = {}                   # ROM ごとの、直した関数の置き場（同じ ROM を何度も試すと使い回される）
    _ram_ops = {}                  # RAM の中の命令の、直した関数の置き場

    def __init__(self, rom, disk=None, side=0, inserted=True, ram_fill=0, pads=None, keyboard=None, battery=True,
                 ready_delay=50000, byte_master=BYTE_MASTER, drive="real", d1_transfer=None, frame_dot=0,
                 rom_stops=(), log=True, odd_skip=True, dead_frames=0,
                 vbl_race=True, need_bit5=None, ppu_warmup=0):
        """1 台分の部品を電源を入れる前の形で用意する。

        rom          BIOS（8192 バイト）
        disk/side    ドライブのディスクと面。inserted=False なら抜いた形で始める
        ram_fill     電源を入れた時の RAM の値（数、または $0000〜$DFFF に置くバイト列）
        pads         {"p1":…,"p2":…,"e1":…,"e2":…}。ビット 7 から A・B・SELECT・START・上・下・左・右
        keyboard     None＝つながない。つなぐ時は押しているキーの集まり {(段 0〜8, 列 0〜1, ビット 1〜4), …}
        battery      外部コネクターの電源の印（$4033 のビット 7）。False は電池切れ
        ready_delay  見積もり：回し始めてから、頭が先頭に来て「準備できた」になるまでのサイクル
        byte_master  1 バイトの長さ（大元の時計で）。初めの値は 1792（CPU で 149.33）
        drive        "real"＝空白も本物の長さで回り続けるドライブ。"block"＝FCEUmm に合わせた簡単な形：
                     待ち無しで準備ができ、空白は無く、CRC を使い始めると次のブロックの頭へ飛び、
                     BIOS が 1 バイト受け取るたびに 150 サイクル後に次が来る（待たせても取りこぼさない）
        d1_transfer  True＝転送の旗を $4030 のビット 1 にも出す（Wiki の説明ではビット 7 だけ。エミュレーターは
                     ビット 1 に出す物が多い）。None なら、drive が "block" の時だけ True
        frame_dot    画面のどの点から始めるか（0＝絵の先頭。VBlank の始まりは 82182）
        rom_stops    ROM の中で止めたい番地
        log          True＝レジスターへの書き込みを（サイクル、番地、値）で記録する
        vbl_race     True＝VBlank の旗が立つ 1 点前に $2002 を読むと、その回の旗と NMI が出ない（本物の PPU の癖。
                     $2002 を回って待つ処理は、時々 1 画面余計に待つ）。FCEUmm には無いので、合わせる時は False
        dead_frames  電源を入れてから、この数の VBlank の旗を出さない（FCEUmm に合わせる時は 2。上の FCEUMM の組と同じ）
        odd_skip     True＝絵を出している間、奇数の画面が 1 点短い（平均 29780.5 サイクル）
        need_bit5    True＝$4025 のビット 5 が 0 の間は、転送の旗が立たない（Wiki の、旗が立つ条件の説明）。None なら、
                     drive が "real" の時だけ True。ビット 5 を 0 にすると外部コネクターのビット 1・2 も変わるとあるが、
                     どう変わるかは書かれていないので、まねていない（市販のソフトと BIOS はいつも 1）
        ppu_warmup   電源を入れてから、$2000・$2001・$2005・$2006 への書き込みが効かないサイクル。本物の PPU は約 29658
                     （PPU power up state）。初めの値が 0 なのは、起動が済んだ後の形から試す事が多いため
        """
        if len(rom) != 8192:
            raise ValueError("BIOS は 8192 バイトでなければなりません")
        self.rom_stops = frozenset(rom_stops)
        self.m = bytearray(0x10000)                   # $0000-07FF RAM、$5000-5FFF 試験用の窓、$6000-DFFF、$E000- ROM
        if isinstance(ram_fill, int):
            for lo, hi in ((0, 0x800), (0x6000, 0xE000)):
                self.m[lo:hi] = bytes([ram_fill]) * (hi - lo)
        else:
            self.m[0:len(ram_fill)] = ram_fill
        self.m[0xE000:] = rom
        key = (bytes(rom), self.rom_stops)
        self.blocks, self.singles = Machine._blocks.setdefault(key, ({}, {}))
        self.A = self.X = self.Y = self.pc = self.cyc = 0
        self.S = 0xFD
        self.C = self.V = self.D = self.N = 0
        self.I = self.Z = 1
        self.nmi = 0                                  # NMI が待っている印と、その時刻
        self.nmi_at = self.irq_at = 0
        self.irq = 0                                  # IRQ の線（どれか 1 つでも出していれば 1）
        self.attn = 0                                 # 命令の切れ目で割り込みを調べる必要がある印
        self.late, self.early = -9, 0                 # late に終わる命令だけは、early までに来た割り込みを受ける
        self.caught = -9                              # 命令の最後のサイクルで IRQ の線が下りた時刻（その前に気付いている）
        self.idl = -1                                 # CLI・SEI・PLP の直後だけ、前の I の値を入れる
        self.log = [] if log else None
        self.irq_count = self.nmi_count = 0
        # PPU
        self.chr, self.ciram = bytearray(0x2000), bytearray(0x800)
        self.pal, self.oam = bytearray(32), bytearray(256)
        self.ppuctrl = self.ppumask = self.oamaddr = 0
        self.vaddr = self.taddr = self.w = self.finex = 0   # 番地 v・控え t・書き込みの順番・横の細かい位置
        self.rbuf = self.pdb = 0                      # $2007 の遅れの 1 バイト、PPU 側の線に残った値
        self.vbl = 0
        self.odd_skip, self.dead, self.race = odd_skip, dead_frames, vbl_race
        self.warmup = ppu_warmup
        self.frame = 0                                # 終わった画面の数
        self.fstart = -frame_dot                      # 今の画面の先頭の時刻（点の数で数える）
        # 音の部品（割り込みだけ）
        self.apu_flag = 0
        self.apu_irq_on = 1
        # コントローラー
        self.pads = dict(p1=0, p2=0, e1=0, e2=0)
        self.pads.update(pads or {})
        self.strobe, self.sh = 0, [0, 0, 0, 0]
        self.kbd, self.krow, self.kout = keyboard, 0, 0
        # ディスクシステム
        self.disk, self.side, self.inserted = disk, side, bool(disk) and inserted
        self.ctrl, self.enable = 0x06, 0              # $4025・$4023 の、電源を入れた時の形
        self.extout, self.extin, self.battery = 0x7F, 0x7F, battery
        self.wdata = self.rdata = 0
        self.flag = 0                                 # 転送の旗（1 バイト流れるたびに立つ）
        self.wflag = 0                                # DRAM の見張りの割り込みの旗（watchdog を見る）
        self.crc = self.synced = 0
        self.skew = 0                                 # 印の 1 のビットの後ろに、同じバイトの中で残っているビットの数
        self.pos, self.ready, self.eoh = 0, 0, 0      # 頭の位置・準備できた・終わりまで行った
        if drive not in ("real", "block"):
            raise ValueError("drive は real か block")
        self.block = drive == "block"
        self.ready_delay, self.byte_master = 0 if self.block else ready_delay, byte_master
        self.d1 = self.block if d1_transfer is None else d1_transfer
        self.need5 = not self.block if need_bit5 is None else need_bit5
        self.blk_end, self.held = 0, -1               # drive="block" だけ：今のブロックの終わりと、書く前の 1 バイト
        self.treload = self.tctl = self.tflag = 0
        # 予定（サイクル）
        self.ev_disk = self.ev_ready = self.ev_timer = self.ev_user = self.limit = NEVER
        self.disk_m = 0                               # 次の 1 バイトの時刻（大元の時計で）
        self.ev_apu = APU_FRAME
        self.user = []                                # 使う人の予定 [(サイクル, 呼ぶ物), …]
        self.when = None                              # 使う人の予定を動かしている間だけ、その予定の時刻
        self.powered = False                          # 1 度でもリセットしたか、動かしたか
        self.set_frame_events()
        if self.ev_vset == NEVER != self.ev_vclr and not dead_frames:
            self.vbl = 1                              # VBlank の途中の点から始める時は、旗はもう立っている
        self.schedule()

    def change_rom(self, rom):
        """動いている途中で BIOS だけを差し替える。RAM・画面・ディスク・時刻はそのまま続く。

        difftest.py が、途中の状態を本物で作ってから、試したい処理だけを自作で動かすために使う。
        """
        self.m[0xE000:] = rom
        self.blocks, self.singles = Machine._blocks.setdefault((bytes(rom), self.rom_stops), ({}, {}))
        self._passed = -1

    # ------------------------------------------------ 予定

    def set_frame_events(self):
        """今の画面の先頭 fstart から、VBlank の始まり・終わり・画面の終わりのサイクルを決める。"""
        f, now = self.fstart, self.cyc
        self.ev_vset = -(-(f + VSET) // 3)            # 切り上げ
        self.ev_vclr = -(-(f + VCLR) // 3)
        self.ev_fend = -(-(f + DOTS) // 3)
        if self.ev_vset < now:                        # 途中の点から始めた時は、過ぎた分を抜く
            self.ev_vset = NEVER
        if self.ev_vclr < now:
            self.ev_vclr = NEVER

    def schedule(self):
        """いちばん早い予定を next_ev に入れる。"""
        self.next_ev = min(self.ev_vset, self.ev_vclr, self.ev_fend, self.ev_disk, self.ev_ready, self.ev_timer,
                           self.ev_apu, self.ev_user, self.limit)

    def at(self, cycle, func):
        """cycle になったら func(machine) を呼ぶ。ボタンを押す・面を替えるなどに使う。"""
        self.user.append((cycle, func))
        self.user.sort(key=lambda u: u[0])
        self.ev_user = self.user[0][0]
        self.schedule()

    def events(self, now):
        """now までに来た予定を、早い順に片付ける。命令の切れ目と、レジスターを読み書きする直前に呼ばれる。"""
        while True:
            t = self.next_ev
            if t > now or t >= self.limit:
                return
            if t == self.ev_disk:
                self.tick(t)
            elif t == self.ev_vset:
                self.ev_vset = NEVER
                if self.dead:
                    self.dead -= 1
                else:
                    self.vbl = 1
                if self.vbl and self.ppuctrl & 0x80:
                    self.raise_nmi(t)
            elif t == self.ev_vclr:
                self.ev_vclr = NEVER
                self.vbl = 0
            elif t == self.ev_fend:                   # 画面の終わり。絵を出していれば、1 つおきに 1 点短い
                short = self.odd_skip and self.frame & 1 and self.ppumask & 0x18
                self.fstart += DOTS - (1 if short else 0)
                self.frame += 1
                self.set_frame_events()
            elif t == self.ev_timer:
                self.tflag = 1
                if self.tctl & 1:                     # 繰り返し
                    self.ev_timer = t + self.treload + 1
                else:
                    self.tctl &= ~2
                    self.ev_timer = NEVER
                self.update_irq(t)
            elif t == self.ev_ready:
                self.ev_ready = NEVER
                self.pos, self.ready, self.eoh = 0, 1, 0
                self.synced = 0                       # 見積もり：頭が先頭へ戻ったら、印を探す所からやり直す
                self.blk_end = 0
                if not self.block:
                    self.start_clock(t)
                elif self.ctrl & 0x40:
                    self.next_block(t)
            elif t == self.ev_apu:
                self.ev_apu = t + APU_FRAME
                self.apu_flag = 1 if self.apu_irq_on else 0
                self.update_irq(t)
            else:                                     # 使う人の予定
                _, func = self.user.pop(0)
                self.ev_user = self.user[0][0] if self.user else NEVER
                self.when = t                         # 命令の途中で呼ばれた時も、insert が正しい時刻から数えるように
                func(self)
                self.when = None
            self.schedule()

    # ------------------------------------------------ 割り込み

    def raise_nmi(self, t):
        """NMI を 1 回、時刻 t に起こす。"""
        self.nmi, self.nmi_at, self.attn = 1, t, 1

    def update_irq(self, t):
        """IRQ の線を作り直す。出どころは、タイマー・ディスクの 1 バイト（$4025 のビット 7）・音の部品・DRAM の見張り。"""
        line = 1 if self.tflag or self.flag and self.ctrl & 0x80 or self.apu_flag or self.wflag else 0
        if line and not self.irq:
            self.irq_at = t
        elif self.irq and not line and self.irq_at < t:
            self.caught = t                           # 命令の最後のサイクルなら、CPU は 1 つ前でもう気付いている
        self.irq = line
        self.attn = 1 if line or self.nmi or self.idl >= 0 or self.caught == t else 0

    def watchdog(self):
        """DRAM の見張りの割り込みを、今起こす。$4023 のビット 7 と 0 が 1 の時だけ効く。at(時刻, Machine.watchdog) で使う。

        本物では、$6000〜$DFFF の外に触らないサイクルが続いた時（外に 128 回触らないまま 3245 サイクル）に起きる。
        BIOS は $E000 からの命令を読むたびに外に触るので、BIOS の中を動かしている間は起きない。数えて自動で起こす所は
        作らず、$4030 のビット 1 に出る事・片付け方・BIOS の IRQ の処理だけを試せるようにしてある。
        """
        if self.enable & 0x81 == 0x81:
            self.wflag = 1
            self.update_irq(self.cyc if self.when is None else self.when)

    def p(self, extra=0x20):
        """フラグを 1 バイト（N V 1 B D I Z C）にして返す。"""
        return self.N & 128 | self.V << 6 | extra | self.D << 3 | self.I << 2 | (0 if self.Z else 2) | self.C

    def set_p(self, v):
        """1 バイトのフラグを、機械の中の形に直して入れる。"""
        self.C, self.Z, self.I, self.D = v & 1, v & 2 ^ 2, v >> 2 & 1, v >> 3 & 1
        self.V, self.N = v >> 6 & 1, v & 128

    def push(self, v):
        """スタックに 1 バイト積む。"""
        self.m[0x100 + self.S] = v
        self.S = (self.S - 1) & 255

    def interrupt(self, vector):
        """割り込みに入る（7 サイクル）。戻り番地とフラグを積み、vector の番地へ飛ぶ。

        入る途中では割り込みを調べないので、次の割り込みを受けるのは、早くても飛び先の 1 命令の後になる。
        """
        self.push(self.pc >> 8)
        self.push(self.pc & 255)
        self.push(self.p())
        self.I = 1
        self.cyc += 7
        if vector == 0xFFFE:
            self.pc = self.vector(self.cyc)
        else:
            self.pc = self.m[vector] | self.m[vector + 1] << 8
            self.late, self.early = self.cyc, -1

    def vector(self, end):
        """IRQ か BRK の飛び先の番地を返す。end は、入る 7 サイクルが終わる時刻。BRK の関数からも呼ばれる。

        初めの 4 サイクルまでに NMI が来ると、積む物はそのままで、飛び先だけが NMI の方に替わる（CPU interrupts）。
        """
        if end - 4 >= self.next_ev:
            self.events(end - 4)
        self.late, self.early = end, -1
        at = 0xFFFE
        if self.nmi and self.nmi_at <= end - 4:
            at, self.nmi = 0xFFFA, 0
            self.nmi_count += 1
        return self.m[at] | self.m[at + 1] << 8

    def reset(self):
        """リセットする。レジスターはそのまま、割り込みを禁じて $FFFC の番地から始める。

        電源を入れてすぐなら S は $FD。動いている途中なら（本体のリセットボタン）、S は 3 減るだけで、PPU も変わらない。
        """
        self.S = self.S - 3 & 255 if self.powered else 0xFD
        self.powered = True
        self.I = 1
        self.pc = self.m[0xFFFC] | self.m[0xFFFD] << 8
        self.cyc += 7

    # ------------------------------------------------ 動かす

    def run(self, limit, stops=(), allow=None, trace=None):
        """止まる条件に当たるまで動かし、理由の言葉を返す。

        limit  このサイクルまで来たら "limit"（戻って来ない処理を止める）
        stops  この番地に来たら "stop"（RAM の番地。ROM の中は Machine の rom_stops で渡す）
        allow  RAM の中で動かしてよい番地の範囲 [(始め, 終わり), …]。None なら全部よい。
               範囲の外の RAM へ飛んだら "outside"（ゲームへ渡った・表の先へ飛んだ、など）
        trace  関数を渡すと、1 命令ごとに trace(machine) を呼ぶ（遅い）
        """
        stops = frozenset(stops)
        self.powered = True
        self.limit = limit
        self.schedule()
        blocks, singles, m = self.blocks, self.singles, self.m
        while True:
            if self.cyc >= self.next_ev:
                self.events(self.cyc)
                if self.cyc >= limit:
                    return "limit"
            single = trace is not None
            if self.attn:
                # 割り込みは、命令の最後の 1 つ前のサイクルまでに来ていれば、その命令の後で受ける。同じページへ飛んだ分岐・
                # OAM の転送・割り込みに入る所だけは、調べる時刻が違う（late と early）
                now, block = self.early if self.late == self.cyc else self.cyc - 2, self.I if self.idl < 0 else self.idl
                self.idl = -1
                if self.nmi:
                    if self.nmi_at <= now:
                        self.nmi = 0
                        self.nmi_count += 1
                        self.attn = self.irq
                        self.interrupt(0xFFFA)
                        continue
                    single = True
                caught = self.caught == self.cyc - 1
                if self.irq or caught:
                    if not block and (caught or self.irq_at <= now):
                        self.irq_count += 1
                        self.interrupt(0xFFFE)
                        continue
                    if not self.I:
                        single = True
                self.attn = 1 if self.nmi or self.irq else 0
            pc = self.pc
            if pc in stops:
                return "stop"
            if trace is not None:
                trace(self)
            if pc >= 0xE000:
                if pc in self.rom_stops and self._passed != pc:
                    self._passed = pc                 # 同じ所からもう一度 run した時は、止まらず先へ進む
                    return "stop"
                self._passed = -1
                if not single and pc < 0xFFFE:
                    entry = blocks.get(pc)
                    if entry is None:
                        entry = blocks[pc] = _Compiler(m, pc, 24, self.rom_stops).compile()
                    if self.cyc + entry[1] <= self.next_ev:
                        self.ne = self.next_ev
                        entry[0](self)
                        continue
                func = singles.get(pc) if pc < 0xFFFE else self.fetched(pc)
                if func is None:
                    func = singles[pc] = _Compiler(m, pc, 1).compile()[0]
            else:
                if allow is not None:
                    for lo, hi in allow:
                        if lo <= pc <= hi:
                            break
                    else:
                        return "outside"
                func = self.fetched(pc)
            self.ne = 0 if single else self.next_ev
            func(self)

    _passed = -1

    def fetched(self, pc):
        """中身が書き換わる所の 1 命令の関数を返す。RAM と、引数が RAM にはみ出し得る $FFFE・$FFFF で使う。

        番地と、引数まで入れた 3 バイトを鍵にするので、書き換わった後に古い関数を使う事は無い。
        """
        m = self.m
        if pc < 0x1FFE:                               # RAM は 2KB ごとに同じ物が見える。PC の値そのものは変えない
            key = pc << 24 | m[pc & 0x7FF] << 16 | m[pc + 1 & 0x7FF] << 8 | m[pc + 2 & 0x7FF]
        else:
            a, b, c = (e & 0x7FF if e < 0x2000 else e for e in (pc, pc + 1 & 0xFFFF, pc + 2 & 0xFFFF))
            key = pc << 24 | m[a] << 16 | m[b] << 8 | m[c]
        func = Machine._ram_ops.get(key)
        if func is None:
            func = Machine._ram_ops[key] = _Compiler(m, pc, 1).compile()[0]
        return func

    # ------------------------------------------------ レジスターの読み書き

    def rd2(self, e, dummy, t):
        """X・Y を足した番地の読み。ページをまたいだ時は、足し切る前の番地も 1 サイクル前に読まれる。"""
        if dummy != e and 0x2000 <= dummy < 0x6000:
            self.rd(dummy, t - 1)
        return self.rd(e, t)

    def wr2(self, e, dummy, v, t):
        """X・Y を足した番地への書き。書く前に、足し切る前の番地がいつも 1 回読まれる。"""
        if dummy >= 0 and 0x2000 <= dummy < 0x6000:
            self.rd(dummy, t - 1)
        return self.wr(e, v, t)

    def peek_rmw(self, e, t, dummy=-1):
        """読んで・変えて・書く命令の、読む部分。dummy は、X を足し切る前の番地（またがない時は e と同じ）。"""
        if 0x2000 <= dummy < 0x6000:                  # またぐ・またがないに関わらず、1 サイクル前に 1 回読まれる
            self.rd(dummy, t - 1)
        if e < 0x2000:
            return self.m[e & 0x7FF]
        return self.m[e] if e >= 0x6000 else self.rd(e, t)

    def poke_rmw(self, e, old, v, t):
        """読んで・変えて・書く命令の、書く部分。元の値を 1 回書いてから、新しい値を書く。"""
        if e < 0x2000:
            self.m[e & 0x7FF] = v
        elif e >= 0x6000:
            if e < 0xE000:
                self.m[e] = v
        elif e == 0x4014:                             # 書きが続く間は転送が始まらず、後の値の 1 回だけになる
            if self.log is not None:
                self.log.append((t - 1, e, old))
            return self.wr(e, v, t)
        else:
            return self.wr(e, old, t - 1) + self.wr(e, v, t)
        return 0

    def nt(self, a):
        """画面の表の番地を、2KB の中の位置に直す。$4025 のビット 3 で並べ方が変わる（1＝上下 2 枚）。"""
        return (a >> 1 & 0x400 | a & 0x3FF) if self.ctrl & 8 else a & 0x7FF

    def rd(self, a, t):
        """$2000〜$5FFF の読み。t は読む瞬間のサイクル。"""
        if t >= self.next_ev:
            self.events(t)
        if a < 0x4000:
            return self.ppu_read(a & 7, t)
        if a >= 0x5000:
            return self.m[a]                          # 試験の道具だけが使う窓（本物では何も無い所）
        if a == 0x4016 or a == 0x4017:
            return self.pad_read(a & 1)
        if a == 0x4030:                               # 状態。読むとタイマーの割り込みが片付く
            v = (self.tflag | (self.flag << 1 if self.d1 else 0) | self.wflag << 1 | self.ctrl & 8 | (0x10 if self.crc else 0)
                 | self.eoh << 6 | self.flag << 7)
            self.tflag = self.wflag = 0
            self.update_irq(t)
            return v
        if a == 0x4031:                               # ディスクから来た 1 バイト。読むと転送の旗が下りる
            self.flag = 0
            if self.block:
                self.block_read(t)
            self.update_irq(t)
            return self.rdata
        if a == 0x4032:                               # ビット 0：無い、1：準備できていない、2：書き込み禁止
            here = self.inserted
            return 0x40 | (0 if here else 1) | (0 if here and self.ready else 2) | (
                0 if here and not self.disk.protect else 4)
        if a == 0x4033:                               # ビット 7 の電源の印は、モーターが回っている間だけ正しい
            return self.extin & self.extout & 0x7F | (0x80 if self.battery and not self.ctrl & 2 else 0)
        if a == 0x4015:
            v = self.apu_flag << 6
            self.apu_flag = 0
            self.update_irq(t)
            return v
        return a >> 8                                 # 何もつながっていない所は、線に残った番地の上のバイト

    def wr(self, a, v, t):
        """$2000〜$5FFF への書き。t は書く瞬間のサイクル。止まるサイクル（OAM の転送）があれば返す。"""
        if t >= self.next_ev:
            self.events(t)
        if a >= 0x5000:
            self.m[a] = v
            return 0
        if self.log is not None:
            self.log.append((t, 0x2000 | a & 7 if a < 0x4000 else a, v))
        if a < 0x4000:
            self.ppu_write(a & 7, v, t)
        elif a == 0x4014:                             # $xx00 からの 256 バイトを OAM へ。奇数のサイクルだと 1 多い
            page = v << 8
            for i in range(256):
                e = page + i
                b = (self.m[e & 0x7FF] if e < 0x2000 else self.m[e] if e >= 0x5000 else self.rd(e, t + 2 * i))
                self.oam[(self.oamaddr + i) & 255] = b
            stall = 513 + (t + 1 & 1)                 # 止まるのは次の命令の頭なので、転送中に来た割り込みは次の命令の後
            self.late, self.early = t + 1 + stall, t - 1
            return stall
        elif a == 0x4016:
            self.pad_write(v)
        elif a == 0x4017:                             # ビット 7：5 段の並び（割り込みなし）、6：割り込みを禁じる
            self.apu_irq_on = 1 if v & 0xC0 == 0 else 0
            if v & 0x40:
                self.apu_flag = 0
            self.ev_apu = t + APU_FRAME if self.apu_irq_on else NEVER
            self.update_irq(t)
            self.schedule()
        elif 0x4020 <= a <= 0x4026:
            self.fds_write(a, v, t)
        return 0

    # ------------------------------------------------ PPU

    def ppu_read(self, r, t):
        """$2000〜$2007 の読み。"""
        if r == 2:                                    # 状態。読むと VBlank の旗が下り、書き込みの順番が初めに戻る
            v = self.vbl << 7 | self.pdb & 0x1F       # スプライトの印（ビット 5・6）はいつも 0（作っていない）
            self.vbl = self.w = 0
            if self.race and self.ev_vset != NEVER and self.fstart + VSET - 3 * t == 1:
                self.ev_vset = NEVER                  # 旗が立つ直前に読むと、その回は旗も NMI も出ない
                self.schedule()
            elif self.race and self.nmi_at == t and 0 <= 3 * t - self.fstart - VSET <= 1:
                self.nmi = 0                          # 立つ瞬間か 1 点後に読むと、旗は見えるが、その回の NMI は出ない
            self.pdb = v
        elif r == 4:
            self.pdb = v = self.oam[self.oamaddr]
        elif r == 7:                                  # 1 つ前に読んだ値が出て来る。パレットだけはすぐ出る
            a = self.vaddr & 0x3FFF
            inner = self.chr[a] if a < 0x2000 else self.ciram[self.nt(a)]
            if a >= 0x3F00:
                v = self.pal[self.pal_index(a)] & (0x30 if self.ppumask & 1 else 0x3F) | self.pdb & 0xC0   # 白黒の時は $30
            else:
                v = self.rbuf
            self.rbuf = inner
            self.vaddr = (self.vaddr + (32 if self.ppuctrl & 4 else 1)) & 0x7FFF
            self.pdb = v
        else:
            v = self.pdb                              # 書き専用の所は、最後に通った値が見える
        return v

    @staticmethod
    def pal_index(a):
        """パレットの番地を 0〜31 に直す。$3F10・14・18・1C は $3F00・04・08・0C と同じ物。"""
        i = a & 31
        return i & 15 if i & 0x13 == 0x10 else i

    def ppu_write(self, r, v, t):
        """$2000〜$2007 への書き。"""
        self.pdb = v
        if t < self.warmup and r in (0, 1, 5, 6):     # 電源を入れてすぐの PPU は、この 4 つの書き込みを捨てる
            return
        if r == 0:
            if v & 0x80 and not self.ppuctrl & 0x80 and self.vbl:
                self.raise_nmi(t)                     # VBlank の旗が立っている間に許可すると、すぐ NMI になる
            self.ppuctrl = v
            self.taddr = self.taddr & 0x73FF | (v & 3) << 10
        elif r == 1:
            self.ppumask = v
        elif r == 3:
            self.oamaddr = v
        elif r == 4:
            self.oam[self.oamaddr] = v
            self.oamaddr = (self.oamaddr + 1) & 255
        elif r == 5:                                  # 1 回目は横、2 回目は縦の位置
            if self.w:
                self.taddr = self.taddr & 0x0C1F | (v & 7) << 12 | (v & 0xF8) << 2
            else:
                self.taddr, self.finex = self.taddr & 0x7FE0 | v >> 3, v & 7
            self.w ^= 1
        elif r == 6:                                  # 1 回目は番地の上、2 回目は下。2 回目で番地が決まる
            if self.w:
                self.taddr = self.taddr & 0x7F00 | v
                self.vaddr = self.taddr
            else:
                self.taddr = self.taddr & 0xFF | (v & 0x3F) << 8
            self.w ^= 1
        elif r == 7:
            a = self.vaddr & 0x3FFF
            if a < 0x2000:
                self.chr[a] = v
            elif a < 0x3F00:
                self.ciram[self.nt(a)] = v
            else:
                self.pal[self.pal_index(a)] = v & 0x3F
            self.vaddr = (self.vaddr + (32 if self.ppuctrl & 4 else 1)) & 0x7FFF

    # ------------------------------------------------ コントローラーとキーボード

    def pad_write(self, v):
        """$4016 への書き。ビット 0 を 1 にするとボタンの形を取り込む。キーボードの段と列もここで選ぶ。"""
        if v & 1 or self.strobe:
            self.sh = [self.pads[k] for k in ("p1", "p2", "e1", "e2")]
        self.strobe = v & 1
        if v & 1:
            self.krow = 0
        elif self.kout & 2 and not v & 2:             # 列のビットが 1→0 で次の段へ。10 段で 1 回り
            self.krow = (self.krow + 1) % 10
        self.kout = v

    def pad_read(self, port):
        """$4016／$4017 の読み。ビット 0 に本体、ビット 1 に拡張ポートのボタンが、A から順に 1 つずつ出る。"""
        if self.strobe:
            self.sh = [self.pads[k] for k in ("p1", "p2", "e1", "e2")]
        v = 0x40                                      # 上の 3 ビットは線に残った値（$40）
        for bit, i in ((1, port), (2, port + 2)):
            if self.sh[i] & 0x80:
                v |= bit
            if not self.strobe:
                self.sh[i] = (self.sh[i] << 1 | 1) & 255   # 8 個出した後は 1 が続く
        if port and self.kbd is not None:             # 押しているキーは 0、離れているキーは 1
            v &= ~0x1E
            if self.kout & 4:
                v |= 0x1E
                for row, col, bit in self.kbd:
                    if row == self.krow and col == self.kout >> 1 & 1:
                        v &= ~(1 << bit)
        return v

    # ------------------------------------------------ ディスクシステム

    def fds_write(self, a, v, t):
        """$4020〜$4026 への書き。$4022 と $4024〜$4026 は、$4023 のビット 0 が 0 の間は効かない。"""
        if a == 0x4020:
            self.treload = self.treload & 0xFF00 | v
        elif a == 0x4021:
            self.treload = self.treload & 0xFF | v << 8
        elif a == 0x4023:
            self.enable = v
            if v & 0x81 != 0x81:                      # DRAM の見張りの割り込みを禁じると、待っている分も片付く
                self.wflag = 0
            if not v & 1:                             # 切ると、決まった形に戻る
                self.tctl = self.tflag = 0
                self.ev_timer = NEVER
                self.extout = 0x7F
                self.control(0x06, t)
        elif not self.enable & 1:
            return
        elif a == 0x4022:
            self.tctl = v
            if not v & 2:                             # 止めた時だけ、待っている割り込みが片付く。動かし直しでは残る
                self.tflag = 0
            self.ev_timer = t + self.treload + 1 if v & 2 else NEVER
        elif a == 0x4024:
            self.wdata, self.flag = v, 0
            if self.block:
                self.block_write(v, t)
        elif a == 0x4025:
            self.control(v, t)
        elif a == 0x4026:
            self.extout = v
        self.update_irq(t)
        self.schedule()

    def start_clock(self, t):
        """1 バイトの時計を、時刻 t から数え直す。"""
        self.disk_m = t * MASTER + self.byte_master
        self.ev_disk = -(-self.disk_m // MASTER)

    def control(self, v, t):
        """$4025 への書き。ビット 0：走査、1：モーター停止、2：読む向き、4：CRC の転送、6：CRC を使う、7：割り込み。"""
        old, self.ctrl = self.ctrl, v
        going = v & 3 == 1 and self.inserted
        if not going:                                 # 止めると頭は先頭へ戻り、準備できていない形になる
            self.ready = self.eoh = 0
            self.ev_ready = NEVER
            if not self.free_clock():
                self.ev_disk = NEVER
        elif not self.ready and not self.eoh and self.ev_ready == NEVER:
            self.ev_ready = t + self.ready_delay
        if not v & 0x40:                              # CRC を使わない間は、計算も旗も、印を見つけた事も消える
            self.crc = self.flag = self.synced = 0
        elif self.block and self.ready:
            if not old & 0x40:
                self.next_block(t)
            elif v & 0x10 and not old & 0x10 and not v & 4:
                self.block_crc()
        if self.ev_disk == NEVER and self.free_clock():
            self.start_clock(t)

    def free_clock(self):
        """書く向きの、ディスクが流れていなくても進む転送の時計が動く形か（drive="real" だけ）。

        Wiki の説明では、書く向きで CRC を使い、ビット 5 が 1 なら、モーターに関係なく旗が立つ（時間を計るのに使う
        ソフトがある）。見積もり：初めの旗は、この形にした時から 1 バイト分の後。読む向きは、ディスクが流れていて
        印を見つけた後だけ旗を立てる（抜いた後も来続けるかは、公開の説明に無い）。
        """
        return not self.block and self.ctrl & 0x44 == 0x40 and bool(self.ctrl & 0x20 or not self.need5)

    # ---- ここから 4 つは drive="block"（FCEUmm に合わせた簡単なドライブ）だけが使う

    BLOCK_START = 316              # CRC を使い始めてから、初めの 1 バイトが来るまで（FCEUmm の動きに合わせた値）
    BLOCK_DELAY = 150              # 受け取ってから次の 1 バイトが来るまでの CPU サイクル（FCEUmm の動きに合わせた値）

    def next_block(self, t):
        """CRC を使い始めた時に、次のブロックの頭へ飛ぶ。読む時は印の次、書く時は印を書く所から始める。"""
        track, end = self.disk.tracks[self.side], self.blk_end
        pos = max(self.pos, end)
        while pos < len(track) and track[pos] == 0:   # 空白を飛ばす。もう何も無ければ、決まった空白の後ろ
            pos += 1
        if pos >= len(track) or not self.ctrl & 4:
            pos = end + (BLOCK_GAP if end else LEAD_GAP)
        self.held, self.crc = -1, 0
        if self.ctrl & 4:
            self.crc = crc16([MARK])
            h = track[pos + 1:pos + 17].ljust(16, b"\0")   # 見出し。並びの終わりの近くでは、足りない分は 0
            kind = h[0]                               # 種類の番号から、このブロックの終わり（CRC の後ろ）を求める
            size = {1: 56, 2: 2, 3: 16}.get(kind, 1 + self.fsize)
            if kind == 3:
                self.fsize = h[13] | h[14] << 8
            pos += 1
            self.blk_end = pos + size + 2
        self.pos = pos
        self.ev_disk = t + self.BLOCK_START

    fsize = 0                      # 直前の見出しに書いてあった、中身の大きさ

    def block_read(self, t):
        """$4031 が読まれた：頭を 1 バイト進め、150 サイクル後に次の旗を立てる。"""
        if self.ready and self.ctrl & 0x44 == 0x44:
            track = self.disk.tracks[self.side]
            self.rdata = b = track[self.pos] if self.pos < len(track) else 0
            self.pos += 1
            self.crc = self.crc >> 8 ^ CRC_TABLE[(self.crc ^ b) & 255]
        self.ev_disk = t + self.BLOCK_DELAY if self.ready else NEVER
        self.schedule()

    def block_write(self, v, t):
        """$4024 に書かれた：1 つ前に預かった値を並びへ書き、今の値は預かる（CRC に替わる時に捨てるため）。"""
        if not self.ready or self.ctrl & 0x54 != 0x40:
            return
        if self.held >= 0:
            self.put(self.held)
            self.crc = self.crc >> 8 ^ CRC_TABLE[(self.crc ^ self.held) & 255]
        self.held = v
        self.ev_disk = t + self.BLOCK_DELAY

    def block_crc(self):
        """CRC の転送が始まった：CRC の 2 バイトと、その後ろの空白を書く。"""
        for b in (self.crc & 255, self.crc >> 8, *bytes(BLOCK_GAP)):
            self.put(b)
        self.pos = self.blk_end = self.pos - BLOCK_GAP
        self.held = -1

    def put(self, b):
        """頭の下に 1 バイト書いて、頭を進める。"""
        track = self.disk.tracks[self.side]
        if self.pos < len(track) and not self.disk.protect:
            track[self.pos] = b
            self.disk.dirty[self.side] = True
        self.pos += 1

    # ---- ここまで

    def tick(self, t):
        """頭の下を 1 バイト流す。読む向きなら届け、書く向きなら $4024 の値を並びへ書く。"""
        if self.block:                                # 簡単な形では、旗を立てるだけ（頭は読み書きの時に進む）
            self.ev_disk = NEVER
            if self.held >= 0 and self.ctrl & 0x54 == 0x40:   # 次を求める時には、預かった 1 バイトはもう流れ終わっている
                self.put(self.held)
                self.crc = self.crc >> 8 ^ CRC_TABLE[(self.crc ^ self.held) & 255]
                self.held = -1
            if self.ctrl & 0x40:
                self.flag = 1
                self.update_irq(t)
            return
        self.disk_m += self.byte_master
        self.ev_disk = -(-self.disk_m // MASTER)
        ctrl, on = self.ctrl, self.ctrl & 0x20 or not self.need5   # on：転送の旗が立ってよい形
        if not self.ready and not self.eoh:           # ディスクは流れていない。書く向きの時計だけが進む
            if self.free_clock():
                self.flag = 1
                self.update_irq(t)
            else:
                self.ev_disk = NEVER
            return
        track, pos = self.disk.tracks[self.side], self.pos
        if pos >= len(track):                         # 端まで行った。印を立て、頭が先頭へ戻るのを待つ
            if not self.eoh:
                self.eoh, self.ready = 1, 0
                self.ev_ready = t + self.ready_delay
            if on and ctrl & 0x40 and (self.synced or not ctrl & 4):   # 途中のブロックなら、旗は立ち続ける
                self.rdata = 0
                self.flag = 1
                self.update_irq(t)
            return
        self.pos = pos + 1
        if ctrl & 4:                                  # 読む
            if not ctrl & 0x40:
                return
            b = track[pos]
            if not self.synced:                       # 空白の中。初めての 0 でない値を印と見る
                if b:                                 # 下のビットから流れるので、いちばん下の 1 のビットが印
                    self.synced, self.crc, self.skew = 1, crc16([MARK]), 8 - (b & -b).bit_length()
                return
            if self.skew:                             # 印がバイトの途中にあった時は、その分ずれた 8 ビットが届く
                b = (track[pos - 1] | b << 8) >> 8 - self.skew & 255
            self.crc = self.crc >> 8 ^ CRC_TABLE[(self.crc ^ b) & 255]
            self.rdata = b
        else:                                         # 書く
            if not ctrl & 0x40:
                b = 0                                 # CRC を使わない間は空白（0）を書く
            elif ctrl & 0x10:                         # CRC の転送。下のバイト、上のバイト、その後は 0
                b, self.crc = self.crc & 255, self.crc >> 8
            else:
                b = self.wdata
                self.crc = self.crc >> 8 ^ CRC_TABLE[(self.crc ^ b) & 255]
            if not self.disk.protect:
                track[pos] = b
                self.disk.dirty[self.side] = True
            if not ctrl & 0x40:
                return
        if on:
            self.flag = 1
            self.update_irq(t)

    def eject(self):
        """ディスクを抜く。前の面の、頭の位置・印を見つけた事・ブロックの区切りは忘れる。

        転送の旗・CRC・届いた 1 バイトはアダプターの中の物なので、残す（見積もり。公開の説明に無い）。
        """
        self.inserted = False
        self.ready = self.eoh = self.pos = self.synced = self.blk_end = 0
        self.held, self.ev_ready = -1, NEVER
        if not self.free_clock():
            self.ev_disk = NEVER
        self.schedule()

    def insert(self, side, disk=None):
        """side の面を入れる（別のディスクに替える時は disk も渡す）。回っていれば、また先頭から準備する。"""
        self.eject()                                  # 抜かずに替えた時も、前の面の予定と位置を残さない
        if disk is not None:
            self.disk = disk
        self.side, self.inserted = side, True
        self.ev_ready = (self.cyc if self.when is None else self.when) + self.ready_delay if self.ctrl & 3 == 1 else NEVER
        self.schedule()
