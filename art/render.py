# -*- coding: utf-8 -*-
"""起動の画面の見本を描く道具（互換 BIOS の部分 screen 用）。

役割：screen_art.asm と screen_font.asm を組み立てた後の「バイトの並び」と、「動き.md」に書いた決まりだけから、
      ファミコンの画面（256×240 点）を 1 フレームずつ描く。6502 で書く処理の、Python の見本を兼ねる。
      作る物：見本_全部の場面.gif（1 秒 50 コマ。長さは実物どおり）、見本_60fps.mp4（1 秒 60 コマ。ffmpeg が有る時だけ）、
              一覧.png（場面を 2 倍で並べた物）、比べ.png（下絵と並べた物）
呼び方：PYTHONDONTWRITEBYTECODE=1 python render.py 書く場所（先に gen_art.py を動かしておく。ほかに Pillow と numpy が要る）
絵の元（gen_art.py の中の表）は読まない。読むのは、組み立てた ROM と、その名前の番地だけ。
関数の名前は、設計.md の入口の名前（ScreenInit など）に合わせてある。
ディスクが無い時の画面（看板・猫と犬）は、ここでは描かない（処理は src/screen_wait.asm、絵は gen_wait.py）。
"""
import os
import shutil
import subprocess
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ASM_DIR = os.path.join(HERE, "..", "tools")                             # アセンブラー（読むだけ）
OUT = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else HERE   # 絵と動画を書く所
JP_FONT = "C:/Windows/Fonts/meiryo.ttc"                                # 場面の名前を書く字（読むだけ。無ければ Pillow の字を使う）

sys.path.insert(0, ASM_DIR)
from asm6502 import assemble                                            # noqa: E402
from local_settings import setting                                      # noqa: E402

FFMPEG = setting("ffmpeg") or shutil.which("ffmpeg") or ""              # 動画にする道具（無ければ MP4 は作らない）
REFERENCE_ART = setting("reference_art") or ""                          # 元の絵（比べるためだけに読む。無ければ、比べる絵は作らない）

RESULT = assemble(os.path.join(HERE, "check.asm"))
ROM, LAB, CON = RESULT.rom, RESULT.labels, RESULT.constants


def rom(addr):
    """ROM の 1 バイトを読む（番地は $E000〜$FFFF）。"""
    return ROM[addr - 0xE000]


# ファミコンの色の番号 → 画面の色（RGB）。エミュレーターごとに少し違うので、目安。よく使われている色の表の 1 つ
NES_RGB = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in (
    "747474 24188C 0000A8 44009C 8C0074 A80010 A40000 7C0800 402C00 004400 005000 003C14 183C5C 000000 000000 000000 "
    "BCBCBC 0070EC 2038EC 8000F0 BC00BC E40058 D82800 C84C0C 887000 009400 00A800 009038 008088 000000 000000 000000 "
    "FCFCFC 3CBCFC 5C94FC CC88FC F478FC FC74B4 FC7460 FC9838 F0BC3C 80D010 4CDC48 58F898 00E8D8 787878 000000 000000 "
    "FCFCFC A8E4FC C4D4FC D4C8FC FCC4FC FCC4D8 FCBCB0 FCD8A8 FCE4A0 E0FCA0 A8F0BC B0FCCC 9CFCF0 C4C4C4 000000 000000"
).split()]

# ---------------------------------------------------------------------------
# 動き.md の数値（6502 で書く時も同じ値を使う）
# ---------------------------------------------------------------------------
SLOT_LINE = 40          # 差し込み口のすぐ下の線（画面の縦の位置）。ここより上は動かさない。切り替える線は、いつもここ
CARD_START = 72         # 始めの送った点の数。カードの見える所は段 14（線 112）に置いてあり、112−72＝40 で差し込み口の線に来る
CARD_STEP = 2           # 差し込む速さ（1 フレームに 2 点）
CARD_LAST = CARD_START + 16 * CARD_STEP     # 104。ここまで来たら、入り切った事にする
CARD_IN = 120           # 入り切った時の、上へ送った点の数
HIT_BEFORE = 8          # スプライト 0 の合図は、切り替える線の 8 本上で出す（合図から切り替えまでの待ちが、いつも同じ長さになる）
ROW_TEXT1, ROW_TEXT2, ROW_ERROR = 23, 25, 27     # 言葉の上の行・下の行・エラーの番号の行（画面の段）
COL_NUMBER = 18         # エラーの番号（16 進 2 けた）の桁。「ERROR」（桁 12〜16）の後ろ、1 字空けた所
HIDE_Y = 0xF4           # スプライトを画面の外に出す時の縦の値


