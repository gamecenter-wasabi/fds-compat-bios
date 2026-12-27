# -*- coding: utf-8 -*-
r"""6502 アセンブラー（ディスクシステムの自作 BIOS 用。Python 3.8 以上の標準の機能だけで動く）

役割：人が読める 6502 のソース（.asm）を、8192 バイトの ROM（$E000〜$FFFF）に変える。
      一番大事にしている事は「黙って間違ったコードを出さない」。迷う書き方は全部エラーにする。

使い方
  python asm6502.py 入力.asm -o 出力.rom [--sym ファイル] [--lst ファイル] [--free ファイル]
    --sym  ラベルの一覧（番地の順）と定数の一覧
    --lst  リスト（番地・バイト・ソースの行）
    --free 残った空きの表と、自由な区画がどこに置かれたか
  うまくいけば終わりの番号は 0、エラーなら 1（エラーの時は、どのファイルも前のまま）。
  Python から：  from asm6502 import assemble, AsmError
                 r = assemble("入力.asm")   →  r.rom r.labels r.constants r.free r.segments r.warnings
                 エラーの時は AsmError（.errors に文の一覧）

ソースの書き方（; から行の終わりまでは注釈。文字コードは UTF-8）
  名前:                  ラベル。終わりの : は必ず付ける
  .名前:                 局所ラベル。直前の普通のラベルに属する。外からは 親.名前 で指せる
  NAME = 式              定数。後ろで決まる名前を使ってもよい
  LDA NAME               命令。大文字・小文字はどちらでもよい（ラベルと定数は区別する）
  LDA.b 式 ／ LDA.w 式    ゼロページ（.b）・16 ビットの番地（.w）を強制する
  .include "ファイル"     その場所に別のファイルを読み込む（書いたファイルから見た場所）
  .db 式, "文字列", 'A'   1 バイトずつ置く        .dw 式, 式   2 バイトずつ置く（下位が先）
  .ds 数 [, 値]          同じ値を並べる（値を書かなければ 0）
  .if 条件 / .else / .endif     条件（== != < > <= >= && || と式）が 0 以外なら上、0 なら下を使う
  .macro 名前 a, b / .endm      マクロ。中では \a \b と書く。\@ は呼ぶたびに違う番号になる
                                （繰り返し呼ぶマクロの中のラベルは .loop\@: と書く）
  .at $E1F5              そこまで進める。飛ばした所は「空き」。通り過ぎていたらエラー
  .segment 名前 / .endsegment   どこに置いてもよい処理。空きに自動で詰める（分割しない）
  .onepage 始め, 終わり  自由な区画の中に書く。始めのラベルから終わりのラベルまでを、同じ 256 バイトのページに置く
                         （ページをまたぐ分岐と表の読みは 1 サイクル延びるので、長さを数えた処理に付ける）
  .gapfill 値            空きを埋める値（1 回だけ。書かなければ $FF）
  .nofall                「ここへは流れて来ない」の印（バイトは出さない）。いつも成り立つ分岐や、
                         戻って来ない JSR で処理を終える時に、すぐ後ろに書くと注意が出なくなる

式
  $16進  %2進  10進  '文字'  名前  .局所名  親.局所名  *（その行の頭の番地）
  強い順： - < >（前に付ける）→ * / → + - → << >> → & → ^ → |     まとめる括弧は ( ) か [ ]
  <式 は下位 8 ビット、>式 は上位 8 ビット。「<TABLE+1」のように後ろに計算が続くと、
  どこまでに掛かるか読み違えやすいのでエラーにする。<(TABLE+1) か (<TABLE)+1 と書く。

ゼロページの自動の選び方
  定数だけで決まる値が 0〜255 なら、ゼロページの命令（2 バイト）を選ぶ。$0012 と書いても同じ。
  ラベルや * が入る式は、いつも 16 ビットの命令にする。変えたい時は .b／.w を付ける。
"""
import math
import random
import argparse
import os
import re
import sys
import zlib

ROM_START = 0xE000          # ディスクシステムの BIOS が見える最初の番地
ROM_SIZE = 8192             # BIOS の大きさ（8KB）
ROM_END = ROM_START + ROM_SIZE   # 最後の番地の次（$10000）
DEFAULT_FILL = 0xFF         # 空きを埋める値。.gapfill が無い時に使う（消した ROM と同じ値）
PACK_TRIES = 60             # 自由な区画が大きい順では入り切らない時に、焼きなまし法でやり直す回数の上限
PACK_SHUFFLES = 300         # 入り切った分け方で .onepage を守れない時に、空きの中の並べ順を変えてみる回数
PACK_STEPS = 400000         # 焼きなまし法の 1 回で、区画を動かしてみる数（1 回は 0.3 秒ほど）
MAX_MACRO_DEPTH = 32        # マクロがマクロを呼ぶ深さの上限。自分を呼び続けるマクロを止めるため

# ---------------------------------------------------------------------------
# 命令の表：命令の名前 → {アドレス方式: 命令の番号}。6502 の正式な 56 命令・151 通りだけ。
#   imp=何も付かない  acc=A レジスター  imm=#値  zp/zpx/zpy=ゼロページ  abs/absx/absy=16 ビット
#   ind=(番地)  indx=(番地,X)  indy=(番地),Y  rel=分岐
# 番号は公開されている 6502 の命令表の値。
# ---------------------------------------------------------------------------
OPCODES = {
    "ADC": dict(imm=0x69, zp=0x65, zpx=0x75, abs=0x6D, absx=0x7D, absy=0x79, indx=0x61, indy=0x71),
    "AND": dict(imm=0x29, zp=0x25, zpx=0x35, abs=0x2D, absx=0x3D, absy=0x39, indx=0x21, indy=0x31),
    "ASL": dict(acc=0x0A, zp=0x06, zpx=0x16, abs=0x0E, absx=0x1E),
    "BCC": dict(rel=0x90), "BCS": dict(rel=0xB0), "BEQ": dict(rel=0xF0), "BMI": dict(rel=0x30),
    "BNE": dict(rel=0xD0), "BPL": dict(rel=0x10), "BVC": dict(rel=0x50), "BVS": dict(rel=0x70),
    "BIT": dict(zp=0x24, abs=0x2C),
    "BRK": dict(imp=0x00),
    "CLC": dict(imp=0x18), "CLD": dict(imp=0xD8), "CLI": dict(imp=0x58), "CLV": dict(imp=0xB8),
    "CMP": dict(imm=0xC9, zp=0xC5, zpx=0xD5, abs=0xCD, absx=0xDD, absy=0xD9, indx=0xC1, indy=0xD1),
    "CPX": dict(imm=0xE0, zp=0xE4, abs=0xEC),
    "CPY": dict(imm=0xC0, zp=0xC4, abs=0xCC),
    "DEC": dict(zp=0xC6, zpx=0xD6, abs=0xCE, absx=0xDE),
    "DEX": dict(imp=0xCA), "DEY": dict(imp=0x88),
    "EOR": dict(imm=0x49, zp=0x45, zpx=0x55, abs=0x4D, absx=0x5D, absy=0x59, indx=0x41, indy=0x51),
    "INC": dict(zp=0xE6, zpx=0xF6, abs=0xEE, absx=0xFE),
    "INX": dict(imp=0xE8), "INY": dict(imp=0xC8),
    "JMP": dict(abs=0x4C, ind=0x6C),
    "JSR": dict(abs=0x20),
    "LDA": dict(imm=0xA9, zp=0xA5, zpx=0xB5, abs=0xAD, absx=0xBD, absy=0xB9, indx=0xA1, indy=0xB1),
    "LDX": dict(imm=0xA2, zp=0xA6, zpy=0xB6, abs=0xAE, absy=0xBE),
    "LDY": dict(imm=0xA0, zp=0xA4, zpx=0xB4, abs=0xAC, absx=0xBC),
    "LSR": dict(acc=0x4A, zp=0x46, zpx=0x56, abs=0x4E, absx=0x5E),
    "NOP": dict(imp=0xEA),
    "ORA": dict(imm=0x09, zp=0x05, zpx=0x15, abs=0x0D, absx=0x1D, absy=0x19, indx=0x01, indy=0x11),
    "PHA": dict(imp=0x48), "PHP": dict(imp=0x08), "PLA": dict(imp=0x68), "PLP": dict(imp=0x28),
    "ROL": dict(acc=0x2A, zp=0x26, zpx=0x36, abs=0x2E, absx=0x3E),
    "ROR": dict(acc=0x6A, zp=0x66, zpx=0x76, abs=0x6E, absx=0x7E),
    "RTI": dict(imp=0x40), "RTS": dict(imp=0x60),
    "SBC": dict(imm=0xE9, zp=0xE5, zpx=0xF5, abs=0xED, absx=0xFD, absy=0xF9, indx=0xE1, indy=0xF1),
    "SEC": dict(imp=0x38), "SED": dict(imp=0xF8), "SEI": dict(imp=0x78),
    "STA": dict(zp=0x85, zpx=0x95, abs=0x8D, absx=0x9D, absy=0x99, indx=0x81, indy=0x91),
    "STX": dict(zp=0x86, zpy=0x96, abs=0x8E),
    "STY": dict(zp=0x84, zpx=0x94, abs=0x8C),
    "TAX": dict(imp=0xAA), "TAY": dict(imp=0xA8), "TSX": dict(imp=0xBA),
    "TXA": dict(imp=0x8A), "TXS": dict(imp=0x9A), "TYA": dict(imp=0x98),
}
# アドレス方式ごとの命令の長さ（バイト）
MODE_SIZE = dict(imp=1, acc=1, imm=2, zp=2, zpx=2, zpy=2, indx=2, indy=2, rel=2,
                 abs=3, absx=3, absy=3, ind=3)
