#!/usr/bin/env python3
"""ディスクが無い時の画面（看板・猫と犬・曲）のデータを作り、src/screen_wait_art.asm に書く。

役割：下の絵（文字で描いた猫と犬）・看板の枠の形・曲の楽譜を、BIOS に入れる短い形に直す。
呼び方：python art/gen_wait.py（絵か曲を変えた時だけ。書いた後に build.cmd で組み立てる）
書く物：src/screen_wait_art.asm（手で直さない）。読む側の処理は src/screen_wait.asm。
絵と曲は全部自作。本物の BIOS の絵・音のデータは入っていない。
"""
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "screen_wait_art.asm"

# ---- 猫と犬（1 体は 横 16×縦 24 ドット） ----------------------------------------
# 文字の意味：. ＝透明、o ＝オレンジ、w ＝白、k ＝黒、r ＝赤、u ＝青、b ＝茶、g ＝緑。
# 上半分（頭）と下半分（体。歩きの 3 コマは猫と犬で共通）を 12 段ずつに分けて持つ。
CAT = """
...o........o...
...oo......oo...
...oro....oro...
...orroooorro...
...oooooooooo...
...ooowwwwowwo..
...ooowwkwowko..
...ooowwkwowko..
...ooowwkwowkw..
....owwwwwwwwkk.
....oowwwrrwww..
.....ooowwwwo...
"""
DOG = """
......ggggg.....
.....gggwggg....
....ggggggggggg.
....bbbbboooo...
...bbbbbowwwwo..
...bbbbbowwkwow.
...bbbbbowwkwow.
...bbbbbowwkwkkk
...bbbbowwwwwkk.
....bbbowwwrww..
.....boowwwww...
......oooooo....
"""
WALK = ["""
.....rrurrrur...
....rrruuuuurrr.
....rruouuuourr.
....rruuuuuubrr.
...wwwuuuuuu.www
...wwwuuuuuu.www
wo..wuuuuuuuu.w.
.ooouuuu.uuu....
.....uuu.uuu....
....bbb..bbbb...
....bbbb.bbbbb..
....bbbb.bbbbb..
""", """
.....rrurrrur...
...rrrrouuuur.ww
..rrruuuuuuurrww
..wwwuuouuuourrw
..wwwuuuuuuuu...
...w.uuuuuuuu...
wo..uuuuuuuuubb.
.ooouuuu.uuubbbb
...buuu...uubbb.
..bbbu.....bbb..
..bbbb..........
...bbb..........
""", """
.....rrurrrur...
....rrruuuuurrr.
....rrruuuuourr.
....brrrwwwuurr.
.....brrwwwuu.ww
......uubwuuu.ww
wo...uuuuuuuu...
.ooouuuuuuu.....
......buuuu.....
.....bbuuu......
......bbbb......
.......bbbb.....
"""]
CAT_JUMP = """
.............ww.
............wwww
..o......o..wwww
..oo....oo...ww.
..ooroooro...rr.
..oooooooo..rrr.
..ooooooooo.rrr.
.oooooooooo.rrr.
.oooooooooo.rr..
..oooooooorrrr..
..oooooooourr...
...oooooouuur...
....rrruruouu...
...rrruuuuuuubb.
..rrruuuuuuuubbb
..wwwuouuuuuubbb
..wwwuuuuuuubbb.
...w.uuuuuuu....
woo.uuuuuu......
..oobuuu........
....bbb.........
....bbbb........
....bbbb........
................
"""
DOG_JUMP = """
.............ww.
............wwww
....ggggg...wwww
...gggwggg...ww.
..gggggggggg.gg.
..bbbbbooo..ggg.
.bbbbbowwwo.ggg.
.bbbbbowwkwo.gg.
.bbbbbowwkwk.gg.
.bbbbowwwwkkgg..
..bbbowwrwwggg..
...boowwwwogg...
....gggggggg....
...gggogggoggbb.
...bgggggggggbbb
...wwwgggggggbbb
...wwwggggggbbb.
....wggggggg....
woo.gggggg......
..oobggg........
....bbb.........
....bbbb........
....bbbb........
................
"""
# 絵の記号の番号（3 ビット）。犬の絵では、緑を u、口の赤を g と書き替えて持つ：
# 歩きの体は猫と共通で、犬の時は r（赤）と u（青）の両方を緑で出すので、赤の番号を口に使えないため。
CODE = ".owkrubg"
DOG_SWAP = str.maketrans("gr", "ug")
# 記号 → 4 枚の面のビット（ビット 0・1＝下のスプライトの色、ビット 2・3＝重ねるスプライトの色）
# 星の点は色 2 で描き、色の組を 0→1→2→3 と替えて瞬かせるので、4 つの組の色 2 が 白・赤・黒・茶 になるように割り当てた
BITS_CAT = [0, 1, 2, 3, 8, 4, 12, 0]      # o w k は色の組 0 の 1・2・3、u r b は色の組 1 の 1・2・3
BITS_DOG = [0, 1, 3, 2, 4, 4, 8, 12]      # o k w は色の組 2 の 1・2・3。体の r と u は緑（色の組 3 の 1）、b は茶（組 3 の 2）、口の g は赤（組 3 の 3）