class Machine:
    """PPU の覚え（絵・画面・色・スプライトの表）と、部分 screen が使う RAM を持つ。"""

    def __init__(self):
        self.vram = bytearray(0x4000)        # $0000〜$1FFF 絵、$2000〜 画面、$3F00〜 色
        # 電源を入れた時の絵の覚えは決まっていないので、わざと点だらけにしておく（消し忘れが絵に出るように）
        self.vram[0:0x2000] = bytes((i * 37 + 11) & 0xFF for i in range(0x2000))
        self.oam = bytearray([HIDE_Y] * 256)     # PPU の中のスプライトの表
        self.oam_buf = bytearray([HIDE_Y] * 256)  # $0200〜$02FF の下書き
        self.addr = 0
        self.show_bg = self.show_spr = False
        self.split = None                    # (線, 画面の何本目から出すか)。線の切り替えをしない時は None
        self.ram = {}                        # 部分 screen の変数（名前 → 値）
        self.sprite_hits = 0                 # スプライト 0 と背景が重なった回数（確かめ用）

    # ---- PPU へ書く（6502 の $2006・$2007 と同じ順で使う） ----
    def set_addr(self, addr):
        self.addr = addr & 0x3FFF

    def put(self, value):
        a = self.addr
        if a >= 0x3F00:
            a = 0x3F00 | (a & 0x1F)
            if a & 0x13 == 0x10:             # $3F10・$3F14… は $3F00・$3F04… と同じ所
                a &= 0x3F0F
        self.vram[a] = value
        self.addr = (self.addr + 1) & 0x3FFF

    # ---- BIOS の公開の処理のまね（部分 vram が作る物。ここでは結果だけ同じにする） ----
    def VramFill(self, high, value, attr):
        """$2000 か $2800 の画面を value で、属性を attr で埋める。"""
        base = high << 8
        self.vram[base:base + 0x3C0] = bytes([value]) * 0x3C0
        self.vram[base + 0x3C0:base + 0x400] = bytes([attr]) * 0x40

    def VramStructWrite(self, src):
        """記録の並び（番地の上位・下位・長さ〈ビット 6＝同じ値で埋める〉・データ）を、$80 以上の印まで書く。"""
        while rom(src) < 0x80:
            self.set_addr(rom(src) << 8 | rom(src + 1))
            ctrl = rom(src + 2)
            assert not ctrl & 0x80, "32 ずつ進む形は使わない"
            count = (ctrl & 0x3F) or 64
            src += 3
            for k in range(count):
                self.put(rom(src if ctrl & 0x40 else src + k))
            src += 1 if ctrl & 0x40 else count

    # ---- 部分 screen が自分で持つ小さな処理（6502 で書く物） ----
    def unpack(self, src):
        """絵の部品の短くした形を、ひと区切り（$00 まで）PPU へ書く。続きの番地を返す。"""
        while True:
            c = rom(src)
            src += 1
            if c == 0:
                return src
            if c & 0x80:                      # 次の 1 バイトを（数−$80）回
                for _ in range(c & 0x7F):
                    self.put(rom(src))
                src += 1
            else:                             # 次の（数）バイトをそのまま
                for _ in range(c):
                    self.put(rom(src))
                    src += 1

    def draw_rects(self, src, base):
        """四角の並べ方を $FF まで読んで、$2000 の画面へ書く。base＝絵の番号の始まり。"""
        while rom(src) != 0xFF:
            tile = (rom(src) >> 2) + base
            addr = (rom(src) & 3) << 8 | rom(src + 1)
            w, h = (rom(src + 2) & 15) + 1, (rom(src + 2) >> 4) + 1
            step = 1 if tile - base >= CON["ART_SEQ"] else 0   # 金具の部品は、1 升ごとに番号を 1 つ増やす
            for j in range(h):
                self.set_addr(0x2000 + addr + 32 * j)
                for _ in range(w):
                    self.put(tile)
                    tile += step
            src += 3

    def upload_glyphs(self, src, count, size=8):
        """1 色の字の絵（1 個 size バイト。7 なら 8 段目は 0）を count 個、今の PPU の番地へ送る（ビット 0 の面は 0、ビット 1 の面が字。色 2 で出る）。"""
        for i in range(count):
            for _ in range(8):
                self.put(0)
            for k in range(8):
                self.put(rom(src + size * i + k) if k < size else 0)

    def word(self, label_offset, row):
        """言葉 1 行を読み、置く物の一覧 [(字の番号, 桁, 段)…] を返す。印（゛゜）は桁を進めず、1 段上に置く。"""
        p = LAB["Words"] + label_offset
        col, out = rom(p), []
        while True:
            p += 1
            code = rom(p) & 0x7F
            if CON["KANA_FIRST"] <= code < CON["KANA_FIRST"] + CON["KANA_MARKS"]:
                out.append((code, col, row - 1))                # 印：今の桁の 1 段上。桁はそのまま
            else:
                out.append((code, col, row))
                col += 1
            if rom(p) & 0x80:
                return out