# エラーの文に出す、アドレス方式の書き方
MODE_TEXT = dict(imp="（何も付けない）", acc="A", imm="#値", zp="ゼロページ", zpx="ゼロページ,X",
                 zpy="ゼロページ,Y", abs="番地", absx="番地,X", absy="番地,Y", ind="(番地)",
                 indx="(ゼロページ,X)", indy="(ゼロページ),Y", rel="分岐先")
# 書き方だけでは長さが決まらない 3 つの形 →（ゼロページの方式, 16 ビットの方式）
ADDRESS_FORMS = dict(addr=("zp", "abs"), addrx=("zpx", "absx"), addry=("zpy", "absy"))
# これで終わっていれば、次の番地へ流れ込まないとみなす命令。
# 分岐は、成り立たなければ次へ進むので入れない。いつも成り立つ分岐なら、ソースに .nofall と書いてもらう。
STOPPERS = {"JMP", "RTS", "RTI", "BRK"}

DIRECTIVES = {"include", "db", "dw", "ds", "if", "else", "endif", "macro", "endm",
              "at", "segment", "endsegment", "gapfill", "nofall", "onepage"}
# 行に単独で書く物。ラベルを同じ行に付けると、ラベルの番地が「進める前」か「後」か読み違えるので断る
ALONE = {"include", "if", "else", "endif", "macro", "endm", "at", "segment", "endsegment", "gapfill"}


# ---------------------------------------------------------------------------
# エラーと、ソースの場所
# ---------------------------------------------------------------------------
class AsmError(Exception):
    """組み立ての失敗。errors に「ファイル名:行番号: 理由」の文が、見つけた順に入る。"""
    def __init__(self, errors):
        super().__init__("\n".join(errors))
        self.errors = list(errors)


class Problem(Exception):
    """内部用。場所をまだ知らない所（式の計算など）で見つけた間違い。受け取った側が場所を付ける。"""


class Loc:
    """ソースの場所。via には、マクロの中の行の時に「どこから呼んだか」が入る。"""
    __slots__ = ("file", "line", "via")

    def __init__(self, file, line, via=()):
        self.file, self.line, self.via = file, line, via

    def __str__(self):
        return f"{self.file}:{self.line}"

    def message(self, text):
        """場所を頭に付けた、エラー・注意の 1 行を作る。"""
        tail = "".join(f"（{v} の中）" for v in reversed(self.via))
        return f"{self}: {text}{tail}"


class Item:
    """ROM に置く物・場所の印を 1 つ表す箱。
    kind   label / const / inst / db / dw / ds / at / nofall
    seg    属する自由な区画（Segment）。None なら固定の並び
    offset 区画の頭からの位置（固定の並びでは番地そのもの）
    size   置くバイト数。data は組み立てた後のバイト列
    """
    __slots__ = ("kind", "loc", "seg", "offset", "size", "data", "name", "expr", "exprs",
                 "mnemonic", "form", "suffix", "mode")

    def __init__(self, kind, loc, seg, **fields):
        self.kind, self.loc, self.seg = kind, loc, seg
        self.offset, self.size, self.data = 0, 0, b""
        self.name = self.expr = self.exprs = None
        self.mnemonic = self.form = self.suffix = self.mode = None
        for key, value in fields.items():
            setattr(self, key, value)

    @property
    def address(self):
        """今の番地。自由な区画の中なら、区画が置かれた番地を足す。"""
        return self.offset + (self.seg.base if self.seg else 0)


class Segment:
    """「どこに置いてもよい処理」1 つ。base は置き場所が決まった時に入る。"""
    __slots__ = ("name", "loc", "items", "size", "base", "pages")

    def __init__(self, name, loc):
        self.name, self.loc, self.items, self.size, self.base = name, loc, [], 0, 0
        self.pages = []         # .onepage の指定。読んだ時は（場所, 式, 式）、pack() で（始めの位置, 終わりの位置）に替える

    def one_page(self, base):
        """この番地に置いた時に、.onepage の指定が全部守られるか。"""
        return all((base + a) >> 8 == (base + b) >> 8 for a, b in self.pages)


class Result:
    """assemble() の返す物。
    rom       8192 バイト
    labels    {ラベル: 番地}   constants {定数: 値}
    free      残った空き [(始まりの番地, バイト数)]（番地の順）
    segments  自由な区画 [(番地, バイト数, 名前)]（番地の順）
    warnings  注意の文の一覧   fill 空きを埋めた値
    """
    def __init__(self, rom, labels, constants, free, segments, warnings, fill, lines):
        self.rom, self.labels, self.constants = rom, labels, constants
        self.free, self.segments, self.warnings, self.fill = free, segments, warnings, fill
        self._lines = lines

    @property
    def free_total(self):
        return sum(size for _, size in self.free)

    def symbol_text(self):
        """--sym の中身。ラベルは「番地 名前」、定数は「= 値 名前」の行。"""
        out = ["; ラベル（番地の順）"]
        out += [f"{a:04X} {n}" for n, a in sorted(self.labels.items(), key=lambda p: (p[1], p[0]))]
        out.append("; 定数（値の順）")
        for name, value in sorted(self.constants.items(), key=lambda p: (p[1], p[0])):
            shown = f"{value:04X}" if value >= 0 else str(value)
            out.append(f"= {shown} {name}")
        return "\n".join(out) + "\n"

    def free_text(self):
        """--free の中身。残った空きと、自由な区画の置き場所。"""
        out = ["; 残った空き：始まり-終わり バイト数"]
        out += [f"{a:04X}-{a + n - 1:04X} {n:5d}" for a, n in self.free]
        biggest = max((n for _, n in self.free), default=0)
        out.append(f"; 合計 {self.free_total} バイト（{len(self.free)} か所、一番大きい所 {biggest} バイト、"
                   f"${self.fill:02X} で埋めた）")
        out.append("; 自由な区画の置き場所：始まり-終わり バイト数 名前")
        out += [f"{a:04X}-{a + n - 1:04X} {n:5d} {name}" for a, n, name in self.segments]
        out.append(f"; 合計 {sum(n for _, n, _ in self.segments)} バイト（{len(self.segments)} 個）")
        return "\n".join(out) + "\n"

    def listing_text(self):
        """--lst の中身。ソースの順に「番地 バイト 行番号 ソース」。マクロの中の行には + を付ける。"""
        out, current = [], None
        for loc, text, items in self._lines:
            if loc.file != current:                      # 別のファイルに移った時だけ見出しを出す
                current = loc.file
                out.append(f"==== {current} ====")
            data = b"".join(i.data for i in items)
            address = f"{items[0].address:04X}" if items else "    "
            if items and items[-1].kind == "const":      # 定数の行は、番地でなく値を見せる
                value = self.constants[items[-1].name]
                address, first = "    ", (f"= {value:04X}" if value >= 0 else f"= {value}")
            else:
                first = data[:8].hex(" ").upper()
            mark = "+" if loc.via else " "
            out.append(f"{address}  {first:<24}{mark}{loc.line:5d}  {text}".rstrip())
            # 8 バイトを超える行は、続きを次の行に出す。長い .ds は同じ値の並びなので数だけ書く
            if items and items[-1].kind == "ds" and len(data) > 8:
                out.append(f"      … 全部で {len(data)} バイト")
            else:
                for i in range(8, len(data), 8):
                    out.append(f"{items[0].address + i:04X}  {data[i:i + 8].hex(' ').upper()}")
        return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# 行を、注釈の切り離し → 単語（トークン） → 式の木 の順に読む部品
