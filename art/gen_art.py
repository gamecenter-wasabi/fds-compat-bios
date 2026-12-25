# -*- coding: utf-8 -*-
"""起動の画面の絵・仮名・言葉のデータを作る道具（互換 BIOS の部分 screen 用）。

役割：下の「絵の部品」「四角の並べ方」「色」と、字の元.txt（# と . で描いた字）から、次の 2 つを作る。
      screen_font.asm … $E000〜$E148 の文字の絵 41 個（src/screen_font.asm に書く）
      screen_art.asm  … $FC00〜$FFF5 に置く絵・並べ方・色・仮名・言葉（src/screen_art.asm に書く）
      作った後、tools/asm6502.py で組み立てて、大きさと中身を確かめる（合わなければ止まる）。
呼び方：PYTHONDONTWRITEBYTECODE=1 python gen_art.py（../src の 2 つのファイルと、このフォルダの check.asm に書く）
絵は全部ここで一から決めた物。本物の BIOS の絵・字は見ていない・使っていない。
画面に描いて確かめるのは render.py（組み立てた後のバイトだけを読んで描く）。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# アセンブラーは tools/ の物を読むだけ
ASM_DIR = os.path.join(HERE, "..", "tools")
SRC_DIR = os.path.join(HERE, "..", "src")          # 出来た 2 つの .asm を書く所
ART_START, ART_END = 0xFC00, 0xFFF5      # 絵と言葉を置いてよい範囲（設計.md 2 章。1,014 バイト）
FONT_COUNT = 41                          # $E001 からの文字の数（番地と並びは変えられない）
KANA_FIRST = 48                          # 仮名の最初の番号。絵が PPU の $1300 から始まり、待機画面の後で $1290〜$12FF を消さずに済む（41〜47 は使わない）
SPACE = 36                               # 文字の絵の中の空白の番号
END = 0x80                               # 言葉の字に付ける印：その行の最後の字（ビット 7）

# ---------------------------------------------------------------------------
# 1. 色（ファミコンの色の番号。カードは黄色、LED は緑の点滅と決めた）
# ---------------------------------------------------------------------------
BACK = 0x0F                 # 画面の地の色（黒）
COLORS_BG = [               # 背景の色の組 4 つ（色 1・色 2・色 3）
    (0x00, 0x0F, 0x0F),     # 組 0：装置（灰色・差し込み口の黒・LED。LED は消えた色で始める）
    (0x28, 0x18, 0x10),     # 組 1：カード（黄色・濃い黄土色・明るい灰色。灰色は今の絵では使わない）
    (0x28, 0x30, 0x2A),     # 組 2：ラベル（黄色・白・帯の緑）。エラーの画面の字（白）もこの組
    (0x0F, 0x0F, 0x0F),     # 組 3：使っていない。色の覚えに決まらない値が残らないように、黒を書いておく
]
COLORS_SPR = (0x00, 0x30, 0x0F)   # スプライトの色の組 0（灰色＝装置の下のふち、白＝字、黒）
LED_OFF, LED_ON, LED_DIM, LED_ERR = 0x0F, 0x2A, 0x0A, 0x16   # LED：消えた・明るい緑・暗い緑・赤

# ---------------------------------------------------------------------------
# 2. 絵の部品（8×8 点。数字は色の番号 0〜3。0 は地の色）
#    同じ部品を、置く場所の色の組で使い分ける（例：全部 1 の部品は、装置では灰色、カードでは黄色）。
# ---------------------------------------------------------------------------
def same_rows(row):
    """8 段とも同じ並びの部品（縦の線など）。"""
    return [row] * 8


def bands(*parts):
    """上から「段の数, 1 段の並び」を重ねた部品（横の線など）。"""
    rows = []
    for count, row in parts:
        rows += [row] * count
    assert len(rows) == 8
    return rows


ONE, TWO = "11111111", "22222222"
# （名前, 絵, 説明）。番号は並べた順（0 から）。頭の 3 つはスプライトにも送る。最後は何も無い部品。
TILES = [
    ("SOL1", same_rows(ONE), "全部が色 1（装置の灰色・カードの黄色・スプライトの灰色）"),
    ("DBL", bands((5, ONE), (1, "01111111"), (1, "00111111"), (1, "00011111")), "装置の左下の角"),
    ("DBR", bands((5, ONE), (1, "11111110"), (1, "11111100"), (1, "11111000")), "装置の右下の角"),
    ("DTL", bands((1, "00011111"), (1, "00111111"), (1, "01111111"), (5, ONE)), "装置の左上の角"),
    ("DTR", bands((1, "11111000"), (1, "11111100"), (1, "11111110"), (5, ONE)), "装置の右上の角"),
    ("SLM", bands((4, ONE), (4, TWO)), "差し込み口（下の 4 段が黒）"),
    ("SLL", bands((4, ONE), (4, "11111122")), "差し込み口の左の端"),
    ("SLR", bands((4, ONE), (4, "22111111")), "差し込み口の右の端"),
    ("LED", bands((4, ONE), (4, "13333331")), "LED（横 6×縦 4 点が色 3）"),
    ("EDG", same_rows("11111122"), "右の 2 点が色 2（カードの右の影）"),
    ("BOT", bands((6, ONE), (2, TWO)), "下の 2 段が色 2（カードの下の影）"),
    ("LT", bands((2, ONE), (6, "33333333")), "ラベルの上の帯（上 2 段は黄色、下 6 段が色 3＝緑）"),
    ("SOL2", same_rows(TWO), "全部が色 2（ラベルの白）"),
    ("LB", bands((6, TWO), (2, ONE)), "ラベルの下の端（下 2 段は黄色）"),
    ("RCL", bands((2, "11112222"), (4, "11112211"), (2, "11112222")), "下の横長のくぼみの左の端"),
    ("RCM", bands((2, TWO), (4, ONE), (2, TWO)), "下の横長のくぼみの中"),
    ("RCR", bands((2, "22221122"), (4, "11221122"), (2, "22221122")), "下の横長のくぼみの右の端（右の影つき）"),
    ("CBL", bands((6, ONE), (1, "02222222"), (1, "00222222")), "カードの左下の角（下の影つき）"),
    ("CBR", bands((6, "11111122"), (1, "22222220"), (1, "22222200")), "カードの右下の角（影つき）"),
    ("BLANK", same_rows("00000000"), "何も無い（地の色）"),
]
T = {name: i for i, (name, _, _) in enumerate(TILES)}
SPRITE_TILES = 3            # 頭から何個をスプライトの絵にも送るか（SOL1・DBL・DBR）
SEQ = 26                    # この番号から後ろの部品は、四角の中で 1 升ごとに番号を 1 つ増やして置く。使うのは待機画面の部品だけ（gen_wait.py の ART_SEQ と同じ値）
assert len(TILES) <= SEQ    # ここの部品は、どれも番号を増やさずに置く
BLANK = T["BLANK"]
# 起動の画面で、絵の部品 0 番を置く背景の絵の番号。
# 何も無い部品が $6D 番になるように決めた：部分 boot が $2800 の画面を $6D で埋めるので、
# カードを上へ送る時に下から回り込んで見える所（$2800 の画面）が、何も無い絵になる。
BASE_BOOT = 0x6D - BLANK
assert 0x30 <= BASE_BOOT and BASE_BOOT + len(TILES) <= 0x88     # 起動の画面で使ってよい背景の絵は $30〜$87 番（設計.md 8.2）
BASE_LICENSE = 0x00         # 許諾画面の時間は $1000 から（$1000〜$128F の 41 枚の中に収める）

# ---------------------------------------------------------------------------
# 3. 四角の並べ方（部品, 桁, 段, 横の数, 縦の数）。上から順に置き、後の物が上に重なる。
# ---------------------------------------------------------------------------
# カードは横 12×縦 14 升（96×112 点）の形だが、始めから上の 8 段は装置の中に入っている事にして、下の 6 段だけを持つ。
# 隠れている金具・溝・切り欠きの絵を持たないので、約 200 バイト少なくて済む（2026-12-25）。
CARD_COL, CARD_ROW = 10, 6          # カードの左上の升（画面の桁・段）。見える 6 段は、画面の段 14〜19 に置く
CARD_ERR_UP = 8                     # エラーの画面では、これだけ上（段 6〜11。装置の下の端から出た形）に置く。8 段＝PPU の番地で $100
DRIVE_COL = 7                       # 装置の左の桁。装置は横 18×縦 4 升（144×32 点）
DRIVE_ROW = 3                       # 装置の上の段。どの場面でも同じ所に置く（読み込みの前と後で、絵が動いて見えないように）


def card(tile, col, row, w=1, h=1):
    return (T[tile], CARD_COL + col, CARD_ROW + row, w, h)


RECTS_CARD = [
    card("SOL1", 0, 8, 12, 6),      # 見える所の全体を黄色で埋める
    card("EDG", 11, 8, 1, 4),       # カードの右の影
    card("LT", 2, 8, 8, 1),         # ラベルの帯
    card("SOL2", 2, 9, 8, 2),       # ラベルの白
    card("LB", 2, 11, 8, 1),        # ラベルの下の端
    card("RCM", 1, 12, 10, 1),      # 下の横長のくぼみ
    card("BOT", 1, 13, 10, 1),      # カードの下の影
    card("RCL", 0, 12), card("RCR", 11, 12), card("CBL", 0, 13), card("CBR", 11, 13),
]
# 装置。1 つの四角は横 16 升までなので、灰色は 2 つに分ける
RECTS_DRIVE = [
    (T["SOL1"], DRIVE_COL, DRIVE_ROW, 9, 4), (T["SOL1"], DRIVE_COL + 9, DRIVE_ROW, 9, 4),
    (T["DTL"], DRIVE_COL, DRIVE_ROW, 1, 1), (T["DTR"], DRIVE_COL + 17, DRIVE_ROW, 1, 1),
    (T["DBL"], DRIVE_COL, DRIVE_ROW + 3, 1, 1), (T["DBR"], DRIVE_COL + 17, DRIVE_ROW + 3, 1, 1),
    (T["SLL"], DRIVE_COL + 2, DRIVE_ROW + 1, 1, 1), (T["SLM"], DRIVE_COL + 3, DRIVE_ROW + 1, 12, 1), (T["SLR"], DRIVE_COL + 15, DRIVE_ROW + 1, 1, 1),
    (T["LED"], DRIVE_COL + 16, DRIVE_ROW + 1, 1, 1),
]

# ---------------------------------------------------------------------------
# 4. 言葉（名前, 中身）。濁点の字は「濁点の無い字＋印」にして、濁点を 1 段上に置く
# ---------------------------------------------------------------------------
# 言葉は 設計.md 8.1 の表のとおり（上の行と下の行に分けた）
LINES = [("WCard", "ディスクカードを"), ("WInsert", "いれてください"),
         ("WPower", "でんちか　ACアダプターを"), ("WCheck", "たしかめてください"),
         ("WSideA", "Aめんを"), ("WDisk1", "1まいめの　ディスクを"),
         ("WBad", "ディスクが　よめません"), ("WRetry", "いれなおしてください"),
         ("WError", "ERROR")]           # エラーの番号の行。この 5 字の後ろ、1 字空けて、番号を 16 進 2 けたで書く
# 言葉の種類（エラーの番号, 上の行, 下の行, 出る時）。番号が無い物は、どれにも当たらない時に使う
MESSAGES = [(0x01, "WCard", "WInsert", "ディスクが無い"), (0x02, "WPower", "WCheck", "電池・AC アダプターの電気が足りない"),
            (0x07, "WSideA", "WInsert", "面が違う"), (0x08, "WDisk1", "WInsert", "ディスクの番号が違う"),
            # $20：B 面の見出しが「面 0」のディスク（手持ちの 10 本）を B 面から起動した時に出る。A 面に入れ替えれば動くので、$07 と同じ言葉にする
            (0x20, "WSideA", "WInsert", "許諾の文が読み込まれなかった"),
            (None, "WBad", "WRetry", "読めない（$21〜$28 など、ほかの全部）")]
# 濁点・半濁点の字 → （印, 元の字）。印は元の字の前に並べ、描く時に 1 段上の升に置く
VOICED = {"デ": "゛テ", "ド": "゛ト", "ダ": "゛タ", "で": "゛て", "だ": "゛た", "が": "゛か", "プ": "゜フ"}
KANA_INSERT = 16            # 仮名の頭から何個が「ディスクカードを いれてください」に要るか（゛〜さ）
# スプライトの数の決まり（1 本の線に 8 個まで）：ディスクが無い時の言葉はスプライトで出すので、1 行は 8 字まで
assert all(len(t) <= 8 for n, t in LINES if n in ("WCard", "WInsert"))
FIXED_SPRITES = 13          # いつも置くスプライトの数（合図 1 個＋装置の下のふち 12 個）


def load_glyphs():
    """字の元.txt を読み、(文字の絵の一覧, 仮名の一覧) を返す。1 つは (名前, 8 バイト)。形が決まりから外れたら止まる。"""
    parts, now, name, rows = {"font": [], "kana": []}, None, None, []
    with open(os.path.join(HERE, "字の元.txt"), encoding="utf-8") as f:
        lines = [s.rstrip("\n") for s in f]
    for s in lines:
        if len(s) == 7 and set(s) <= set("#."):
            rows.append(s)
            if len(rows) == 7:
                # 左の点がビット 7。8 列目（ビット 0）と 8 段目は、隣の字とくっつかないように空ける
                parts[now].append((name, [int(r.replace("#", "1").replace(".", "0"), 2) << 1 for r in rows] + [0]))
        elif s.startswith("["):
            now = s.strip("[]")
        elif s.startswith("= "):
            if name is not None and len(rows) != 7:
                sys.exit("段の数が 7 でない：" + name)
            name, rows = s[2:], []
        elif s and not s.startswith("#"):
            sys.exit("読めない行：" + s)
    if len(parts["font"]) != FONT_COUNT or any(parts["font"][SPACE][1]):
        sys.exit("文字の絵が 41 個でない、または空白が 0 でない")
    everything = [bytes(d) for _, d in parts["font"] + parts["kana"]]
    if len(set(everything)) != len(everything):
        sys.exit("同じ絵の字がある")
    return parts["font"], parts["kana"]


FONT, KANA = load_glyphs()
CODE = {n: i for i, (n, _) in enumerate(FONT) if len(n) == 1}
CODE["　"] = SPACE
CODE.update({n: KANA_FIRST + i for i, (n, _) in enumerate(KANA)})
assert all(data[7] == 0 for _, data in KANA), "仮名のいちばん下の段は空ける（ROM には 7 段だけ置き、SendKana が 0 を足す）"
assert max(CODE.values()) < 0x80, "字の番号は 7 ビットまで"
assert CODE["゛"] == KANA_FIRST and CODE["゜"] == KANA_FIRST + 1, "印 2 つは仮名の頭に置く"
assert all(CODE[c] < KANA_FIRST + KANA_INSERT for c in "゛ティスクカートをいれてくたさ")
BASE_ERROR = KANA_FIRST + len(KANA)     # エラーの画面で、絵の部品 0 番を置く背景の絵の番号（字と仮名のすぐ後ろ）


def line_bytes(text):
    """1 行分のバイトを返す：始まりの桁（画面 32 桁の中央）、字の番号…。最後の字は＋$80。
    濁点・半濁点の字は「印の番号、元の字の番号」の 2 バイト（印は桁を進めず、1 段上に置く）。"""
    codes = [CODE[k] for c in text for k in VOICED.get(c, c)]
    codes[-1] |= END
    # 「ERROR」は、後ろに空白 1 つと番号 2 けたを足した 8 字で中央にそろえる
    width = len(text) + (3 if text == "ERROR" else 0)
    return [(32 - width) // 2] + codes


# ---------------------------------------------------------------------------
# 5. バイトの並びに直す
# ---------------------------------------------------------------------------
def tile_bytes(rows):
    """8×8 の絵を、PPU の形の 16 バイトにする（色のビット 0 の面 8 バイト、続けてビット 1 の面 8 バイト）。"""
    plane = lambda bit: [sum(((int(c) >> bit) & 1) << (7 - i) for i, c in enumerate(r)) for r in rows]
    return plane(0) + plane(1)


def pack(data):
    """バイトの並びを短くする。出来る物は「数のバイト＋中身」の並び：
       数のビット 7 が 1 → 次の 1 バイトを（数−$80）回くり返す。ビット 7 が 0 → 次の（数）バイトをそのまま写す。
    いちばん短くなる区切り方を、後ろから順に調べて決める。"""
    n = len(data)
    best = [0] * (n + 1)            # best[i]＝i から後ろを書くのに要るバイト数
    how = [None] * (n + 1)
    for i in range(n - 1, -1, -1):
        run = 1
        while i + run < n and data[i + run] == data[i] and run < 127:
            run += 1
        choice = []
        for k in range(1, run + 1):                 # 同じ値を k 回
            choice.append((2 + best[i + k], ("run", k)))
        for k in range(1, min(127, n - i) + 1):     # k バイトをそのまま
            choice.append((1 + k + best[i + k], ("raw", k)))
        best[i], how[i] = min(choice)
    out, i = [], 0
    while i < n:
        kind, k = how[i]
        out += [0x80 | k, data[i]] if kind == "run" else [k] + list(data[i:i + k])
        i += k
    return out


def unpack(packed):
    """pack の逆（確かめ用）。"""
    out, i = [], 0
    while i < len(packed):
        c = packed[i]
        if c & 0x80:
            out += [packed[i + 1]] * (c & 0x7F)
            i += 2
        else:
            out += packed[i + 1:i + 1 + c]
            i += 1 + c
    return out


def rect_bytes(rects):
    """四角 1 つを 3 バイトにする：部品×4＋番地の上位 2 ビット、番地の下位、（縦−1）×16＋（横−1）。終わりは $FF。
    番地＝段×32＋桁（$2000 からの離れ）。"""
    out = []
    for tile, col, row, w, h in rects:
        assert 1 <= w <= 16 and 1 <= h <= 16 and tile < 0x3F
        addr = row * 32 + col
        assert 0 <= addr < 960
        out.append([tile << 2 | addr >> 8, addr & 0xFF, (h - 1) << 4 | (w - 1)])
    return out


def db(values, note=""):
    return "        .db " + ",".join("$%02X" % v for v in values) + ("   ; " + note if note else "")


def save(name, lines):
    folder = HERE if name == "check.asm" else SRC_DIR
    with open(os.path.join(folder, name), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def write_font_asm():
    """文字の絵 41 個を screen_font.asm に書く（字の形は 字の元.txt）。"""
    out = ["; ============================================================================",
           "; screen_font.asm ： 文字の絵（$E000〜$E148、329 バイト）　［部分：screen］", ";",
           "; このファイルは art/gen_art.py が、art/字の元.txt から書く（手で直さず、字の元.txt か gen_art.py を直して作り直す）。",
           "; 役割：文字 41 個の絵。ゲームが $E001 からの番地を直接読んで、自分の画面の文字に使う（50 本以上）。",
           "; 形：1 文字 8 バイト。上の段から 1 段 1 バイト、左の点がビット 7。1 が点あり（1 色）。番地＝$E001＋8×番号。",
           "; 並び（番号）：0〜9＝数字、10〜35＝A〜Z、36＝空白、37＝コンマ、38＝ピリオド、39＝ピリオドとコンマを 1 字にした物（「CO.,LTD.」で使う）、40＝丸の中に R。",
           "; 決まり：",
           ";   ・番地・並び・大きさは変えない。文字の区切りからずれた番地（$E0FF・$E122）で",
           ";     読むゲームもあるので、すき間を空けない。",
           ";   ・$E000 は 0。ここを頭にして写すゲーム（3 本）で、絵の 1 段目が空白になるため。",
           ";   ・空白（番号 36、$E121〜$E128）は 8 バイトとも 0。",
           "; 字の形（自作）：7×7 点。右の 1 列と下の 1 段は空ける。縦の線は 2 点、横の線は 1 点。",
           ";   輪になる字は左上と右下を四角く残し、右上と左下だけを落とす「葉の形」にそろえた。",
           "; ============================================================================", "",
           "        .at $E000", "FontPad:", "        .db $00", "", "        .at $E001", "Font:"]
    for i, (name, data) in enumerate(FONT):
        out.append(db(data, "%2d ＝ %s（$%04X）" % (i, name, 0xE001 + 8 * i)))
    save("screen_font.asm", out)


def write_art_asm():
    """絵・並べ方・色・仮名・言葉を screen_art.asm に書き、(まとまりの名前, バイト数) の一覧を返す。"""
    sizes = []
    out = ["; ============================================================================",
           "; screen_art.asm ： 起動の画面の絵と言葉（$FC00〜$FFF5、1,014 バイト）　［部分：screen］", ";",
           "; 置く物：絵の部品 %d 個（短くした形）・四角の並べ方・色と属性・仮名 %d 字・言葉。" % (len(TILES), len(KANA)),
           "; 絵・字・言葉は全部自作。会社のロゴ・実在のゲームの人物や物は使わない。本物の BIOS の絵・字は入っていない。",
           "; このファイルは gen_art.py が書く（手で直さず、gen_art.py を直して作り直す）。使い方の細かい所は「動き.md」。",
           "; ============================================================================", "",
           "; ---- 値の名前（ROM には置かない） ---------------------------------------------",
           "ART_TILES       = %-3d             ; 絵の部品の数（背景へ送る数）" % len(TILES),
           "ART_SPR_TILES   = %-3d             ; そのうち、頭から何個をスプライトの絵（$0000〜）にも送るか" % SPRITE_TILES,
           "ART_BLANK       = %-3d             ; 何も無い部品の番号" % BLANK,
           "ART_SEQ         = %-3d             ; この番号から後ろの部品は、四角の中で 1 升書くごとに番号を 1 つ増やす（待機画面の部品だけが使う）" % SEQ,
           "ART_BASE_BOOT   = $%02X             ; 起動の画面で、部品 0 番を置く背景の絵の番号（PPU の $%04X〜$%04X）"
           % (BASE_BOOT, 0x1000 + BASE_BOOT * 16, 0x1000 + (BASE_BOOT + len(TILES)) * 16 - 1),
           ";                                   何も無い部品が $6D 番になる。$2800 の画面は $6D で埋めてあるので、回り込んでも何も出ない",
           "ART_BASE_LIC    = $%02X             ; 許諾画面の時間で、部品 0 番を置く絵の番号（PPU の $1000 から %d 枚）" % (BASE_LICENSE, len(TILES)),
           "ART_BASE_ERR    = $%02X             ; エラーの画面で、部品 0 番を置く絵の番号（48 番から置く仮名 %d 個のすぐ後ろ。PPU の $%04X〜$%04X）"
           % (BASE_ERROR, len(KANA), 0x1000 + BASE_ERROR * 16, 0x1000 + (BASE_ERROR + len(TILES)) * 16 - 1),
           "ART_FIXED_SPR   = %-3d             ; いつも置くスプライトの数（ArtSprites の個数）" % FIXED_SPRITES,
           "ART_COLOR_BACK  = $%02X             ; 地の色" % BACK,
           "ART_LED_OFF     = $%02X             ; LED：消えている" % LED_OFF,
           "ART_LED_ON      = $%02X             ; LED：明るい緑" % LED_ON,
           "ART_LED_DIM     = $%02X             ; LED：暗い緑（点滅の暗い方）" % LED_DIM,
           "ART_LED_ERR     = $%02X             ; LED：赤（エラー）" % LED_ERR,
           "KANA_FIRST      = %-3d             ; 仮名の最初の字の番号（文字の絵は 0〜40。41〜47 は使わない）" % KANA_FIRST,
           "KANA_COUNT      = %-3d             ; 仮名の数" % len(KANA),
           "KANA_INSERT     = %-3d             ; 頭から何個が「ディスクカードを いれてください」に要るか（スプライトの絵へ送る数）" % KANA_INSERT,
           "KANA_MARKS      = %-3d             ; 仮名の頭から何個が、1 段上に置く印か（゛と゜）" % 2,
           "", "        .at $FC00", ""]

    # --- 絵の部品 ---
    out += ["; ---- 絵の部品（8×8 点、2 ビットの色。1 個は PPU の形で 16 バイト：色のビット 0 の面 8 段、続けてビット 1 の面 8 段） ----",
            "; 短くした形：「数のバイト＋中身」の並び。",
            ";   数のビット 7 が 1 → 次の 1 バイトを（数−$80）回 PPU へ書く。",
            ";   数のビット 7 が 0 → 次の（数）バイトをそのまま PPU へ書く。",
            ";   数が $00 → ひと区切りの終わり。",
            "; 区切りは 2 つ：頭の %d 個（スプライトにも送る分）の後と、全部の後。背景へ送る時は、続けて 2 区切りを読む。" % SPRITE_TILES,
            "; 元に戻すと %d×16＝%d バイト。くり返しは部品の境目をまたぐので、行と部品は対応しない。" % (len(TILES), 16 * len(TILES)),
            "ArtTiles:"]
    total = 0
    for first, last in ((0, SPRITE_TILES), (SPRITE_TILES, len(TILES))):     # 区切りごとに、部品の境目を気にせず続けて詰める
        raw = sum((tile_bytes(rows) for _, rows, _ in TILES[first:last]), [])
        packed = pack(raw)
        assert unpack(packed) == raw
        for i, (name, _, note) in enumerate(TILES[first:last], first):
            out.append("; %2d %-5s %s" % (i, name, note))
        for i in range(0, len(packed), 16):
            out.append(db(packed[i:i + 16]))
        out.append(db([0], "区切りの終わり"))
        total += len(packed) + 1
    sizes.append(("絵の部品 %d 個" % len(TILES), total))

    # --- 四角の並べ方 ---
    out += ["", "; ---- 四角の並べ方（画面は消してある時に、$2000 の画面へ直に書く） ----",
            "; 1 つ 3 バイト：部品の番号×4＋番地の上位 2 ビット、番地の下位、（縦の升−1）×16＋（横の升−1）。$FF で終わり。",
            "; 番地＝段×32＋桁（$2000 からの離れ）。書く値は、部品の番号＋絵の番号の始まり（ART_BASE_BOOT・ART_BASE_LIC・ART_BASE_ERR のどれか）。",
            "; 上から順に書く（後の四角が、前の四角の上に重なる）。",
            "; 部品の番号が ART_SEQ 以上の四角は、1 升書くごとに番号を 1 つ増やす（待機画面の部品だけ。ここの四角には無い）。"]
    name_of = [n for n, _, _ in TILES]

    def write_rects(label, rects, note):
        """四角の並べ方 1 組を、説明を付けて out に足す。"""
        out.extend(["; " + note, label + ":"])
        for (tile, col, row, w, h), b in zip(rects, rect_bytes(rects)):
            out.append(db(b, "%-5s 桁 %2d 段 %2d 横 %2d 縦 %2d" % (name_of[tile], col, row, w, h)))
        out.append(db([0xFF], "終わり"))
        sizes.append((label, 3 * len(rects) + 1))

    write_rects("ArtRectsDrive", RECTS_DRIVE, "装置（横 18×縦 4 升。左上は桁 %d・段 %d）。どの場面でも使う" % (DRIVE_COL, DRIVE_ROW))
    write_rects("ArtRectsCard", RECTS_CARD, "カードの見えている下の 6 段（左上は桁 %d・段 %d）。起動の画面だけ" % (CARD_COL, CARD_ROW + 8))

    # --- 色と属性 ---
    pal = []
    for c in COLORS_BG:
        pal += [BACK] + list(c)
    # カードの属性 8 バイト（桁 8〜23）。段 14・15 と 16・17 がラベル（組 2。両端の 2 升は組 1）、段 18・19 は組 1。
    # 装置のふちと同じ升になる上半分と、桁 8・9 は組 0 のままにする（エラーの画面では、その升に装置の下のふちが来るため）
    text_attr, card_attr = 0xAA, ([0x40, 0xA0, 0xA0, 0x10], [0x55, 0x5A, 0x5A, 0x55])
    out += ["", "; ---- 色と属性（VramStructWrite の形：番地の上位・下位・長さ〈ビット 6＝同じ値で埋める〉・データ。$FF で終わり） ----",
            "; 属性は、画面を作る時に VramStructWrite で書く。起動の画面と許諾画面は ArtPalette の 16 バイトのすぐ後ろから、エラーの画面は ArtErrAttr。",
            "; 色は、帰線の間にだけ書く決まりなので、screen.asm が中身（ArtPalette の 16 バイトと、ArtPalSpr の 3 バイト）を直に書く。",
            "; ArtPalSpr・ArtPalAttr の頭の 3 バイトは render.py が見本を描く時に使う。",
            "; 属性は、書かない所は 0（組 0＝装置）のまま（VramFill の Y＝0）。",
            "; 色の組：背景 0＝装置（灰・黒・LED）、1＝カード（黄・黄土・灰。灰は使わない）、2＝ラベルと字（黄・白・緑）、3＝絵では使わない（黒。$3F0F だけは起動の画面で赤）",
            ";         スプライト 0＝（灰・白・黒）。LED の色は $3F03。",
            "ArtPalSpr:",
            db([0x3F, 0x11, 0x03] + list(COLORS_SPR), "$3F11 から 3 バイト：スプライトの組 0（灰＝装置の下のふち、白＝字、黒）"),
            "ArtPalAttr:",
            db([0x3F, 0x00, len(pal)], "$3F00 から %d バイトを写す" % len(pal)),
            "ArtPalette:"]
    for k in range(0, len(pal), 4):
        out.append(db(pal[k:k + 4], "背景の組 %d" % (k // 4)))
    sizes.append(("スプライトの色", 6))
    attr = [([0x23, 0xDA, 0x04] + card_attr[0], "$23DA から 4 バイト：画面の段 12〜15。カードは段 14 から"),
            ([0x23, 0xE2, 0x04] + card_attr[1], "$23E2 から 4 バイト：段 16〜19"),
            ([0xFF], "終わり")]
    out += [db(b, note) for b, note in attr]
    sizes.append(("色と属性", 3 + len(pal) + sum(len(b) for b, _ in attr)))
    err = [([0x23, 0xCA, 0x04] + card_attr[0], "$23CA から 4 バイト：段 4〜7。カードは段 6 から"),
           ([0x23, 0xD2, 0x04] + card_attr[1], "$23D2 から 4 バイト：段 8〜11"),
           ([0x23, 0xEA, 0x44, 0xA0], "$23EA から 4 バイト：下半分（段 22・23）は字（組 2）"),
           ([0x23, 0xF2, 0x44, text_attr], "$23F2 から 4 バイト：字（組 2）"),
           ([0xFF], "終わり")]
    out += ["; エラーの画面の属性。カードは起動の画面より 8 段上で、字を出す段は白の出る組 2 にする", "ArtErrAttr:"]
    out += [db(b, note) for b, note in err]
    sizes.append(("エラーの画面の属性", sum(len(b) for b, _ in err)))
    # エラーの画面のカードは、色の表より後ろに置く。前に置くと、ArtPalette が 256 バイトの境目をまたぐ（下の検査）
    write_rects("ArtRectsErr", [(t, c, r - CARD_ERR_UP, w, h) for t, c, r, w, h in RECTS_CARD],
                "エラーの画面のカード。ArtRectsCard と同じ物を %d 段上に置く" % CARD_ERR_UP)

    # --- いつも置くスプライト ---
    # 合図（スプライト 0）：装置の LED の桁（横 184〜191）。背景の後ろ側に置くので見えないが、背景と重なった線で合図が出る。
    #   縦は「切り替える線（差し込み口のすぐ下の 40）−9」。合図は、切り替える線の 8 本上で出る。
    # 下のふち：差し込み口より下の 16 本の線（40〜55）の、カードが通らない左右。背景と同じ絵を同じ所に重ねておく。
    spr = [(31, T["SOL1"], 0x20, 184, "合図（スプライト 0）。背景の後ろ側（$20）")]
    for y, row in ((39, "上の段"), (47, "下の段")):
        for x in (56, 64, 72, 176, 184, 192):
            tile = "DBL" if (y, x) == (47, 56) else "DBR" if (y, x) == (47, 192) else "SOL1"
            spr.append((y, T[tile], 0, x, "下のふち %s 横 %d" % (row, x)))
    assert len(spr) == FIXED_SPRITES and all(t < SPRITE_TILES for _, t, _, _, _ in spr)
    out += ["", "; ---- いつも置くスプライト %d 個（起動の画面。$0200 からの下書きの頭に、このまま写す） ----" % len(spr),
            "; 1 個 4 バイト：縦（出る線は＋1）、絵の番号、属性、横。色の組は 0（色 1＝灰色）。",
            "ArtSprites:"]
    out += [db([y, t, a, x], note) for y, t, a, x, note in spr]
    sizes.append(("いつも置くスプライト", 4 * len(spr)))

    # --- 仮名 ---
    out += ["", "; ---- 仮名の絵（1 字 7 バイト、1 色。上の段から、左の点がビット 7。8 段目はどの字も空白なので、SendKana が 0 を足す） ----",
            "; 字の番号：0〜40＝文字の絵（$E001 から。36＝空白）、%d〜%d＝この仮名。" % (KANA_FIRST, KANA_FIRST + len(KANA) - 1),
            "; PPU へ送る時は、ビット 0 の面を 0、ビット 1 の面をこの字にする（色 2＝白で出る）。",
            "; 濁点「゛」（%d 番）と半濁点「゜」（%d 番）は字の中に入れず、別の字にして 1 段上の升に置く。" % (CODE["゛"], CODE["゜"]),
            "Kana:"]
    for i, (name, data) in enumerate(KANA):
        out.append(db(data[:7], "%d ＝ %s" % (KANA_FIRST + i, name)))
    sizes.append(("仮名 %d 字" % len(KANA), 7 * len(KANA)))

    # --- 言葉 ---
    lines = {n: line_bytes(t) for n, t in LINES}
    out += ["", "; ---- 言葉（1 行ずつ） ----",
            "; 1 バイト目＝始まりの桁（0〜31。中央にそろえてある）。続きが字：下 7 ビット＝字の番号、ビット 7＝この行の最後の字。",
            "; 字の番号が印（%d・%d 番）の時は、今の桁の 1 段上に置いて、桁を進めない（次の字が、その真下に来る）。" % (CODE["゛"], CODE["゜"]),
            "; 言葉は 設計.md 8.1 の表のとおり。",
            "Words:"]
    for name, text in LINES:
        out += [name + ":", db(lines[name], text)]
    sizes.append(("言葉", sum(map(len, lines.values()))))
    out += ["", "; エラーの番号から言葉の種類を選ぶ表。X＝0 から順に番号を探し、X が種類。どれとも違えば、最後の種類（読めない）。",
            "; ディスクが無い時の画面は、番号を探さずに種類 0 を使う。", "WordCodes:",
            db([m[0] for m in MESSAGES if m[0] is not None], "ディスク無し、電気、面、ディスクの番号、許諾の文"),
            "; 種類ごとの上の行と下の行。Words からの離れ（1 バイト）で持つ。", "WordTop:"]
    out += ["        .db %s-Words   ; %d：%s" % (top.ljust(7), i, when) for i, (_, top, _, when) in enumerate(MESSAGES)]
    out += ["WordBottom:"]
    out += ["        .db %s-Words   ; %d" % (bottom.ljust(7), i) for i, (_, _, bottom, _) in enumerate(MESSAGES)]
    out += ["ArtEnd:                                ; ここまでが中身。$FFF5 までは空き"]
    sizes.append(("番号と行の表", len(MESSAGES) - 1 + 2 * len(MESSAGES)))
    save("screen_art.asm", out)
    return sizes


def assemble_and_check(sizes):
    """2 つの .asm を組み立てて、番地・大きさ・中身を確かめる。合わなければ止まる。"""
    save("check.asm", ["; 確かめ用：絵と字の 2 つのファイルだけを組み立てる（gen_art.py と render.py が使う）",
                       "        .gapfill $00", '        .include "../src/screen_font.asm"', '        .include "../src/screen_art.asm"'])
    sys.path.insert(0, ASM_DIR)
    from asm6502 import assemble
    r = assemble(os.path.join(HERE, "check.asm"))
    if r.warnings:
        sys.exit("アセンブラーの注意：" + "；".join(r.warnings))
    rom, lab = r.rom, r.labels
    at = lambda a, n: list(rom[a - 0xE000:a - 0xE000 + n])
    # 色の表：LDA ArtPalette,X で 16 個読む。256 バイトの境目をまたぐと 1 回ごとに 1 サイクル延び、画面の処理の長さ
    # （screen.asm の LICENSE_VBLANK_TIME）が変わって、ゲームへ渡す時刻がずれるので、またがない事を確かめる
    assert lab["ArtPalette"] >> 8 == lab["ArtPalette"] + 15 >> 8, "ArtPalette が 256 バイトの境目をまたいでいる"
    # 文字の絵：番地・$E000 の 0・空白の 0
    assert lab["Font"] == 0xE001 and at(0xE000, 1) == [0] and at(0xE121, 8) == [0] * 8
    for i, (_, data) in enumerate(FONT):
        assert at(0xE001 + 8 * i, 8) == data
    # 絵と言葉：範囲に収まるか
    used = lab["ArtEnd"] - ART_START
    room = ART_END + 1 - ART_START
    if lab["ArtTiles"] != ART_START or lab["ArtEnd"] > ART_END + 1:
        sys.exit("絵と言葉が範囲に収まらない：%d／%d バイト" % (used, room))
    if sum(n for _, n in sizes) != used:
        sys.exit("数えた大きさと組み立てた大きさが違う")
    # 208 番のゲームが見る $F73F はこの範囲の外。$FFF6 から先（版の印・ベクター）にも掛からない
    print("文字の絵：$E000〜$E148、329 バイト（41 字）")
    for name, n in sizes:
        print("  %-28s %4d バイト" % (name, n))
    print("絵と言葉：$FC00〜$%04X、%d／%d バイト（空き %d）" % (lab["ArtEnd"] - 1, used, room, room - used))
    return r


if __name__ == "__main__":
    write_font_asm()
    assemble_and_check(write_art_asm())