M = None  # 今の機械（下の関数が使う）

# ===========================================================================
# 起動の画面（読み込みの前）：ScreenInit・ScreenVblank・ScreenFrame
# ===========================================================================
def ScreenInit():
    """画面は消えている。絵・画面・色・スプライトの下書きを作る。"""
    r = M.ram
    base = CON["ART_BASE_BOOT"]
    M.VramFill(0x20, base + CON["ART_BLANK"], 0)                 # 部分 boot が $24 で埋めた画面を、何も無い絵で埋め直す
    M.set_addr(0x0000)
    M.unpack(LAB["ArtTiles"])                                    # 頭の 3 個をスプライトの絵 0〜2 へ
    M.upload_glyphs(LAB["Kana"], CON["KANA_INSERT"], 7)          # 仮名の頭 16 個をスプライトの絵 3〜18 へ
    M.set_addr(0x1000 + 16 * base)
    M.unpack(M.unpack(LAB["ArtTiles"]))                          # 全部（2 区切り）を背景の絵へ
    M.draw_rects(LAB["ArtRectsDrive"], base)
    M.draw_rects(LAB["ArtRectsCard"], base)
    M.VramStructWrite(LAB["ArtPalSpr"])                          # スプライトの色 → 背景の色 → 属性
    r.update(POS=CARD_START, LEDT=0, LED=CON["ART_LED_OFF"], HIDE=0)
    M.oam_buf[:] = bytes([HIDE_Y]) * 256
    fixed_sprites()


def fixed_sprites():
    """いつも置くスプライト 13 個（合図と、装置の下のふち）を、下書きの頭に写す。"""
    n = 4 * CON["ART_FIXED_SPR"]
    M.oam_buf[0:n] = bytes(rom(LAB["ArtSprites"] + k) for k in range(n))


def ScreenVblank():
    """帰線の間：LED の色と、カードの色（見せる・隠す）を書き、スプライトの表を送る。"""
    r = M.ram
    M.set_addr(0x3F03)
    M.put(r["LED"])                                              # $3F03：LED
    M.put(CON["ART_COLOR_BACK"])                                 # $3F04（地の色のまま）
    for k in range(5, 12):                                       # $3F05〜$3F0B：カードとラベルの色。隠す時は全部を地の色に
        M.put(CON["ART_COLOR_BACK"] if r["HIDE"] else rom(LAB["ArtPalette"] + k))
    M.oam[:] = M.oam_buf                                         # SpriteDMA


def ScreenFrame(boot_left):
    """次のフレームの絵を決める。始めに、今のフレームの線の切り替えをする。ディスクは、いつも有る事にする。"""
    r = M.ram
    # (1) 今のフレーム：カードが入り切るまで、スプライト 0 の合図を待って、差し込み口から下の縦の位置を変える
    pos = r["POS"]
    M.split = (SLOT_LINE, SLOT_LINE + pos) if pos < CARD_IN else None      # その線から、画面の（線＋送った数）本目を出す
    fixed_sprites()                                              # 毎フレーム置き直す（最後の周で隠した後に抜かれても、合図が出るように）
    # (2) 次のフレーム
    if pos < CARD_IN:                                            # 差し込み中：2 点ずつ上へ
        pos += CARD_STEP
        if pos == CARD_LAST:                                     # これより先は、カードの下の端がふちの中に来て、ふちが欠けて見える
            pos = CARD_IN
        r["LEDT"] = 0
    else:                                                        # 入っている：点滅の時計を進める
        r["LEDT"] = (r["LEDT"] + 1) & 0xFF
    if pos == CARD_IN:                                           # 入った：カードの色を隠し、LED を付ける
        r["HIDE"] = 1
        bright = (r["LEDT"] & 0x10) == 0 or boot_left < 4         # 16 フレームごとに明るい・暗い。終わりの 3 フレームは必ず明るい
        r["LED"] = CON["ART_LED_ON"] if bright else CON["ART_LED_DIM"]
    r["POS"] = pos
    if boot_left == 1:                                           # 設計の決まり：最後の周の前に、スプライトを全部画面の外へ
        M.oam_buf[:] = bytes([HIDE_Y]) * 256