# ---------------------------------------------------------------------------
def split_quotes(text, strict=True):
    """文字列と '文字' を見分けて、行を [(引用符の中か, 文字の並び)] に分け、; より後ろを捨てる。
    strict が偽の時（.if で使わない側の行）は、閉じていない引用符があってもエラーにしない。"""
    parts, plain, i = [], "", 0
    while i < len(text):
        c = text[i]
        if c == ";":
            break
        if c in "'\"":
            # '文字' は必ず 3 文字。"文字列" は次の " まで
            end = i + 2 if c == "'" else text.find('"', i + 1)
            if end < 0 or end >= len(text) or text[end] != c:
                if strict:
                    raise Problem(f"引用符 {c} が閉じていない（'文字' は 1 文字だけ、文字列は \" \" で囲む）")
                break
            parts.append((False, plain))
            parts.append((True, text[i:end + 1]))
            plain, i = "", end + 1
        else:
            plain += c
            i += 1
    parts.append((False, plain))
    return parts


def strip_comment(text, strict=True):
    """; からの注釈を取り除いた行を返す。"""
    return "".join(p for _, p in split_quotes(text, strict))


TOKEN_RE = re.compile(r"""
    (?P<space>[ \t]+)
  | (?P<num>\$[0-9A-Fa-f]+|%[01]+|[0-9]+)
  | (?P<name>[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)      # 名前、または 親.局所名
  | (?P<local>\.[A-Za-z_]\w*)
  | (?P<char>'.')
  | (?P<string>"[^"]*")
  | (?P<op><<|>>|<=|>=|==|!=|&&|\|\||[-+*/&|^<>()\[\],\#])
""", re.X | re.A)


def tokenize(text):
    """式や命令の引数を単語に分ける。返す物は (種類, 値) の一覧。"""
    tokens, i = [], 0
    while i < len(text):
        m = TOKEN_RE.match(text, i)
        if not m:
            raise Problem(f"ここには書けない文字「{text[i]}」がある")
        kind, word = m.lastgroup, m.group()
        # 「12ab」「$12G」「%102」のような書き損じを、2 つの単語に分けて見過ごさない
        if kind == "num" and re.match(r"[\w$%]", text[m.end():m.end() + 1], re.A):
            # f"…{ }" の中に \ を書けるのは Python 3.12 からなので、先に変数へ取り出す
            wrong = re.match(r"[$%]?\w*[$%]?\w*", text[i:], re.A).group()
            raise Problem(f"数の書き方がおかしい：{wrong}")
        if kind == "num":
            base, digits = {"$": (16, word[1:]), "%": (2, word[1:])}.get(word[0], (10, word))
            tokens.append(("num", int(digits, base)))
        elif kind != "space":
            tokens.append((kind, word))
        i = m.end()
    return tokens


def ascii_code(char):
    """1 文字を文字の番号（ASCII）にする。日本語などは番号が決まらないのでエラー。"""
    if not 0x20 <= ord(char) <= 0x7E:
        raise Problem(f"文字「{char}」は ASCII（英数字と記号）でないので使えない")
    return ord(char)


# 計算の強さ。上の行ほど弱い（後で計算する）。
# 最初の 3 行（条件）は .if の中だけで使える。ほかで < > が「比べる」と読まれて黙って 0/1 になるのを防ぐ
BINARY_LEVELS = [("||",), ("&&",), ("==", "!=", "<", ">", "<=", ">="),
                 ("|",), ("^",), ("&",), ("<<", ">>"), ("+", "-"), ("*", "/")]
CONDITION_LEVELS = 3
REGISTERS = {"A", "X", "Y"}


class ExprParser:
    """単語の一覧から式の木を作る。parent は局所ラベルの親（無ければ None）。
    木の形：("num", 値) ("sym", 名前) ("here",) ("un", 記号, 木) ("bin", 記号, 木, 木)"""

    def __init__(self, tokens, parent):
        self.tokens, self.pos, self.parent = tokens, 0, parent

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else (None, None)

    def parse(self, condition=False):
        """全部の単語を 1 つの式として読む。余りがあればエラー。"""
        tree = self.binary(0 if condition else CONDITION_LEVELS)
        if self.pos < len(self.tokens):
            raise Problem(f"式の後ろに余分な「{self.tokens[self.pos][1]}」がある")
        return tree

    def binary(self, level):
        """level の強さの計算を、左から順に読む。強い計算は 1 つ下の段に任せる。"""
        if level == len(BINARY_LEVELS):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek()[0] == "op" and self.peek()[1] in BINARY_LEVELS[level]:
            op = self.peek()[1]
            self.pos += 1
            left = ("bin", op, left, self.binary(level + 1))
            if level == CONDITION_LEVELS - 1:            # a < b < c のような続けた比べ方は読まない
                break
        return left

    def unary(self):
        """前に付ける記号（- < >）と、数・名前・括弧を読む。"""
        kind, value = self.peek()
        if kind is None:
            raise Problem("式が途中で終わっている")
        self.pos += 1
        if kind == "op" and value in "-<>":
            tree = ("un", value, self.unary())
            # 「<TABLE+1」は、アセンブラーによって意味が違う。どちらの意味か書いてもらう
            if value in "<>" and self.peek()[1] not in (None, ")", "]", ","):
                raise Problem(f"「{value}」がどこまでに掛かるか紛らわしい。"
                              f"{value}(式) か ({value}式) のように括弧を付ける")
            return tree
        if kind == "op" and value in "([":
            tree = self.binary(0 if self.in_condition else CONDITION_LEVELS)
            closing = ")" if value == "(" else "]"
            if self.peek()[1] != closing:
                raise Problem(f"括弧「{value}」に合う「{closing}」が無い")
            self.pos += 1
            return tree
        if kind == "num":
            return ("num", value)
        if kind == "char":
            return ("num", ascii_code(value[1]))
        if kind == "op" and value == "*":
            return ("here",)
        if kind == "local":
            if self.parent is None:
                raise Problem(f"局所ラベル {value} の親になるラベルが、この行より前に無い")
            return ("sym", self.parent + value)
        if kind == "name":
            if value.upper() in REGISTERS:
                raise Problem(f"「{value}」はレジスターの名前なので、式の中では使えない")
            return ("sym", value)
        raise Problem(f"式の中に「{value}」は書けない")

    in_condition = False


def parse_expr(tokens, parent, condition=False):
    """単語の一覧を式の木にする。condition が真の時だけ、比べる記号を使える。"""
    parser = ExprParser(tokens, parent)
    parser.in_condition = condition
    return parser.parse(condition)


def split_commas(tokens):
    """括弧の外にある , で単語の一覧を分ける。「1,,2」や終わりの , はエラー。"""
    groups, depth = [[]], 0
    for token in tokens:
        if token == ("op", ",") and depth == 0:
            groups.append([])
            continue
        if token[0] == "op":
            depth += (token[1] in "([") - (token[1] in ")]")
        groups[-1].append(token)
    if any(not g for g in groups):
        raise Problem("値が足りない（, の前か後ろが空）")
    return groups


def parse_operand(tokens, parent):
    """命令の引数を読む。返す物は (形, 式の木)。
    形は imp acc imm ind indx indy か、長さがまだ決まらない addr addrx addry。"""
    if not tokens:
        return "imp", None
    words = [str(t[1]).upper() for t in tokens]
    if words == ["A"]:
        return "acc", None
    if words[0] == "#":
        return "imm", parse_expr(tokens[1:], parent)
    if words[0] == "(":
        # 最初の ( に合う ) を探し、その前後の形で間接の方式かどうかを見分ける
        depth, close = 0, None
        for i, token in enumerate(tokens):
            if token[0] == "op":
                depth += (token[1] in "([") - (token[1] in ")]")
                if depth == 0:
                    close = i
                    break
        # 深さだけを数えているので、閉じた記号が ] の事もある。間接の方式は ( ) の組だけ
        if close is None or words[close] != ")":
            raise Problem("括弧「(」に合う「)」が無い")
        after = words[close + 1:]
        if not after and words[close - 2:close] == [",", "X"]:
            return "indx", parse_expr(tokens[1:close - 2], parent)
        if after == [",", "Y"]:
            return "indy", parse_expr(tokens[1:close], parent)
        if not after:
            return "ind", parse_expr(tokens[1:close], parent)
        if after == [",", "X"]:
            raise Problem("「(式),X」という方式は無い。(式,X) の書き間違いか、式をまとめるだけなら [ ] を使う")
    if len(tokens) >= 2 and words[-2] == "," and words[-1] in ("X", "Y"):
        return "addr" + words[-1].lower(), parse_expr(tokens[:-2], parent)
    return "addr", parse_expr(tokens, parent)