def length_bits(n):
    """長さの符号：2 進数のいちばん上の 1 を除いた各ビットの前に「続く」印の 1 を付け、終わりに 0 を付ける。1＝0、2＝100、3＝110、4＝10100 …。"""
    return "".join("1" + b for b in f"{n:b}"[1:]) + "0"


def runs(text, above=""):
    """絵の 192 ドット（12 段×16。左上から順）を、次の 2 種類の並びのビットの列にする（上のビットから詰める）。

    ・記号の続き：記号の番号 3 ビット＋長さ　・1 段上の写し：長さ（すぐ上のドットと同じ物が続く）
    どちらが来るかは、前の 1 ビットで分ける（1＝写し、0＝記号）。ただし、部分の頭と、写しのすぐ後は必ず記号なので、このビットを置かない。
    above＝いつも同じ部分のすぐ後に読む時の、その部分の絵（読む側に最後の段が残っているので、頭の段からも写せる）。
    分け方は、後ろから順に、全部の分け方の中でビットの数がいちばん少ない物を選ぶ。読む側は screen_wait.asm の DrawPetTiles。
    """
    s = "".join(text.split())
    last = "".join(above.split())[-16:]
    assert len(s) == 192 and len(last) in (0, 16)
    up = last + s                               # up[i + len(last) - 16]＝i 番目のドットの、すぐ上のドット
    k = len(last) - 16
    # best[i][k]＝i 番目から終わりまでの、いちばん短いビットの列。k＝1 は、すぐ前が写し（か、部分の頭）の時
    best = [None] * 192 + [("", "")]
    for i in range(191, -1, -1):
        sym, copy, n = [], [], 1
        while i + n <= 192 and s[i + n - 1] == s[i]:
            sym.append(f"{CODE.index(s[i]):03b}" + length_bits(n) + best[i + n][0])
            n += 1
        n = 1
        while i + k >= 0 and i + n <= 192 and s[i + n - 1] == up[i + n - 1 + k]:
            copy.append("1" + length_bits(n) + best[i + n][1])
            n += 1
        sym = min(sym, key=len)
        best[i] = (min(["0" + sym] + copy, key=len), sym)
    out = best[0][1]
    out += "0" * (-len(out) % 8)
    data = [int(out[k:k + 8], 2) for k in range(0, len(out), 8)]
    assert unpack(data, last) == s
    return data


def unpack(data, last):
    """runs の逆。読む側と同じ順番で戻して、作ったデータを確かめる。"""
    bits = iter("".join(f"{b:08b}" for b in data))
    out, copied = last, True
    while len(out) < 192 + len(last):
        copied = not copied and next(bits) == "1"
        sym = None if copied else CODE[int(next(bits) + next(bits) + next(bits), 2)]
        n = 1
        while next(bits) == "1":
            n = n * 2 + int(next(bits))
        for _ in range(n):
            out += sym or out[-16]
    return out[len(last):]


def halves(text):
    rows = text.split()
    assert len(rows) == 24 and all(len(r) == 16 for r in rows)
    return "\n".join(rows[:12]), "\n".join(rows[12:])


# ---- 看板・支え・スイッチ・床（星はスプライトなので screen_wait.asm にある）（1 マス 8×8 ドット、色 0〜3） -------------------------
SIGN_W, SIGN_H = 192, 72                  # 看板の大きさ（ドット）


def inside(x, y, k, r):
    """看板の外から k ドット内側で、角の丸みが r ドットの四角の中かどうか。"""
    w, h = SIGN_W - 2 * k, SIGN_H - 2 * k
    x, y = x - k, y - k
    if not (0 <= x < w and 0 <= y < h):
        return False
    dx, dy = max(r - 0.5 - x, x - (w - r - 0.5), 0), max(r - 0.5 - y, y - (h - r - 0.5), 0)
    return dx * dx + dy * dy <= (r - 0.2) ** 2