# ===========================================================================
# 許諾画面の時間：LicenseInit・LicenseVblank・LicenseFrame
# ===========================================================================
def LicenseInit():
    """画面は消えている。起動の画面でカードが入った後と同じ、装置だけの絵を作る。"""
    r = M.ram
    base = CON["ART_BASE_LIC"]
    M.VramFill(0x20, base + CON["ART_BLANK"], 0)
    M.set_addr(0x1000 + 16 * base)
    M.unpack(M.unpack(LAB["ArtTiles"]))
    M.draw_rects(LAB["ArtRectsDrive"], base)                     # カードは置かない
    M.VramStructWrite(LAB["ArtPalAttr"])
    r.clear()
    r.update(LICT=0)
    M.split = None


def LicenseVblank():
    """帰線の間：LED の色だけを書く。16 フレームごとに明るい・暗い（始めは明るい＝読み込みの直前と同じ）。"""
    M.set_addr(0x3F03)
    M.put(CON["ART_LED_ON"] if (M.ram["LICT"] & 0x10) == 0 else CON["ART_LED_DIM"])


def LicenseFrame():
    """フレームを数えるだけ。"""
    M.ram["LICT"] = (M.ram["LICT"] + 1) & 0xFF


# ===========================================================================
# エラーの画面：ErrorInit
# ===========================================================================
def ErrorInit(code):
    base = CON["ART_BASE_ERR"]
    M.VramFill(0x20, base + CON["ART_BLANK"], 0)
    M.set_addr(0x1000)
    M.upload_glyphs(0xE001, CON["KANA_FIRST"])                   # 文字の絵 41 個 → 絵の番号 0〜40（続く 7 個は使わない）
    M.upload_glyphs(LAB["Kana"], CON["KANA_COUNT"], 7)           # 仮名 → 絵の番号 48〜（字の番号と同じになる）
    M.set_addr(0x1000 + 16 * base)
    M.unpack(M.unpack(LAB["ArtTiles"]))
    M.draw_rects(LAB["ArtRectsDrive"], base)
    M.draw_rects(LAB["ArtRectsErr"], base)                       # カードは、起動の画面より 8 段上（装置の下の端から出た形）
    M.VramStructWrite(LAB["ArtErrAttr"])                         # 属性
    M.set_addr(0x3F00)                                           # 色 16 個。$3F03（LED）だけは赤
    for k in range(16):
        M.put(CON["ART_LED_ERR"] if k == 3 else rom(LAB["ArtPalette"] + k))
    codes = LAB["WordTop"] - LAB["WordCodes"]                    # 番号の数（番号の表の大きさ）
    kind = codes                                                 # 番号の表を後ろから探す。無ければ最後の種類（読めない）
    for x in range(codes - 1, -1, -1):
        if rom(LAB["WordCodes"] + x) == code:
            kind = x
    items = M.word(rom(LAB["WordTop"] + kind), ROW_TEXT1) + M.word(rom(LAB["WordBottom"] + kind), ROW_TEXT2)
    items += M.word(LAB["WError"] - LAB["Words"], ROW_ERROR)
    assert rom(LAB["WError"]) + 6 == COL_NUMBER
    items += [(code >> 4, COL_NUMBER, ROW_ERROR), (code & 15, COL_NUMBER + 1, ROW_ERROR)]   # 番号（16 進 2 けた。字の番号 0〜15 がそのまま 0〜9・A〜F）
    for tile, col, row in items:                                 # 背景に書く。字の番号がそのまま絵の番号
        M.set_addr(0x2000 + 32 * row + col)
        M.put(tile)
    M.split = None