# ---------------------------------------------------------------------------
# 本体
# ---------------------------------------------------------------------------
LABEL_RE = re.compile(r"(\.?[A-Za-z_]\w*)[ \t]*:", re.A)
CONST_RE = re.compile(r"([A-Za-z_]\w*)[ \t]*=(?!=)(.*)", re.A)
DIRECTIVE_RE = re.compile(r"\.([A-Za-z_]\w*)(?![\w.])[ \t]*(.*)", re.A)
WORD_RE = re.compile(r"([A-Za-z_]\w*)(?:\.(\w+))?(?![\w.])[ \t]*(.*)", re.A)
NAME_RE = re.compile(r"[A-Za-z_]\w*", re.A)
PARAM_RE = re.compile(r"\\([A-Za-z_]\w*|@)?", re.A)


class Assembler:
    """1 回の組み立て。run() が次の順に進める。
      1 読む     ファイル・マクロ・.if を開いて、Item の並びにする
      2 長さ     全部の命令の長さを決める（番地には頼らないので、1 回で必ず決まる）
      3 置く     固定の並びに番地を付け、空きに自由な区画を詰める
      4 書く     式を計算してバイトにする
    各段で見つけたエラーは全部ためて、段の終わりにまとめて出す。"""

    def __init__(self):
        self.errors, self.warnings = [], []
        self.symbols = {}        # 名前 → Item（label か const）
        self.values = {}         # 定数の計算の結果（番地が決まった後の値だけを覚える）
        self.macros = {}         # マクロの名前 → (引数の名前, 中の行, 決めた場所)
        self.main = []           # 固定の並びの Item
        self.segments = []       # 自由な区画
        self.segment = None      # 今読んでいる自由な区画
        self.parent = None       # 局所ラベルの親
        self.lines = []          # リスト用：(場所, ソースの行, Item の一覧)
        self.fill_item = None    # .gapfill の (場所, 式)
        self.folders = {}        # 表示用のファイル名 → 実際のフォルダ
        self.reading = []        # 今読みかけのファイル（自分を読み込む輪を見つける）
        self.sources = []        # 読んだファイル全部（出力で上書きしないため）
        self.expansions = 0      # マクロを開いた回数（\@ の番号）
        self.hollow = set()      # 処理の終わりにあって、後ろに中身が無いラベルの名前

    # ---- エラーの扱い ----
    def error(self, loc, text):
        self.errors.append(loc.message(text))

    def warn(self, loc, text):
        self.warnings.append(loc.message(text))

    def fatal(self, loc, text):
        """これ以上読むと見当違いのエラーが続く時に、すぐ止める。"""
        self.error(loc, text)
        raise AsmError(self.errors)

    def check(self):
        """段の終わりに呼ぶ。エラーがたまっていれば止める。"""
        if self.errors:
            raise AsmError(self.errors)

    # ---- 1 読む ----
    def read_file(self, path, shown, loc=None):
        """ファイルを 1 つ読んで処理する。shown は表示用の名前、loc は .include の行。"""
        where = loc or Loc(shown, 1)
        real = os.path.realpath(path)
        if real in self.reading:
            self.fatal(where, f"{shown} が自分自身を読み込んでいる")
        try:
            with open(path, encoding="utf-8-sig") as f:
                text = f.read()
        except OSError as e:
            self.fatal(where, f"ファイル {shown} が読めない（{e.strerror}）")
        except UnicodeDecodeError:
            self.fatal(where, f"ファイル {shown} が UTF-8 でない")
        self.folders[shown] = os.path.dirname(path)
        self.sources.append(real)
        self.reading.append(real)
        self.process([(shown, n, t) for n, t in enumerate(text.split("\n"), 1)], ())
        self.reading.pop()

    def process(self, lines, via):
        """行の並び（ファイル 1 つ分、またはマクロ 1 回分）を上から処理する。
        .if と .macro はここで扱い、残りの行は statement() に渡す。"""
        ifs = []                 # 開いている .if：[今の側を使うか, 外側を使っているか, .else を見たか, 場所]
        start_segment = self.segment
        i = 0
        while i < len(lines):
            file, number, text = lines[i]
            loc = Loc(file, number, via)
            i += 1
            active = all(f[0] for f in ifs)
            record = (loc, text.rstrip(), [])
            self.lines.append(record)
            try:
                code = strip_comment(text, strict=active).strip()
            except Problem as e:
                self.error(loc, str(e))
                continue
            m = None if LABEL_RE.match(code) else DIRECTIVE_RE.match(code)
            word, rest = (m.group(1).lower(), m.group(2)) if m else (None, "")
            if word in ("else", "endif"):
                if not ifs:
                    self.fatal(loc, f".{word} に合う .if が無い")
                if rest:
                    self.fatal(loc, f".{word} の後ろに余分な「{rest}」がある")
                if word == "endif":
                    ifs.pop()
                elif ifs[-1][2]:
                    self.fatal(loc, f".else が 2 つある（.if は {ifs[-1][3]}）")
                else:
                    ifs[-1][0], ifs[-1][2] = ifs[-1][1] and not ifs[-1][0], True
            elif word == "if":
                # 使わない側の中の .if は計算しない（未定義の名前があってもよい）
                ifs.append([active and self.condition(rest, loc), active, False, loc])
            elif not active:
                pass
            elif word == "macro":
                i = self.define_macro(rest, loc, lines, i, via)
            elif word == "endm":
                self.fatal(loc, ".endm に合う .macro が無い")
            elif code:
                try:
                    self.statement(code, loc, record[2])
                except Problem as e:
                    self.error(loc, str(e))
        if ifs:
            self.fatal(ifs[-1][3], ".if に合う .endif が無い")
        if self.segment is not start_segment:
            broken = self.segment or start_segment
            self.fatal(broken.loc, f".segment {broken.name} と .endsegment が、同じファイル（マクロ）の中で組になっていない")

    def condition(self, text, loc):
        """.if の条件を計算して真偽を返す。この行より前に決まった定数だけを使える。"""
        try:
            tree = parse_expr(tokenize(text), self.parent, condition=True)
            return self.fixed_value(tree) != 0
        except Problem as e:
            self.fatal(loc, f".if の条件が決まらない：{e}（.if には、この行より前に決めた定数だけを使える）")

    def check_name(self, name):
        """ラベル・定数・マクロの名前に、命令やレジスターと同じ物を使わせない。"""
        if name.upper() in OPCODES or name.upper() in REGISTERS:
            raise Problem(f"「{name}」は命令かレジスターの名前なので、名前には使えない")

    def define(self, name, item):
        """名前を登録する。2 回目ならエラー。"""
        if name in self.symbols:
            raise Problem(f"「{name}」が二重に決められている（最初は {self.symbols[name].loc}）")
        self.symbols[name] = item

    def add(self, items, kind, loc, **fields):
        """Item を 1 つ作り、今の置き場所（固定の並びか自由な区画）に足す。"""
        item = Item(kind, loc, self.segment, **fields)
        (self.segment.items if self.segment else self.main).append(item)
        items.append(item)
        return item

    def statement(self, code, loc, items):
        """ラベル・定数・指示・命令・マクロ呼び出しの 1 行を処理する。items はリスト用の受け皿。"""
        labelled = False
        while m := LABEL_RE.match(code):
            name, code, labelled = m.group(1), code[m.end():].strip(), True
            if name[0] == ".":
                if name[1:].lower() in DIRECTIVES:
                    raise Problem(f"「{name}」は指示の名前なので、局所ラベルには使えない")
                if self.parent is None:
                    raise Problem(f"局所ラベル {name} の親になるラベルが、この行より前に無い")
                name = self.parent + name
            else:
                self.check_name(name)
                if name in self.macros:
                    raise Problem(f"「{name}」はマクロの名前と同じ")
                self.parent = name
            self.define(name, self.add(items, "label", loc, name=name))
        if not code:
            return
        if m := CONST_RE.match(code):
            name = m.group(1)
            self.check_name(name)
            if name in self.macros:
                raise Problem(f"「{name}」はマクロの名前と同じ")
            tree = parse_expr(tokenize(m.group(2)), self.parent)
            self.define(name, self.add(items, "const", loc, name=name, expr=tree))
        elif m := DIRECTIVE_RE.match(code):
            word = m.group(1).lower()
            if word not in DIRECTIVES:
                raise Problem(f"知らない指示「.{m.group(1)}」（局所ラベルなら、終わりに : を付ける）")
            if labelled and word in ALONE:
                raise Problem(f".{word} は、ラベルと同じ行に書けない（番地を読み違えるため）")
            getattr(self, "do_" + word)(m.group(2).strip(), loc, items)
        elif m := WORD_RE.match(code):
            name, suffix, rest = m.group(1), m.group(2), m.group(3)
            if name.upper() in OPCODES:
                self.instruction(name.upper(), suffix, rest, loc, items)
            elif name in self.macros and suffix is None:
                self.expand_macro(name, rest, loc)
            else:
                raise Problem(f"知らない命令「{code.split()[0]}」（ラベルなら、終わりに : を付ける）")
        else:
            raise Problem(f"読めない行「{code}」")

    def instruction(self, mnemonic, suffix, rest, loc, items):
        """命令 1 つを読む。書き方がこの命令に無い方式なら、ここでエラーにする。"""
        modes = OPCODES[mnemonic]
        form, tree = parse_operand(tokenize(rest), self.parent)
        if form == "imp" and "acc" in modes:             # ASL だけの行は ASL A と同じ
            form = "acc"
        if form == "addr" and "rel" in modes:            # 分岐の引数は、行き先の番地
            form = "rel"
        possible = ADDRESS_FORMS.get(form, (form,))
        if not any(p in modes for p in possible):
            usable = "、".join(MODE_TEXT[p] for p in modes)
            raise Problem(f"{mnemonic} にこの書き方は無い（使える方式：{usable}）")
        if suffix is not None:
            suffix = suffix.lower()
            if suffix not in ("b", "w"):
                raise Problem(f"命令の後ろに付けられるのは .b と .w だけ（「.{suffix}」は無い）")
            if form not in ADDRESS_FORMS:
                raise Problem(f".{suffix} は、番地を取る書き方の時だけ付けられる")
            if ADDRESS_FORMS[form][suffix == "w"] not in modes:
                raise Problem(f"{mnemonic} には {MODE_TEXT[ADDRESS_FORMS[form][suffix == 'w']]} の方式が無い")
        self.add(items, "inst", loc, mnemonic=mnemonic, form=form, suffix=suffix, expr=tree)

    # ---- 指示（.名前）。名前は do_ の後ろと同じ ----
    def do_include(self, rest, loc, items):
        m = re.fullmatch(r'"([^"]+)"', rest)
        if not m:
            raise Problem('.include "ファイル名" の形で書く')
        written = m.group(1).replace("\\", "/")
        # 表示用の名前は、最初のファイルから見た場所。パソコンの中の場所をリストに出さないため
        shown = os.path.normpath(os.path.join(os.path.dirname(loc.file), written)).replace("\\", "/")
        self.read_file(os.path.join(self.folders[loc.file], written), shown, loc)

    def do_db(self, rest, loc, items):
        trees = []
        for group in split_commas(tokenize(rest)):
            if len(group) == 1 and group[0][0] == "string":
                if group[0][1] == '""':
                    raise Problem("空の文字列は置けない")
                trees += [("num", ascii_code(c)) for c in group[0][1][1:-1]]
            else:
                trees.append(parse_expr(group, self.parent))
        self.add(items, "db", loc, exprs=trees)

    def do_dw(self, rest, loc, items):
        trees = [parse_expr(g, self.parent) for g in split_commas(tokenize(rest))]
        self.add(items, "dw", loc, exprs=trees)

    def do_ds(self, rest, loc, items):
        groups = split_commas(tokenize(rest))
        if len(groups) > 2:
            raise Problem(".ds 数 [, 値] の形で書く")
        trees = [parse_expr(g, self.parent) for g in groups]
        self.add(items, "ds", loc, expr=trees[0], exprs=trees[1:] or [("num", 0)])

    def do_at(self, rest, loc, items):
        if self.segment:
            raise Problem(f".at は自由な区画（{self.segment.name}）の中では使えない")
        self.add(items, "at", loc, expr=parse_expr(tokenize(rest), self.parent))

    def do_segment(self, rest, loc, items):
        if self.segment:
            raise Problem(f"前の .segment {self.segment.name}（{self.segment.loc}）が .endsegment で閉じていない")
        if not NAME_RE.fullmatch(rest):
            raise Problem(".segment 名前 の形で書く（名前は英数字と _）")
        for other in self.segments:
            if other.name == rest:
                raise Problem(f"自由な区画「{rest}」が二重に決められている（最初は {other.loc}）")
        self.segment = Segment(rest, loc)
        self.segments.append(self.segment)
        # 区画は別の番地へ動くので、局所ラベルの親を外から引き継がない
        self.parent = None

    def do_endsegment(self, rest, loc, items):
        if not self.segment:
            raise Problem(".endsegment に合う .segment が無い")
        if rest:
            raise Problem(f".endsegment の後ろに余分な「{rest}」がある")
        self.segment = self.parent = None

    def do_gapfill(self, rest, loc, items):
        if self.fill_item:
            raise Problem(f".gapfill が 2 回ある（最初は {self.fill_item[0]}）")
        self.fill_item = (loc, parse_expr(tokenize(rest), self.parent))

    def do_onepage(self, rest, loc, items):
        """「この 2 つのラベルの間は同じページに置く」の指定を、今の区画に覚えておく。守るのは pack()。"""
        if not self.segment:
            raise Problem(".onepage は自由な区画（.segment）の中で使う")
        trees = [parse_expr(g, self.parent) for g in split_commas(tokenize(rest))]
        if len(trees) != 2 or any(t[0] != "sym" for t in trees):
            raise Problem(".onepage 始めのラベル, 終わりのラベル の形で書く")
        self.segment.pages.append((loc, *trees))

    def do_nofall(self, rest, loc, items):
        """「ここへは流れて来ない」の印を置く。check_fall() が見るだけで、バイトは出さない。"""
        if rest:
            raise Problem(f".nofall の後ろに余分な「{rest}」がある")
        self.add(items, "nofall", loc)

    # ---- マクロ ----
    def define_macro(self, rest, loc, lines, i, via):
        """.macro から .endm までを覚える。返す物は、次に読む行の番号。"""
        m = re.fullmatch(r"([A-Za-z_]\w*)[ \t]*(.*)", rest, re.A)
        params = [p.strip() for p in m.group(2).split(",")] if m and m.group(2) else []
        if not m or not all(NAME_RE.fullmatch(p) for p in params):
            self.fatal(loc, ".macro 名前 引数, 引数 の形で書く（名前は英数字と _）")
        name = m.group(1)
        if len(set(params)) != len(params):
            self.error(loc, f"マクロ {name} の引数の名前が重なっている")
        try:
            self.check_name(name)
            if name in self.macros:
                raise Problem(f"マクロ「{name}」が二重に決められている（最初は {self.macros[name][2]}）")
            if name in self.symbols:
                raise Problem(f"「{name}」はラベルか定数の名前と同じ")
        except Problem as e:
            self.error(loc, str(e))
        body = []
        while i < len(lines):
            file, number, text = lines[i]
            self.lines.append((Loc(file, number, via), text.rstrip(), []))
            i += 1
            m = DIRECTIVE_RE.match(strip_comment(text, strict=False).strip())
            word = m.group(1).lower() if m else None
            if word == "macro":
                self.fatal(Loc(file, number, via), f"マクロの中に .macro は書けない（{name} が .endm で閉じていないかも）")
            if word == "endm":
                if m.group(2):
                    self.fatal(Loc(file, number, via), f".endm の後ろに余分な「{m.group(2)}」がある")
                self.macros[name] = (params, body, loc)
                return i
            body.append((file, number, text))
        self.fatal(loc, f".macro {name} に合う .endm が無い")

    def expand_macro(self, name, rest, loc):
        """マクロの呼び出しを、引数を当てはめた行の並びに開いて処理する。"""
        params, body, _ = self.macros[name]
        args = self.macro_args(rest)
        if len(args) != len(params):
            raise Problem(f"マクロ {name} の引数は {len(params)} 個だが、{len(args)} 個ある")
        if len(loc.via) >= MAX_MACRO_DEPTH:
            self.fatal(loc, f"マクロの呼び出しが {MAX_MACRO_DEPTH} 段より深い（自分自身を呼んでいないか）")
        self.expansions += 1
        values = dict(zip(params, args))
        # ファイル名の続きに見えない形（__番号）にして、手で書いた名前とぶつかりにくくする
        values["@"] = f"__{self.expansions}"
        via = loc.via + (f"{loc} で呼んだマクロ {name}",)
        lines = []
        for file, number, text in body:
            def put(m):
                if m.group(1) not in values:
                    raise Problem(f"マクロ {name} に「{m.group()}」という引数は無い")
                return values[m.group(1)]
            try:
                parts = split_quotes(text)
                # 引用符の中は置き換えない
                text = "".join(p if quoted else PARAM_RE.sub(put, p) for quoted, p in parts) \
                    if "\\" in text else text
            except Problem as e:
                self.fatal(Loc(file, number, via), str(e))
            lines.append((file, number, text))
        self.process(lines, via)

    @staticmethod
    def macro_args(rest):
        """マクロの引数を文字のまま取り出す。
        「1+2」を渡して中で \\a*2 と書いた時に 1+2*2 と読まれないよう、計算を含む引数は [ ] で包む。"""
        if not rest:
            return []
        args, depth, current = [], 0, ""
        for quoted, part in split_quotes(rest):
            if quoted:
                current += part
                continue
            for c in part:
                depth += (c in "([") - (c in ")]")
                if c == "," and depth == 0:
                    args.append(current)
                    current = ""
                else:
                    current += c
        args.append(current)
        out = []
        for arg in (a.strip() for a in args):
            hashed = "#" if arg.startswith("#") else ""
            inner = arg[len(hashed):].strip()
            tokens = tokenize(inner)
            if not tokens:
                raise Problem("マクロの引数が空")
            # 1 つの単語と、全体が 1 組の ( ) の物は、包まなくても意味が変わらない
            depth, whole = 0, tokens[0] == ("op", "(")
            for n, token in enumerate(tokens):
                if token[0] == "op":
                    depth += (token[1] in "([") - (token[1] in ")]")
                if depth == 0 and n < len(tokens) - 1:
                    whole = False
            out.append(hashed + (inner if len(tokens) == 1 or whole else f"[{inner}]"))
        return out

    # ---- 式の計算 ----
    def symbol(self, name):
        if name not in self.symbols:
            raise Problem(f"未定義の名前「{name}」")
        return self.symbols[name]

    def moves(self, tree, trail=()):
        """式の値が、置く番地によって変わるか（ラベルか * を使っているか）を返す。"""
        if tree[0] == "here":
            return True
        if tree[0] == "sym":
            item = self.symbol(tree[1])
            if item.kind == "label":
                return True
            if tree[1] in trail:
                raise Problem(f"定数「{tree[1]}」が、自分自身の値を使っている")
            return self.moves(item.expr, trail + (tree[1],))
        # any() で早く止めると、後ろにある未定義の名前を見落とすので、必ず全部を調べる
        return max([self.moves(t, trail) for t in tree[2:]], default=False) if tree[0] != "num" else False

    def value(self, tree, here):
        """式を計算する。here は * の値。番地が決まった後か、番地に頼らない式にだけ使う。"""
        kind = tree[0]
        if kind == "num":
            return tree[1]
        if kind == "here":
            return here
        if kind == "sym":
            item = self.symbol(tree[1])
            if item.kind == "label":
                return item.address
            if tree[1] not in self.values:
                self.values[tree[1]] = self.value(item.expr, item.address)
            return self.values[tree[1]]
        a = self.value(tree[2], here)
        op = tree[1]
        if kind == "un":
            if op == "-":
                return -a
            # 16 ビットに収まらない値の「上位・下位」は、桁が落ちて間違いに気付けないので断る
            if not -0x8000 <= a <= 0xFFFF:
                raise Problem(f"「{op}」に渡した値 {a} が 16 ビットに収まらない")
            return a & 0xFF if op == "<" else (a >> 8) & 0xFF
        b = self.value(tree[3], here)
        if op == "/":
            if b == 0:
                raise Problem("0 で割っている")
            if a < 0 or b < 0:
                raise Problem("負の数の割り算は、端数の向きが紛らわしいので使えない")
            return a // b
        if op in ("<<", ">>"):
            if not 0 <= b <= 31:
                raise Problem(f"ずらす数 {b} が 0〜31 でない")
            return a << b if op == "<<" else a >> b
        return {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
                "&": lambda: a & b, "|": lambda: a | b, "^": lambda: a ^ b,
                "==": lambda: int(a == b), "!=": lambda: int(a != b), "<": lambda: int(a < b),
                ">": lambda: int(a > b), "<=": lambda: int(a <= b), ">=": lambda: int(a >= b),
                "&&": lambda: int(bool(a and b)), "||": lambda: int(bool(a or b))}[op]()

    def fixed_value(self, tree):
        """番地に頼らない式だけを計算する。.at・.ds・.if など、置く前に値が要る所で使う。"""
        if self.moves(tree):
            raise Problem("ここには、ラベルや * を使わない（定数だけで決まる）式を書く")
        return self.value(tree, 0)

    # ---- 2 長さを決める ----
    def all_items(self):
        for item in self.main:
            yield item
        for segment in self.segments:
            yield from segment.items

    def choose_sizes(self):
        """全部の Item の長さを決める。番地には頼らないので、組み立てが行ったり来たりしない。"""
        for item in self.all_items():
            try:
                for tree in item.exprs or ():
                    self.moves(tree)                     # 未定義の名前を、ここで全部まとめて見つける
                if item.kind == "inst":
                    item.mode = self.choose_mode(item)
                    item.size = MODE_SIZE[item.mode]
                elif item.kind == "db":
                    item.size = len(item.exprs)
                elif item.kind == "dw":
                    item.size = len(item.exprs) * 2
                elif item.kind == "ds":
                    item.size = self.fixed_value(item.expr)
                    if not 0 <= item.size <= ROM_SIZE:
                        raise Problem(f".ds の数 {item.size} が 0〜{ROM_SIZE} でない")
                elif item.kind == "const":
                    self.moves(item.expr)                # 使われない定数の書き間違いも見つける
            except Problem as e:
                self.error(item.loc, str(e))

    def choose_mode(self, item):
        """命令の方式を 1 つに決める。ゼロページにするかどうかの判断はここだけで行う。"""
        if item.form not in ADDRESS_FORMS:
            if item.expr is not None:
                self.moves(item.expr)                    # 未定義の名前を、ここで全部まとめて見つける
            return item.form
        zero, absolute = ADDRESS_FORMS[item.form]
        modes = OPCODES[item.mnemonic]
        moving = self.moves(item.expr)
        if item.suffix:
            return absolute if item.suffix == "w" else zero
        # 「LDA <TABLE」は、ほぼ必ず「LDA #<TABLE」の # の書き忘れ
        if moving and item.expr[0] == "un" and item.expr[1] in "<>":
            raise Problem(f"「{item.expr[1]}ラベル」を番地として使っている。値なら # を付ける。番地で正しいなら .b を付ける")
        if zero not in modes:
            return absolute
        if absolute not in modes:
            return zero
        if moving:
            return absolute
        return zero if 0 <= self.value(item.expr, 0) <= 0xFF else absolute

    # ---- 3 置く ----
    def place(self):
        """固定の並びに番地を付けて空きを集め、自由な区画を詰める。返す物は残った空き。"""
        gaps = []                                        # [始まり, バイト数]
        cursor = block = ROM_START                       # 今の番地と、今のひと続きの始まり
        for n, item in enumerate(self.main):
            if item.kind != "at":
                item.offset = cursor
                cursor += item.size
                continue
            try:
                target = self.fixed_value(item.expr)
                if not ROM_START <= target < ROM_END:
                    raise Problem(f".at の番地 {self.hex(target)} が ROM の範囲（$E000〜$FFFF）の外")
            except Problem as e:
                self.error(item.loc, str(e))
                item.offset = cursor
                continue
            if target < block:
                self.error(item.loc, f".at {self.hex(target)} は、もう通り過ぎた番地"
                                     f"（前の処理は {self.hex(block)} から。.at は番地の小さい順に書く）")
            elif target < cursor:
                self.error(item.loc, f".at {self.hex(target)} まで {cursor - target} バイトはみ出した"
                                     f"（前の処理は {self.hex(block)} から {self.hex(cursor - 1)} まで"
                                     f" {cursor - block} バイト、入るのは {target - block} バイト）")
            else:
                self.gap(gaps, cursor, target, block, self.main[:n])
            item.offset = cursor = block = target
        if cursor > ROM_END:
            last = self.main[-1]
            self.error(last.loc, f"ROM の終わり（$FFFF）から {cursor - ROM_END} バイトはみ出した"
                                 f"（最後の処理は {self.hex(block)} から {cursor - block} バイト）")
        else:
            self.gap(gaps, cursor, ROM_END, block, self.main)
        self.check()
        self.pack(gaps)
        return [tuple(g) for g in gaps]

    @staticmethod
    def hex(value):
        return f"${value:04X}" if value >= 0 else str(value)

    def gap(self, gaps, start, end, block, before):
        """start から end の手前までを空きとして記録する。続いている空きは 1 つにまとめる。"""
        if start == end:
            return
        if gaps and sum(gaps[-1]) == start:
            gaps[-1][1] += end - start
        else:
            gaps.append([start, end - start])
        # 注意 1：空きの直前が RTS などでないと、埋めた値や別の処理へそのまま進んでしまう
        self.check_fall(before, "この後ろは空き")
        # 注意 2：ラベルだけで中身が無いと、そのラベルを呼んだ時に別の処理へ飛んでしまう
        if start == block:
            for item in reversed(before):
                if item.kind == "at":
                    break
                if item.kind == "label":
                    self.warn(item.loc, f"ラベル {item.name} の場所に中身が無い（空きを指している）")
        else:
            self.note_hollow(before)

    def note_hollow(self, items):
        """並びの最後で、中身が後ろに続かないラベルを覚える。データの終わりの印として正しく使う事が
        多いので、ここでは注意を出さない。命令の飛び先に使われた時だけ、check_target() が注意を出す。"""
        for item in reversed(items):
            if item.size or item.kind == "at":
                break
            if item.kind == "label":
                self.hollow.add(item.name)

    def check_target(self, item):
        """JMP・JSR・分岐の飛び先が、中身の無いラベルなら注意を出す。JMP (番地) は表を読むので見ない。"""
        if item.mode != "rel" and (item.mnemonic not in ("JMP", "JSR") or item.mode != "abs"):
            return
        tree = item.expr
        # 「別名 = ラベル」と決めた定数は、元のラベルまでたどる
        while tree[0] == "sym" and self.symbols[tree[1]].kind == "const":
            tree = self.symbols[tree[1]].expr
        if tree[0] == "sym" and tree[1] in self.hollow:
            self.warn(item.loc, f"{item.mnemonic} の飛び先のラベル {tree[1]} の場所に中身が無い"
                                f"（空きか、関係の無い処理へ飛ぶ）")

    def check_fall(self, items, reason):
        """並びの最後が、次へ流れ込む命令で終わっていたら注意を出す。"""
        for item in reversed(items):
            if item.kind in ("at", "nofall"):            # at は中身の無い固定の場所。注意 2 の方で出す
                return
            if item.size:
                if item.kind == "inst" and item.mnemonic not in STOPPERS:
                    self.warn(item.loc, f"{item.mnemonic} の後ろに何も無く、次の番地へそのまま進む（{reason}）")
                return

    def pack(self, gaps):
        """自由な区画を大きい順に、入る空きのうち一番小さい所へ置く（大きい空きを残すため）。
        同じ大きさなら名前の順、同じ大きさの空きなら番地の小さい方。
        それで入り切らず、合計では足りている時は、焼きなまし法（anneal）で PACK_TRIES 回まで試す。
        乱数の種を決めてあるので、結果はいつも同じになる。"""
        for segment in self.segments:
            offset = 0
            for item in segment.items:
                item.offset = offset
                offset += item.size
            segment.size = offset
            if offset == 0 and any(i.kind == "label" or self.moves(i.expr) for i in segment.items if i.kind in ("label", "const")):
                self.error(segment.loc, f"自由な区画 {segment.name} に中身が無く、ラベルの場所が決められない")
            self.check_fall(segment.items, f"自由な区画 {segment.name} の終わり")
            self.note_hollow(segment.items)
            inside = {i.name: i.offset for i in segment.items if i.kind == "label"}
            pages = []
            for loc, start, end in segment.pages:
                if start[1] not in inside or end[1] not in inside:
                    self.error(loc, f".onepage のラベルが、自由な区画 {segment.name} の中に無い")
                elif not 0 <= inside[end[1]] - inside[start[1]] < 256:
                    self.error(loc, ".onepage の範囲が、1 ページ（256 バイト）に入らないか、順番が逆")
                else:
                    pages.append((inside[start[1]], inside[end[1]]))
            segment.pages = pages
        order = sorted((s for s in self.segments if s.size), key=lambda s: (-s.size, s.name))

        def put(order):
            """区画をこの順番で置いてみる。返す物：(区画と番地の組, 残った空き, 入らなかった区画)"""
            rest, placed, left = [list(g) for g in gaps], [], []
            for segment in order:
                fits = [g for g in rest if g[1] >= segment.size]
                if not fits:
                    left.append(segment)
                    continue
                best = min(fits, key=lambda g: (g[1], g[0]))
                placed.append((segment, best[0]))
                best[0] += segment.size
                best[1] -= segment.size
            return placed, rest, left

        def kept(placed):
            """この置き方で、全部の .onepage が守られるか。"""
            return all(segment.one_page(base) for segment, base in placed)

        def settle(home, dice):
            """分け方（区画 → 空きの番号）のとおりに並べる。.onepage を守れるまで、空きの中の並べ順を変えてみる。
            返す物：put と同じ形。守れる順が見つからなければ None"""
            pairs = list(zip(order, home))
            for _ in range(PACK_SHUFFLES):
                rest, placed = [list(g) for g in gaps], []
                for segment, k in pairs:
                    placed.append((segment, rest[k][0]))
                    rest[k][0] += segment.size
                    rest[k][1] -= segment.size
                if kept(placed):
                    return placed, rest, []
                dice.shuffle(pairs)
            return None

        def anneal(dice):
            """焼きなまし法：どの区画をどの空きに入れるかをでたらめに変えていき、はみ出しの合計が 0 になる分け方を探す。
            始めは悪くなる変え方も時々受け入れ、だんだん受け入れなくする（途中の良くない分け方で止まらないように）。
            返す物：put と同じ形。見つからなければ None"""
            room, size = [g[1] for g in gaps], [s.size for s in order]
            home = [room.index(max(room))] * len(order)      # 区画 → 入れる空きの番号。始めは全部をいちばん大きい空きに
            used = [0] * len(room)
            used[home[0]] = sum(size)
            excess = sum(size) - max(room)                   # はみ出しの合計
            if excess <= 0:                                  # 1 つの空きに全部入る（.onepage のために並べ直しに来た時だけ）
                done = settle(home, dice)
                if done:
                    return done
                excess = 0
            if len(room) == 1:                               # 動かせる先が無い
                return None
            for step in range(PACK_STEPS):
                heat = 12 * (1 - step / PACK_STEPS) ** 2 + 0.15      # 受け入れやすさ（バイト）。試して、よく見つかった値
                one, two = dice.randrange(len(order)), None
                if dice.random() < 0.5:                      # 半分は 1 つを別の空きへ移し、半分は 2 つを入れ替える
                    new = dice.randrange(len(room))
                else:
                    two = dice.randrange(len(order))
                    new = home[two]
                old = home[one]
                if old == new:
                    continue
                move = size[one] - (0 if two is None else size[two])
                change = (max(0, used[old] - move - room[old]) + max(0, used[new] + move - room[new])
                          - max(0, used[old] - room[old]) - max(0, used[new] - room[new]))
                if change > 0 and dice.random() >= math.exp(-change / heat):
                    continue
                used[old] -= move
                used[new] += move
                home[one] = new
                if two is not None:
                    home[two] = old
                excess += change
                if excess == 0:
                    return settle(home, dice)
            return None

        first = result = put(order)
        if (first[2] or not kept(first[0])) and sum(s.size for s in order) <= sum(g[1] for g in gaps):
            dice = random.Random(0)
            for _ in range(PACK_TRIES):
                result = anneal(dice)
                if result:
                    break
            else:
                result = first                           # 見つからない時は、始めの置き方でエラーを出す
        placed, rest, left = result
        for segment, base in placed:
            segment.base = base
            if not left and not segment.one_page(base):
                self.error(segment.loc, f"自由な区画 {segment.name} の .onepage を守れる置き方が見つからない")
        gaps[:] = [g for g in rest if g[1]]
        biggest = max((g[1] for g in gaps), default=0)
        for segment in left:
            self.error(segment.loc, f"自由な区画 {segment.name}（{segment.size} バイト）が入る空きが無い。"
                                    f"残った一番大きい空きは {biggest} バイトで、{segment.size - biggest} バイト足りない")
        if left:                                         # 最後の 1 件に、全体の足りなさを添える
            self.errors[-1] += (f"。入らない区画は {len(left)} 個・合計 {sum(s.size for s in left)} バイト、"
                                f"残った空きは {len(gaps)} か所・合計 {sum(g[1] for g in gaps)} バイト")

    # ---- 4 書く ----
    @staticmethod
    def in_range(value, low, high, what):
        """値が範囲に入っていなければエラー。黙って下の桁だけを使う事はしない。"""
        if not low <= value <= high:
            shown = f"${value:X}（{value}）" if value >= 0 else str(value)
            raise Problem(f"{what} {shown} が範囲（{low}〜{high}）の外")
        return value

    def encode(self, item):
        """Item 1 つをバイト列にする。"""
        here = item.address
        if item.kind == "db":
            return bytes(self.in_range(self.value(t, here), -128, 255, "1 バイトの値") & 0xFF for t in item.exprs)
        if item.kind == "dw":
            words = [self.in_range(self.value(t, here), -32768, 65535, "2 バイトの値") & 0xFFFF for t in item.exprs]
            return b"".join(w.to_bytes(2, "little") for w in words)
        if item.kind == "ds":
            fill = self.in_range(self.value(item.exprs[0], here), -128, 255, "埋める値") & 0xFF
            return bytes([fill]) * item.size
        opcode = bytes([OPCODES[item.mnemonic][item.mode]])
        if item.expr is None:
            return opcode
        value = self.value(item.expr, here)
        if item.mode == "imm":
            return opcode + bytes([self.in_range(value, -128, 255, "# の値") & 0xFF])
        if item.mode == "rel":
            self.in_range(value, 0, 0xFFFF, "分岐先の番地")
            # 6502 の分岐は、次の命令の番地（この命令の番地 + 2）からの差を 1 バイトで持つ
            # 番地は 16 ビットで一回りする（$FFFF の次は $0000）ので、差を近い方の向き（-32768〜32767）に直す
            distance = ((value - (here + 2) + 0x8000) & 0xFFFF) - 0x8000
            if not -128 <= distance <= 127:
                over = distance - 127 if distance > 0 else -128 - distance
                raise Problem(f"{item.mnemonic} の分岐先 {self.hex(value)} が遠すぎる"
                              f"（差は {distance}。届くのは -128〜127 で、{over} バイト超えている）")
            return opcode + bytes([distance & 0xFF])
        if MODE_SIZE[item.mode] == 2:
            return opcode + bytes([self.in_range(value, 0, 255, "ゼロページの番地")])
        self.in_range(value, 0, 0xFFFF, "番地")
        if item.mode == "ind" and value & 0xFF == 0xFF:
            # 6502 の癖：$xxFF から読むと、上位の桁を次のページでなく同じページの頭から読む
            self.warn(item.loc, f"JMP ({self.hex(value)}) は、6502 の癖で飛び先の上位を {self.hex(value & 0xFF00)} から読む")
        return opcode + value.to_bytes(2, "little")

    def run(self, path):
        """入力ファイルを組み立てて Result を返す。失敗なら AsmError。"""
        self.read_file(path, os.path.basename(path))
        self.check()
        self.choose_sizes()
        fill = DEFAULT_FILL
        if self.fill_item:
            try:
                fill = self.in_range(self.fixed_value(self.fill_item[1]), 0, 255, ".gapfill の値")
            except Problem as e:
                self.error(self.fill_item[0], str(e))
        self.check()
        free = self.place()
        self.check()

        # ここから先は番地が決まっている。長さを決める段で覚えた定数の値を捨て、計算し直す
        self.values.clear()
        rom, written = bytearray([fill]) * ROM_SIZE, bytearray(ROM_SIZE)
        for item in self.all_items():
            try:
                if item.kind == "const":
                    self.value(("sym", item.name), 0)
                # .ds 0 は何も置かないが、埋める値の間違いは見つけたいので encode() まで進める
                if not item.size and item.kind != "ds":
                    continue
                item.data = self.encode(item)
                if item.kind == "inst":
                    self.check_target(item)
            except Problem as e:
                self.error(item.loc, str(e))
                continue
            if not item.size:
                continue
            # 念のための確かめ：長さの約束が違う・同じ場所に 2 回書く時は、このアセンブラー自身の間違い
            start = item.address - ROM_START
            end = start + item.size
            if len(item.data) != item.size or start < 0 or end > ROM_SIZE or any(written[start:end]):
                raise RuntimeError(f"アセンブラーの内部の間違い：{item.loc}")
            rom[start:end] = item.data
            written[start:end] = b"\x01" * item.size
        self.check()
        if ROM_SIZE - sum(written) != sum(n for _, n in free):
            raise RuntimeError("アセンブラーの内部の間違い：空きの合計が合わない")

        labels = {n: i.address for n, i in self.symbols.items() if i.kind == "label"}
        constants = {n: self.values[n] for n, i in self.symbols.items() if i.kind == "const"}
        segments = sorted((s.base, s.size, s.name) for s in self.segments if s.size)
        return Result(bytes(rom), labels, constants, free, segments, self.warnings, fill, self.lines)