def sign(x, y):
    """看板の 1 ドットの色。外から、明るい線・すき間・細い線・太い帯・白い線・板。"""
    c = 0
    for k, r, color in ((0, 13, 2), (2, 11, 0), (4, 10, 2), (5, 9, 1), (8, 7, 3), (10, 6, 1)):
        if inside(x, y, k, r):
            c = color
    return c


def cell(f, x=0, y=0):
    """f(x, y) の 8×8 ドットを、PPU の形（ビット 0 の面 8 段、ビット 1 の面 8 段）の 16 バイトにする。"""
    return [sum(((f(x + i, y + j) >> b) & 1) << (7 - i) for i in range(8)) for b in (0, 1) for j in range(8)]


def pole(x, y):
    """支えの棒（幅 8 ドット。左の升の右半分と、右の升の左半分）。色 1＝暗い灰色、2＝明るい灰色。"""
    return 0 if not 4 <= x < 12 else 2 if 5 <= x < 9 else 1


def switch(x, y):
    """看板の下のスイッチ（横 32×縦 8 ドット）。真ん中が赤（色 3）。"""
    if (x in (0, 31) and y in (0, 1, 6, 7)) or (x in (1, 30) and y in (0, 7)):
        return 0
    return 3 if 8 <= x < 24 and 2 <= y < 6 else 1


R, B = SIGN_W - 16, SIGN_H - 16            # 右の端・下の端の 2 マスの始まり
# 名前と絵。順番は、続けて詰めた時に短くなるように決めた。前半は同じ絵を並べる物、後半（SEQ から）は並べるごとに番号が 1 つ増える物（screen.asm の DrawRects の決まり）
PLAIN = [("FILL", cell(sign, 40, 32)), ("LINE", cell(lambda x, y: {0: 2, 1: 1}.get(y % 4, 0))),
         ("PL1", cell(pole, 0)), ("PL2", cell(pole, 8)),
         ("SW1", cell(switch, 0)), ("SW2", cell(switch, 8)),
         ("SW3", cell(switch, 24))]
EDGE = [("T1", cell(sign, 40, 0)), ("L1", cell(sign, 0, 32)), ("T2", cell(sign, 40, 8)), ("L2", cell(sign, 8, 32))]     # 上の辺と左の辺
CORNER = [[(n + s, cell(sign, x0 + x, y0 + y)) for s, y in (("", 0), ("_", 8)) for x in (0, 8)]
          for n, x0, y0 in (("TL", 0, 0), ("TR", R, 0), ("BL", 0, B), ("BR", R, B))]
SENT = PLAIN + EDGE + CORNER[0]    # データで持つ物。最後の 8 個（辺 4・左上の角 4）を反転して、残りの辺と角を作る（screen_wait.asm の WaitCorners）


def flip(four, sideways, upside):
    """角の 4 枚（64 バイト）を反転する。WaitCorners と同じ計算：位置のビット 4＝右の升、5＝下の升、0〜2＝段。"""
    data = [b for t in four for b in t]
    out = [data[i ^ (16 if sideways else 0) ^ (39 if upside else 0)] for i in range(64)]
    return [int(f"{b:08b}"[::-1], 2) for b in out] if sideways else out


for _i, _c in enumerate(CORNER):           # 反転して作った物が、描いた物と同じか
    assert flip([t for _, t in CORNER[0]], _i & 1, _i & 2) == [b for _, t in _c for b in t]
# 辺の 4 枚を左右と上下に反転すると、右の辺の内側・下の辺の内側・右の辺の外側・下の辺の外側 の順に出来る
assert flip([t for _, t in EDGE], 1, 1) == cell(sign, R, 32) + cell(sign, 40, B) + cell(sign, R + 8, 32) + cell(sign, 40, B + 8)
assert SENT[-1][1][15] == SENT[-1][1][14], "WaitCorners は、最後の 1 バイトを読まずに 1 つ前の値を使う"
ART_SEQ = 26                               # screen_art.asm の同じ名前と同じ値
FIRST_PART = ART_SEQ - len(PLAIN) - len(EDGE)
PART = {n: FIRST_PART + i for i, (n, _) in enumerate(PLAIN + EDGE)}
for i, c in enumerate(CORNER):              # 絵の順番：データの物、左右の反転（8 個）、上下の反転、両方の反転。角は 8 個のうちの後ろの 4 個
    PART.update({c[0][0]: ART_SEQ + 8 * i, c[2][0]: ART_SEQ + 8 * i + 2})