# ===========================================================================
# 画面を描く（PPU のまね）
# ===========================================================================
def tile_pixels(table, n):
    """絵の覚えから、n 番の 8×8 点（色の番号 0〜3）を作る。"""
    a = table + 16 * n
    p0 = np.unpackbits(np.frombuffer(bytes(M.vram[a:a + 8]), np.uint8)).reshape(8, 8)
    p1 = np.unpackbits(np.frombuffer(bytes(M.vram[a + 8:a + 16]), np.uint8)).reshape(8, 8)
    return p0 + 2 * p1


def screen_plane(base):
    """$2000（または $2800）の画面 1 枚を、色の置き場の番号（組×4＋色。色 0 は 0）の 240×256 にする。"""
    out = np.zeros((240, 256), np.uint8)
    for row in range(30):
        for col in range(32):
            px = tile_pixels(0x1000, M.vram[base + 32 * row + col])
            attr = M.vram[base + 0x3C0 + (row // 4) * 8 + col // 4]
            group = attr >> (((row // 2) & 1) * 4 + ((col // 2) & 1) * 2) & 3
            out[8 * row:8 * row + 8, 8 * col:8 * col + 8] = np.where(px > 0, group * 4 + px, 0)
    return out


def render():
    """今の機械の状態を 1 フレーム描いて、RGB の絵（256×240）を返す。"""
    colors = np.array([NES_RGB[M.vram[0x3F00 + (i if i & 3 else 0)] & 0x3F] for i in range(32)], np.uint8)
    if not M.show_bg:
        return Image.fromarray(np.broadcast_to(colors[0], (240, 256, 3)).copy())
    tall = np.vstack([screen_plane(0x2000), screen_plane(0x2800)])     # 下へ回り込むと $2800 の画面が出る
    view = tall[:240].copy()
    if M.split:
        line, first = M.split
        view[line:] = tall[first:first + 240 - line]
    opaque = view > 0
    if M.show_spr:
        per_line = np.zeros(262, int)
        # スプライト 0 と背景が重なる最初の線（線の切り替えの合図）を調べる
        y0, x0 = M.oam[0] + 1, M.oam[3]
        both = (tile_pixels(0, M.oam[1]) > 0) & opaque[y0:y0 + 8, x0:x0 + 8] if y0 < 232 else np.zeros((8, 8), bool)
        hit = y0 + int(np.argmax(both.any(axis=1))) if both.any() else None
        if hit is not None:
            M.sprite_hits += 1
        if M.split and hit != M.split[0] - HIT_BEFORE:
            raise SystemExit("線を切り替えるフレームで、スプライト 0 の合図が決めた線に出ない：%s" % hit)
        for i in range(63, -1, -1):                                    # 番号の小さい物が手前
            y, tile, attr, x = M.oam[4 * i:4 * i + 4]
            if y >= 0xEF:
                continue
            per_line[y + 1:y + 9] += 1
            px = tile_pixels(0, tile)
            if attr & 0x40:
                px = px[:, ::-1]
            if attr & 0x80:
                px = px[::-1]
            for j in range(8):
                for k in range(8):
                    yy, xx = y + 1 + j, x + k
                    if px[j, k] and yy < 240 and xx < 256 and not (attr & 0x20 and opaque[yy, xx]):
                        view[yy, xx] = 16 + (attr & 3) * 4 + px[j, k]
        if per_line.max() > 8:
            raise SystemExit("1 本の線にスプライトが 9 個以上ある")
    return Image.fromarray(colors[view])


# ===========================================================================
# 場面を続けて動かす（部分 boot の流れのまね。設計.md 7 章）
# ===========================================================================
def boot_screen():
    """起動の画面を、読み込みまでの 52 フレームだけ動かす。(場面の名前, 絵) を順に返す。"""
    global M
    M = Machine()
    M.VramFill(0x28, 0x6D, 0)                    # 部分 boot の用意：$2800 の画面を $6D で、$2000 の画面を $24 で埋める
    M.VramFill(0x20, 0x24, 0)
    ScreenInit()
    for boot_left in range(51, -1, -1):          # CounterLogic：BOOT_LEFT は 52 から始まり、毎フレーム 1 減る
        ScreenVblank()                           # VINTWait の後
        inside = M.ram["HIDE"]                   # このフレームの絵で、カードが入り切っているか（場面の名前に使う）
        M.show_bg = M.show_spr = True            # EnPFObj
        ScreenFrame(boot_left)
        yield ("入った。LED が点滅（%d／52）" if inside else "カードが差し込み口へ入る（%d／52）") % (52 - boot_left), render()
    M.show_spr, M.split = False, None            # 終わり：スプライトだけ消して、読み込みへ


def all_scenes():
    """全部の場面を続けて、(名前, 絵) で返す。フレームの数は実物どおり（読み込みの間だけは短くしてある）。"""
    for item in boot_screen():
        yield item
    still = render()                             # 読み込みの始め：絵はそのまま（線の切り替えもスプライトも無い）
    for _ in range(40):
        yield "読み込み中：絵は止まったまま（LED は付いたまま）", still
    M.show_bg = False
    blank = render()
    for _ in range(50):
        yield "読み込み中：画面は消える（本物は数秒。ここでは短くしてある）", blank
    LicenseInit()
    frames = 310 + (10 - (52 - 1) % 10)          # 設計.md 7.3：起動の画面が 52 周なら 319 フレーム
    for k in range(frames - 1):                  # 最後の 1 周は、boot が LicenseVblank を呼ばずに背景を消す（設計.md 7.3）
        LicenseVblank()
        M.show_bg = True                         # EnPF（スプライトは出さない）
        LicenseFrame()
        yield "許諾画面の時間：装置だけ。LED が点滅（%d／%d）" % (k + 1, frames), render()
    M.show_bg = False
    for _ in range(1 + 30):                      # 最後の 1 周と、渡した後のつもりの 30 フレーム
        yield "（ゲームへ渡す）", render()
    for code in (0x27, 0x07):
        fresh()
        ErrorInit(code)
        M.show_bg = True
        img = render()
        for _ in range(110):
            yield "エラー $%02X：止まった絵。LED は赤" % code, img


def fresh():
    """読み込みの後のつもりで、機械を作り直す（絵の覚えは点だらけ）。"""
    global M
    M = Machine()
    M.VramFill(0x28, 0x6D, 0)
    M.VramFill(0x20, 0x24, 0)


# ===========================================================================
# 絵と動画を書き出す
# ===========================================================================
def with_caption(img, text, scale=2, font=[None]):
    """2 倍にして、上に場面の名前を付ける。"""
    if font[0] is None:
        font[0] = ImageFont.truetype(JP_FONT, 15) if os.path.exists(JP_FONT) else ImageFont.load_default(15)
    w, h = img.width * scale, img.height * scale
    out = Image.new("RGB", (w, h + 26), (32, 32, 32))
    out.paste(img.resize((w, h), Image.NEAREST), (0, 26))
    ImageDraw.Draw(out).text((6, 3), text, fill=(255, 255, 255), font=font[0])
    return out


def make_overview():
    """場面を 2 倍で並べた 一覧.png を作る。"""
    shots = {}
    wanted = {1: "1. 起動の始まり：カードは半分入っている",
              9: "2. 差し込み中（9 フレーム目）",
              30: "3. 入った：LED が明るい緑（読み込みの直前も同じ）",
              42: "4. 入った後の点滅：LED が暗い緑"}
    for j, (_, img) in enumerate(boot_screen(), 1):
        if j in wanted:
            shots[wanted[j]] = img
    LicenseInit()
    M.show_bg = True
    for k in range(1, 40):
        LicenseVblank()
        LicenseFrame()
        if k == 10:
            shots["5. 許諾画面の時間：3 と同じ絵。LED が明るい緑"] = render()
        if k == 28:
            shots["6. 許諾画面の時間：4 と同じ絵。LED が暗い緑"] = render()
    for n, code in ((7, 0x27), (8, 0x02), (9, 0x07), (10, 0x08)):
        fresh()
        ErrorInit(code)
        M.show_bg = True
        shots["%d. エラー $%02X：止まった絵、LED は赤、言葉と番号" % (n, code)] = render()
    cells = [with_caption(img, name) for name, img in sorted(shots.items(), key=lambda p: int(p[0].split(".")[0]))]
    cols = 4
    w, h = cells[0].size
    sheet = Image.new("RGB", (cols * w + (cols + 1) * 6, -(-len(cells) // cols) * (h + 6) + 6), (0, 0, 0))
    for i, c in enumerate(cells):
        sheet.paste(c, (6 + (i % cols) * (w + 6), 6 + (i // cols) * (h + 6)))
    sheet.save(os.path.join(OUT, "一覧.png"))
    return shots


def make_compare(shots):
    """元の絵と、出来た絵を並べた 比べ.png を作る（形と色を見比べるため）。"""
    src = Image.open(REFERENCE_ART).convert("RGB")
    k = 512 / src.width
    src = src.resize((512, int(src.height * k)), Image.LANCZOS).crop((0, 0, 512, 480))
    fresh()
    ScreenInit()
    M.show_bg = True
    M.vram[0x3F03] = CON["ART_LED_ON"]
    mine = render().resize((512, 480), Image.NEAREST)
    out = Image.new("RGB", (1024 + 18, 480 + 12), (0, 0, 0))
    out.paste(src, (6, 6))
    out.paste(mine, (512 + 12, 6))
    out.save(os.path.join(OUT, "比べ.png"))
    # 部品だけを 6 倍にした絵（点の崩れを見るため）
    render().crop((48, 16, 208, 184)).resize((960, 1008), Image.NEAREST).save(os.path.join(OUT, "拡大_起動.png"))
    LicenseInit()
    M.show_bg = True
    LicenseVblank()
    render().crop((48, 16, 208, 64)).resize((960, 288), Image.NEAREST).save(os.path.join(OUT, "拡大_許諾.png"))
    # 言葉の所だけを 5 倍にして縦に並べた絵（字が読めるかを見るため）
    strips = []
    for code in (0x01, 0x02, 0x07, 0x08, 0x27):
        fresh()
        ErrorInit(code)
        M.show_bg = True
        strips.append(render().crop((40, 172, 216, 226)).resize((880, 270), Image.NEAREST))
    sheet = Image.new("RGB", (880, 276 * len(strips)), (60, 60, 60))
    for i, im in enumerate(strips):
        sheet.paste(im, (0, 276 * i))
    sheet.save(os.path.join(OUT, "拡大_言葉.png"))


def make_movies():
    """全部の場面を続けた GIF（1 秒 50 コマ：6 フレームのうち 5 枚を使う。長さは実物と同じ）と、MP4（1 秒 60 コマ）を作る。"""
    frames = [with_caption(img, name) for name, img in all_scenes()]
    picked = [frames[k * 6 // 5] for k in range(len(frames) * 5 // 6)]
    pal = picked[0].convert("P", palette=Image.ADAPTIVE, colors=32)
    # 全部のコマを同じ色の表にそろえる（コマごとに色が変わると、ちらついて大きくなる）
    union = Image.new("RGB", (64, 64))
    seen = set()
    for f in frames[::7]:
        seen.update(c for _, c in f.getcolors(4096))
    for i, c in enumerate(sorted(seen)[:4096]):
        union.putpixel((i % 64, i // 64), c)
    pal = union.convert("P", palette=Image.ADAPTIVE, colors=min(255, len(seen)))
    gif = [f.quantize(palette=pal, dither=Image.NONE) for f in picked]
    path = os.path.join(OUT, "見本_全部の場面.gif")
    gif[0].save(path, save_all=True, append_images=gif[1:], duration=20, loop=0, optimize=False, disposal=1)
    print("GIF：%d コマ（元は %d フレーム＝%.1f 秒）、%d バイト" % (len(gif), len(frames), len(frames) / 60, os.path.getsize(path)))
    if os.path.exists(FFMPEG):
        mp4 = os.path.join(OUT, "見本_60fps.mp4")
        w, h = frames[0].size
        cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (w, h),
               "-r", "60", "-i", "-", "-c:v", "libopenh264", "-pix_fmt", "yuv420p", "-b:v", "2500k", "-movflags", "+faststart", mp4]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        for f in frames:
            p.stdin.write(f.tobytes())
        p.stdin.close()
        p.wait()
        print("MP4：%d フレーム、%d バイト" % (len(frames), os.path.getsize(mp4)))


if __name__ == "__main__":
    shots = make_overview()
    if os.path.exists(REFERENCE_ART):
        make_compare(shots)
    if "--no-movie" not in sys.argv:
        make_movies()
    print("絵と動画を書いた")