def assemble(path):
    """入力ファイルの場所を受け取り、Result を返す。エラーなら AsmError を投げる。ファイルは書かない。"""
    return Assembler().run(os.fspath(path))


# ---------------------------------------------------------------------------
# コマンドとしての入り口
# ---------------------------------------------------------------------------
class Arguments(argparse.ArgumentParser):
    """引数の間違いでも、終わりの番号を 1 にする（決まりでは 2 になるため）。"""
    def error(self, message):
        self.exit(1, f"引数の間違い：{message}\n{self.format_usage()}")


def same_file(a, b):
    """2 つの場所が同じファイルか。まだ無いファイルは名前で比べ、両方あれば実体（ハードリンクなど）でも比べる。
    Windows は大文字と小文字を区別しないので、normcase でそろえてから比べる。"""
    if os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b)):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:                                      # どちらかがまだ無い
        return False


def write_all(outputs):
    """main() から呼ぶ。outputs＝[(書き先, バイト列)] を全部書く。1 つでも失敗したら全部を前の中身に戻し、
    (失敗した書き先, OSError) を返す。うまくいけば None。
    順番：全部を隣の一時ファイルに書く → 前の中身を覚える → 1 つずつ置き換える。
    フォルダが無い・容量が足りないといった失敗は、置き換えを始める前に見つかる。"""
    ready, done = [], []         # 置き換えを待つ物 (書き先, 実際の場所, 一時ファイル)／置き換えた物 (実際の場所, 前の中身)
    path = None
    try:
        for path, data in outputs:
            if os.path.exists(path) and not os.path.isfile(path):
                with open(path, "wb") as f:              # NUL などの機器。置き換えられないので直接書く
                    f.write(data)
                continue
            real = os.path.realpath(path)                # リンクなら、リンクでなく指している先を置き換える
            temporary = f"{real}.{os.getpid()}.tmp"      # 同じフォルダに置く（別のドライブからは置き換えられない）
            with open(temporary, "xb") as f:
                ready.append((path, real, temporary))
                f.write(data)
        olds = []
        for path, real, _ in ready:
            old = None                                   # None は「前は無かった」
            if os.path.exists(real):
                with open(real, "rb") as f:
                    old = f.read()
            olds.append(old)
        for (path, real, temporary), old in zip(ready, olds):
            os.replace(temporary, real)
            done.append((real, old))
    except OSError as e:
        for real, old in done:
            try:
                if old is None:
                    os.remove(real)
                else:
                    with open(real, "wb") as f:
                        f.write(old)
            except OSError as again:                     # 戻せない物は黙っていない
                print(f"失敗：{os.path.basename(real)} を前の中身に戻せない（{again.strerror}）", file=sys.stderr)
        return path, e
    finally:
        for _, _, temporary in ready:                    # 置き換えた物はもう無い。残った物だけを消す
            if os.path.exists(temporary):
                os.remove(temporary)
    return None