def pack(tiles):
    """screen.asm の MoreTiles が読む形（数のビット 7＝くり返し）に縮める。くり返しは升の境目をまたいでよい。"""
    data = [b for t in tiles for b in t]
    out, lit, i = [], [], 0

    def flush():
        while lit:
            n = min(len(lit), 127)
            out.append(n)
            out.extend(lit[:n])
            del lit[:n]
    while i < len(data):
        j = i
        while j < len(data) and data[j] == data[i] and j - i < 127:
            j += 1
        if j - i >= 3 or (j - i == 2 and not lit):
            flush()
            out.extend((0x80 + j - i, data[i]))
            i = j
        else:
            lit.append(data[i])
            i += 1
    flush()
    return out + [0]


SX, SY = 4, 7                               # 看板の左上の升（桁 4・段 7）。支えは段 16〜19、スイッチは段 20
RECTS = []                                 # 上下の横線（部品 LINE）は、看板が止まってから screen_wait.asm が 2 段ずつ書くので、ここには入れない
for x in (2, 6):                            # 横 20 升は 1 度に書けない（上限 16）ので、重ねて 2 回に分ける。左のほかの辺は screen_wait.asm の WaitPalette にある
    RECTS += [("FILL", SX + x, SY + 2, 16, 5)]
RECTS += [("L1", SX, SY + 2, 1, 5), ("L2", SX + 1, SY + 2, 1, 5)]
RECTS += [(n + s, SX + x, SY + y + (s == "_"), 2, 1) for n, x, y in (("TL", 0, 0), ("TR", 22, 0), ("BL", 0, 7), ("BR", 22, 7)) for s in ("", "_")]
RECTS += [(n, x + i, 16, 1, 4) for x in (14, 16) for i, n in enumerate(("PL1", "PL2"))]
RECTS += [("SW1", 14, 20, 1, 1), ("SW2", 15, 20, 2, 1), ("SW3", 17, 20, 1, 1)]

# ---- 曲「暁の看板」（GPT が作曲した自作の曲。長さ 1 ＝ 7 フレーム） --------------------
SONG = {"p1": "F4:4 G#4:4 C5:6 A#4:2 G4:3 G#4:1 A#4:2 G4:2 A4:2 C5:2 F5:6",
        "p2": "C4:4 D#4:4 F4:4 C#4:4 C4:4 E4:4 F4:4 A4:6",
        "tri": "F3:4 D#3:4 C#3:4 A#2:4 C3:3 r:1 C3:4 F3:10"}
NOTE = {n: i for i, n in enumerate("C C# D D# E F F# G G# A A# B".split())}


def period(name, div):
    """音の名前から、音の高さのレジスターの値（1,789,773 Hz ÷ div ÷ 周波数 − 1）を出す。"""
    f = 440 * 2 ** ((NOTE[name[:-1]] + 12 * (int(name[-1]) + 1) - 69) / 12)
    return round(1789773 / (div * f)) - 1


def main():
    parts = [("Cat", CAT, 0), ("Walk0", WALK[0], 0), ("Walk1", WALK[1], 0), ("Walk2", WALK[2], 0),
             ("CatUpA", halves(CAT_JUMP)[0], 0), ("CatUpB", halves(CAT_JUMP)[1], 0), ("Dog", DOG, 1),
             ("DogUpA", halves(DOG_JUMP)[0], 1), ("DogUpB", halves(DOG_JUMP)[1], 1)]
    # コマの順：足を開く・立つ・足が交わる・跳ぶ（screen_wait.asm の P_FRAME と同じ）
    order = ["Cat", "Walk1", "Cat", "Walk0", "Cat", "Walk2", "CatUpA", "CatUpB",
             "Dog", "Walk1", "Dog", "Walk0", "Dog", "Walk2", "DogUpA", "DogUpB"]
    notes, song = {}, []
    for ch, div in (("p1", 16), ("p2", 16), ("tri", 32)):
        song.append([(None if n == "r" else period(n, div), int(d)) for n, d in (x.split(":") for x in SONG[ch].split())])
        notes.update({p: 0 for p, _ in song[-1] if p})
    pitches = sorted(notes)
    high = sum(p <= 255 for p in pitches)
    assert len(pitches) <= 14 and all(p < 512 for p in pitches)

    def db(name, data, note=""):
        lines = [f"{name}:" + (f"                 ; {note}" if note else "")]
        for i in range(0, len(data), 16):
            lines.append("        .db " + ",".join("$%02X" % b for b in data[i:i + 16]))
        return lines

    def seg(name, *blocks):
        return [f"        .segment {name}"] + [x for b in blocks for x in b] + ["        .endsegment", ""]
    o = ["; " + "=" * 76, "; screen_wait_art.asm ： ディスクが無い時の画面の絵と曲のデータ　［部分：screen］", ";",
         "; このファイルは art/gen_wait.py が書く（手で直さず、gen_wait.py を直して作り直す）。読む処理は screen_wait.asm。",
         "; 絵と曲は全部自作。置く場所は決めず、空いている所へアセンブラーが置く（.segment）。", "; " + "=" * 76, "",
         f"WAIT_FIRST_PART = {FIRST_PART}              ; 看板の絵の、最初の部品の番号（DrawRects の番号の決まりに合わせる）",
         f"WAIT_EDGE       = {len(PLAIN)}               ; 看板の辺 4 個（上の外・左の外・上の内・左の内）と、続く左上の角 4 個の、データの中での順番",
         f"WAIT_FLOOR      = {[n for n, _ in PLAIN].index('LINE')}              ; 上下の横線の部品の、データの中での順番",
         f"WAIT_TEXT_RECT  = {len(RECTS) * 3}            ; 看板の言葉を消す四角の、並べ方のデータの中での位置",
         f"WAIT_NOTE_HIGH  = {high}               ; 音の高さの表の、何番から後ろが 256 以上（上位 1）か",
         f"WAIT_SONG_2     = {len(song[0]) + 1}              ; 曲のデータの中で、矩形波 2 が始まる位置",
         f"WAIT_SONG_3     = {len(song[0]) + len(song[1]) + 2}              ; 三角波が始まる位置",
         f"WAIT_NOTE_REST  = {len(pitches)}              ; 休みの番号", ""]
    o += ["; ---- 猫と犬。「記号の番号＋続く長さ」と「1 段上の写しの長さ」の列。形は gen_wait.py の runs、記号の意味は CODE ----"]
    size = 0
    for i, (n, t, dog) in enumerate(parts):
        swap = lambda x: x.translate(DOG_SWAP) if dog else x
        data = runs(swap(t), swap(parts[i - 1][1]) if n.endswith("UpB") else "")
        size += len(data)
        o += seg("Pet" + n, db("Pet" + n, data))
    o += ["; 1 コマは上半分と下半分の 2 つ。順番は 猫（歩き 3・ジャンプ）、犬（歩き 3・ジャンプ）", "        .segment PetTables", "PetLow:"]
    o += ["        .db " + ",".join("<Pet" + n for n in order[i:i + 8]) for i in (0, 8)] + ["        .endsegment", "        .segment PetHighSeg", "PetHigh:"]
    o += ["        .db " + ",".join(">Pet" + n for n in order[i:i + 8]) for i in (0, 8)]
    o += ["        .endsegment", "        .segment PetBitsSeg"]
    o += db("PetBits", BITS_CAT + BITS_DOG, "記号 → 4 枚の面のビット（猫 8 つ、犬 8 つ）") + ["        .endsegment", ""]
    o += ["; ---- 看板の部品（screen.asm の MoreTiles が読む形）と並べ方（DrawRects が読む形） ----"]
    o += seg("WaitTilesSeg", db("WaitTiles", pack([t for _, t in SENT]), f"{len(SENT)} 個。最後の 8 個が看板の辺と左上の角"))
    rect = []
    # 看板の言葉（仮名と、1 段上に置く濁点）が入る四角を、板の色で塗る。画面の処理は、言葉を消す時に、この最後の 1 つだけをもう一度描く
    RECTS.append(("FILL", 12, 9, 8, 4))
    for n, x, y, w, h in RECTS:
        a = y * 32 + x
        rect += [PART[n] * 4 + (a >> 8), a & 255, (h - 1) * 16 + w - 1]
    o += seg("WaitRectsSeg", db("WaitRects", rect + [0xFF], f"{len(RECTS)} 個。最後の 1 個は、看板の言葉の場所"))
    o += ["; ---- 曲。1 バイト＝音の高さの番号×16＋長さ（1 が 7 フレーム）。0＝終わり ----"]
    data = []
    for ch in song:
        data += [(len(pitches) if p is None else pitches.index(p)) * 16 + d for p, d in ch] + [0]
    o += seg("WaitSongSeg", db("WaitSong", data))
    o += seg("WaitPitchSeg", db("WaitPitch", [p & 255 for p in pitches], "音の高さの下位（三角波は同じ値で 1 オクターブ低く鳴る）"))
    OUT.write_text("\n".join(o), encoding="utf-8", newline="\n")
    print("猫と犬", size, "看板の部品", len(pack([t for _, t in SENT])), "並べ方", len(rect) + 1, "曲", len(data) + len(pitches))


if __name__ == "__main__":
    main()