def main(argv=None):
    # Windows の画面の文字コードに無い字でも止まらないよう、UTF-8 で出す
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = Arguments(description="6502 アセンブラー（8192 バイトの ROM、$E000〜$FFFF）")
    parser.add_argument("source", metavar="入力.asm")
    parser.add_argument("-o", dest="rom", required=True, metavar="出力.rom")
    parser.add_argument("--sym", metavar="ファイル", help="ラベルの一覧")
    parser.add_argument("--lst", metavar="ファイル", help="リスト")
    parser.add_argument("--free", metavar="ファイル", help="空きの表")
    args = parser.parse_args(argv)

    assembler = Assembler()
    try:
        result = assembler.run(args.source)
    except AsmError as e:
        print("\n".join(e.errors), file=sys.stderr)
        print(f"失敗：エラー {len(e.errors)} 件。何も書いていない（{args.rom} が前からあれば、古いまま）", file=sys.stderr)
        return 1
    for text in result.warnings:
        print(f"注意 {text}", file=sys.stderr)

    outputs = [(args.rom, result.rom)]
    for path, make in ((args.sym, result.symbol_text), (args.lst, result.listing_text), (args.free, result.free_text)):
        if path:
            outputs.append((path, make().encode("utf-8")))
    # 書き先がソースや、別の出力と同じファイルなら、上書きで失う前に止める
    places = [p for p, _ in outputs]
    if any(same_file(p, q) for n, p in enumerate(places) for q in places[n + 1:] + assembler.sources):
        print("失敗：出力のファイル名が、ソースか別の出力と同じ", file=sys.stderr)
        return 1
    failed = write_all(outputs)
    if failed:
        print(f"失敗：{failed[0]} に書けない（{failed[1].strerror}）", file=sys.stderr)
        return 1
    biggest = max((n for _, n in result.free), default=0)
    print(f"{args.rom}：{len(result.rom)} バイト、CRC32 {zlib.crc32(result.rom):08x}、"
          f"空き {result.free_total} バイト（一番大きい所 {biggest}）、自由な区画 {len(result.segments)} 個、"
          f"注意 {len(result.warnings)} 件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
