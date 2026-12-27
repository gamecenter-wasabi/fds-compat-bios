# -*- coding: utf-8 -*-
"""asm6502.py の試験

動かし方：python test_asm6502.py          （このフォルダでなくてもよい）
やり方：短いソースを一時フォルダに書いて組み立て、出たバイト・番地・エラーの文を、手で決めた答えと比べる。
独立の確かめ：別に書かれた逆アセンブラー dis65.py で、全部の命令を往復させる。
  dis65.py はこのリポジトリに入っていない（場所は local_settings.json の disassembler か、環境変数 FDS_DIS65 で決める）。
  無い時は、その 2 つの試験だけを飛ばし、「skipped」と出す。
一時ファイルは、local_settings.json の temp_dir（無ければ OS の一時フォルダ）に作り、終わったら消す。
"""
import contextlib
import hashlib
import importlib.util
import io
import os
import sys
import tempfile
import tokenize
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import asm6502                                        # noqa: E402
from asm6502 import OPCODES, AsmError, assemble       # noqa: E402
from local_settings import setting                    # noqa: E402

DIS65 = os.environ.get("FDS_DIS65") or setting("disassembler") or ""    # 空の文字なら、照合の試験を飛ばす
TMP = setting("temp_dir", "asm6502_test") or os.path.join(tempfile.gettempdir(), "asm6502_test")
os.makedirs(TMP, exist_ok=True)

# アドレス方式ごとの、引数の書き方（独立の逆アセンブラーが出す形と同じ）
SHAPES = dict(imp="", acc="A", imm="#${0:02X}", zp="${0:02X}", zpx="${0:02X},x", zpy="${0:02X},y",
              abs="${0:04X}", absx="${0:04X},x", absy="${0:04X},y", ind="(${0:04X})",
              indx="(${0:02X},x)", indy="(${0:02X}),y", rel="${0:04X}")
ONE_BYTE = ("imm", "zp", "zpx", "zpy", "indx", "indy")


class Base(unittest.TestCase):
    """全部の試験で使う、組み立ての手伝い。"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(folder.cleanup)
        self.dir = folder.name

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return path

    @staticmethod
    def read(path):
        with open(path, "rb") as f:
            return f.read()

    def build(self, text, **others):
        """text を main.asm として組み立てる。others は「名前=中身」で、名前.inc というファイルになる。"""
        for name, body in others.items():
            self.write(name + ".inc", body)
        return assemble(self.write("main.asm", text))

    def code(self, text, count):
        """text を組み立て、ROM の頭から count バイトを 16 進の文字で返す。"""
        return self.build(text).rom[:count].hex()

    def fails(self, text, *expected, **others):
        """text がエラーになり、エラーの文に expected が全部入っている事を確かめる。"""
        with self.assertRaises(AsmError, msg=f"エラーにならなかった：{text!r}") as caught:
            self.build(text, **others)
        message = "\n".join(caught.exception.errors)
        for part in expected:
            self.assertIn(part, message)
        return caught.exception.errors


def load_dis65():
    spec = importlib.util.spec_from_file_location("dis65", DIS65)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def operand(mode, value):
    return SHAPES[mode].format(value)


class Encoding(Base):
    """命令の符号化"""

    def every_line(self):
        """全命令 × 全方式を、端の値も含めて並べる。1 行は (命令, 方式, 引数の値)。"""
        for mnemonic, modes in sorted(OPCODES.items()):
            for mode in sorted(modes):
                if mode in ("imp", "acc"):
                    values = [0]
                elif mode == "rel":
                    values = [-128, -1, 0, 127]       # ここでは差。使う時に番地へ直す
                elif mode in ONE_BYTE:
                    values = [0x00, 0x12, 0x80, 0xFF]
                else:
                    values = [0x0000, 0x00FF, 0x0100, 0x1234, 0xFFFE]
                for value in values:
                    yield mnemonic, mode, value

    @unittest.skipUnless(os.path.exists(DIS65), "独立の逆アセンブラー dis65.py が無い")
    def test_all_opcodes_with_independent_disassembler(self):
        """組み立てた ROM を dis65.py で読み、元の書き方に戻るかを全部の行で比べる。"""
        dis65 = load_dis65()
        lines, expected, at = [], [], 0xE000
        for mnemonic, mode, value in self.every_line():
            if mode == "rel":
                if at + 2 + value < 0xE000:           # ROM の頭では後ろ向きに飛べないので、前へ進めておく
                    lines.append(".ds 128, $EA")
                    expected += ["NOP "] * 128
                    at += 128
                value += at + 2
            text = operand(mode, value)
            # 256 より小さい番地を 16 ビットの命令で書くには .w が要る（JMP など、ゼロページの無い命令では無くてもよい）
            forced = ".w" if mode in ("abs", "absx", "absy") and value < 0x100 else ""
            lines.append(f"{mnemonic}{forced} {text}")
            expected.append(f"{mnemonic} {text}")
            at += asm6502.MODE_SIZE[mode]
        rom = os.path.join(self.dir, "all.rom")
        with open(rom, "wb") as f:
            f.write(self.build("\n".join(lines)).rom)
        got = [line[6:] for line in dis65.dis(rom, 0xE000, at)]
        self.assertEqual(len(got), len(expected))
        for g, e in zip(got, expected):
            self.assertEqual(g.strip(), e.strip())

    @unittest.skipUnless(os.path.exists(DIS65), "独立の逆アセンブラー dis65.py が無い")
    def test_opcode_table_covers_the_same_151(self):
        """逆向き：dis65.py が知っている命令の番号が、こちらの表と過不足なく同じか。"""
        names = dict(zip(("", "A", "#", "zp", "zp,x", "zp,y", "abs", "abs,x", "abs,y", "(abs)", "(zp,x)", "(zp),y", "rel"),
                         ("imp", "acc", "imm", "zp", "zpx", "zpy", "abs", "absx", "absy", "ind", "indx", "indy", "rel")))
        theirs = {op: (m, names[mode]) for op, (m, mode) in load_dis65().T.items()}
        ours = {op: (m, mode) for m, modes in OPCODES.items() for mode, op in modes.items()}
        self.assertEqual(len(ours), 151)
        self.assertEqual(ours, theirs)

    def test_table_is_frozen(self):
        """dis65.py が無い時でも表の書き換えに気付けるよう、往復で確かめた表の指紋を覚えておく。"""
        text = "".join(f"{m}{mode}{op:02x};" for m, t in sorted(OPCODES.items()) for mode, op in sorted(t.items()))
        self.assertEqual(sum(len(t) for t in OPCODES.values()), 151)
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest()[:16], "9b28d1c248a862be")

    def test_missing_modes_are_errors(self):
        """命令に無い方式は、1 つ残らずエラーになる（56 命令 × 13 方式 − 151）。"""
        count = 0
        for mnemonic, modes in OPCODES.items():
            for mode in SHAPES:
                if mode in modes or mode == "rel":
                    continue
                if mode == "imp" and "acc" in modes:  # ASL だけの行は ASL A の事
                    continue
                if mode == "abs" and "rel" in modes:  # 分岐に番地を書くのは正しい書き方
                    continue
                suffix = {"zp": ".b", "abs": ".w"}.get(mode[:2] if mode[0] == "z" else mode[:3], "")
                self.fails(f"{mnemonic}{suffix} {operand(mode, 0x10)}", "main.asm:1: ")
                count += 1
        # 56×13=728 から、有る 151 と、上で飛ばした rel の無い 48・imp の 4・abs の 8 を引いた数
        self.assertEqual(count, 728 - 151 - 48 - 4 - 8)

    def test_zero_page_choice(self):
        self.assertEqual(self.code("LDA $12", 2), "a512")
        self.assertEqual(self.code("LDA $0012", 2), "a512")
        self.assertEqual(self.code("LDA $FF\nLDA $100", 5), "a5ffad0001")
        self.assertEqual(self.code("LDA.w $12", 3), "ad1200")
        self.assertEqual(self.code("lda.W $12,x", 3), "bd1200")
        self.assertEqual(self.code("LDA $12,Y", 3), "b91200")      # LDA に「ゼロページ,Y」は無い
        self.assertEqual(self.code("LDX $12,Y", 2), "b612")
        self.assertEqual(self.code("JMP $12", 3), "4c1200")
        self.assertEqual(self.code("LDA P\nP = Q+1\nQ = $10", 2), "a511")   # 後ろで決まる定数
        self.assertEqual(self.code("T: LDA T\nLDA.b T-$E000", 5), "ad00e0a500")
        self.fails("LDA.b $100", "main.asm:1", "ゼロページ")
        self.fails("STX $100,Y", "ゼロページ")
        self.fails("LDA.x $10", ".b と .w")
        self.fails("LDA.w #1", ".w")
        self.fails("LDX.b $10,X")
        self.fails("LDA.b $10,Y", "方式が無い")
        self.fails("T: LDA <T", "# を付ける")

    def test_branches(self):
        self.assertEqual(self.code("a1: BNE a1\nBNE *+2\nBEQ .x\n.x:", 6), "d0fed000f000")
        self.assertEqual(self.code("BNE t\n.ds 127\nt:", 2), "d07f")
        self.assertEqual(self.code("t: .ds 126\nBNE t", 128)[-4:], "d080")
        self.fails("BNE t\n.ds 128\nt:", "main.asm:1: ", "1 バイト超えて")
        self.fails("t: .ds 127\nBNE t", "main.asm:2: ", "1 バイト超えて")

    def test_branch_wraps_at_64k(self):
        """番地は $FFFF の次が $0000。$FFF0 の分岐の次は $FFF2 で、そこから 14（$0E）進むと $0000。"""
        self.assertEqual(self.build(".at $FFF0\nBNE $0000").rom[0x1FF0:0x1FF2].hex(), "d00e")
        self.assertEqual(self.build(".at $FFF0\nBNE $0071").rom[0x1FF0:0x1FF2].hex(), "d07f")   # 届く端
        self.fails(".at $FFF0\nBNE $0072", "main.asm:2: ", "1 バイト超えて")
        self.fails("BNE $0000", "遠すぎる")

    def test_indirect_needs_matching_brackets(self):
        for text in ("JMP ($1234]", "LDA ($10],Y", "LDA ($10,X]", "LDA ($10]", "LDA ([$10),Y"):
            self.fails(text, "main.asm:1: ", "合う「")
        self.fails(".macro j v\nJMP \\v\n.endm\nj ($1234]", "合う「)」")
        self.assertEqual(self.code("LDA ([$10+1]*2),Y\nLDA ([$10],X)", 4), "b122a110")     # 中の [ ] は使える


class Expressions(Base):
    """式"""

    def test_values(self):
        for text, value in {
            "1+2*3": 7, "(1+2)*3": 9, "[1+2]*3": 9, "10-3-2": 5, "7/2": 3, "$1F&%1010|1": 0x0B,
            "6^3": 5, "1<<4+1": 32, "$80>>3": 16, "<$1234": 0x34, ">$1234": 0x12, "<($12FF+1)": 0,
            "(<$12FF)+1": 256, "1+<$1234": 0x35, "'A'": 65, "';'": 59, "'\"'": 34, "'''": 39,
            "-1+3": 2, "-(1+2)+5": 2, "*": 0xE000, "*/2**/$E000": 0x7000 * 0xE000 // 0xE000,
        }.items():
            self.assertEqual(self.code(f".dw {text}", 2), value.to_bytes(2, "little").hex(), text)
        self.assertEqual(self.code(".db -1, 255, 'a', \"a;b\" ; 注釈", 6), "ffff61613b62")
        self.assertEqual(self.code("LDA #-128\nLDA #255", 4), "a980a9ff")
        self.assertEqual(self.code("NOP\n.dw *, *", 5), "ea01e001e0")   # * は行の頭の番地
        self.assertEqual(self.code("H = *\nNOP\n.dw H, K\nK = *+1", 5), "ea00e006e0")

    def test_errors(self):
        for text, part in {
            "LDA #256": "範囲", "LDA #-129": "範囲", ".db 256": "範囲", ".dw $10000": "範囲", "LDA $10000": "範囲",
            "LDA -1": "範囲", ".db 1+": "途中", ".db (1": "合う", ".db 1)": "余分", ".db 1 2": "余分", ".db 1,": "空",
            ".db": "空", ".db 1/0": "0 で割", ".db 1<<99": "0〜31", ".dw <T+1\nT:": "紛らわしい", "LDA #<1|2": "紛らわしい",
            ".db $1G": "数の書き方", ".db 0x10": "数の書き方", ".db %102": "数の書き方", ".db 12ab": "数の書き方",
            ".db 'ab'": "引用符", ".db \"ab": "引用符", ".db 'あ'": "ASCII", ".db \"あ\"": "ASCII", ".db \"\"": "空の文字列",
            ".db １": "書けない文字", ".db 1<2": "余分", ".db >$12345": "16 ビット", ".db X": "レジスター",
            "LDA (1)": "方式", "LDA (1),X": "[ ]", "LDA (1,Y)": "余分", ".dw \"ab\"": "書けない",
        }.items():
            self.fails(text, "main.asm:1: ", part)


class Names(Base):
    """ラベル・定数"""

    def test_locals(self):
        r = self.build("f: .x: JMP .x\ng: .x: JMP .x\nJMP f.x\nv = .x")
        self.assertEqual(r.rom[:9].hex(), "4c00e04c03e04c00e0")
        self.assertEqual(r.labels, {"f": 0xE000, "f.x": 0xE000, "g": 0xE003, "g.x": 0xE003})
        self.assertEqual(r.constants, {"v": 0xE003})

    def test_errors(self):
        self.fails("NOP\nJMP nai", "main.asm:2: ", "未定義の名前「nai」")
        self.fails("JMP .nai\n", "親になるラベル")
        self.fails("f: JMP .nai\n", "未定義の名前「f.nai」")
        self.fails("f:\ng:\nf:", "main.asm:3: ", "二重", "main.asm:1")
        self.fails("f: .x:\n.x:", "main.asm:2: ", "二重")
        self.fails("P = 1\nP = 1", "main.asm:2: ", "二重")
        self.fails("P = 1\nP:", "main.asm:2: ", "二重")
        self.fails("P = Q\nQ = P", "自分自身")
        self.fails("P = nai", "main.asm:1: ", "未定義")            # 使われない定数でも見つける
        self.fails("LDA: NOP", "命令かレジスター")
        self.fails("x = 1", "命令かレジスター")
        self.fails("f\n", "知らない命令「f」")
        self.fails("f:\n.loop\n", "知らない指示「.loop」")
        self.fails("f:\n.at: NOP", "指示の名前")
        self.fails("LAD #1", "知らない命令")
        # 1 回でまとめて見つける
        self.assertEqual(len(self.fails("JMP n1\nLDA n2\n.db n3\nLDA #n4\nBNE n5\n.if 0\nJMP n6\n.endif")), 5)


class Directives(Base):
    """.include .ds .if .macro"""

    def test_include(self):
        os.makedirs(os.path.join(self.dir, "sub"))
        self.write("sub/a.inc", '.include "b.inc"\nLDA #V\n')
        self.write("sub/b.inc", "V = 5\n")                          # a.inc から見た場所で探す
        self.assertEqual(self.code('.include "sub/a.inc"\nLDX #V', 4), "a905a205")
        self.fails('NOP\n.include "nai.inc"', "main.asm:2: ", "読めない")
        self.fails('.include "a.inc"', "a.inc:2: ", "未定義", a="NOP\nJMP nai")
        self.fails('.include "a.inc"', "自分自身", a='.include "main.asm"')
        self.fails('.include "a.inc"\n.endif', ".endif が無い", a=".if 1")
        self.fails(".include a.inc", "の形で書く")

    def test_ds(self):
        self.assertEqual(self.code(".ds 2\n.ds 3,$AA\n.ds 0\nNOP", 6), "0000aaaaaaea")
        self.fails(".ds -1", "0〜8192")
        # 長さが 0 でも、埋める値は調べる。区画の中に .ds 0 だけがあってもよい
        self.fails(".ds 0,$100", "main.asm:1: ", "埋める値")
        self.fails(".ds 0,1/0", "main.asm:1: ", "0 で割")
        self.assertEqual(self.build(".segment s\n.ds 0,1\n.endsegment").free, [(0xE000, 8192)])
        self.fails("f: .ds *-f", "定数だけ")
        self.fails(".ds 1,2,3", "の形で書く")

    def test_if(self):
        text = "V = {0}\n.if V == 1 && 1 < 2\n.db 1\n.if 0\n.db 9\n.else\n.db 2\n.endif\n.else\n.db 3\n.endif\n.db 4"
        self.assertEqual(self.code(text.format(1), 3), "010204")
        self.assertEqual(self.code(text.format(0), 2), "0304")
        # 使わない側では、中の .if も未定義の名前も調べない
        self.assertEqual(self.code(".if 0\n.if nai\nLAD 1\n.else\n.endif\n.else\n.db 7\n.endif", 1), "07")
        self.fails(".if V\n.endif\nV = 1", "main.asm:1: ", "この行より前")
        self.fails("f: NOP\n.if f\n.endif", "main.asm:2: ")
        self.fails(".else", "合う .if")
        self.fails(".endif", "合う .if")
        self.fails("NOP\n.if 1\nNOP", "main.asm:2: ", ".endif が無い")
        self.fails(".if 1\n.else\n.else\n.endif", "main.asm:3: ")

    def test_macro(self):
        self.assertEqual(self.code(".macro m v, r\nLDA \\v,\\r\n.db \\v*2\n.endm\nm $10+1, X", 3), "b51122")
        self.assertEqual(self.code(".macro m v\nLDA \\v\n.endm\nm #1+2\nm #<$1234\nm $1234", 7), "a903a934ad3412")
        self.assertEqual(self.code(".macro j v\nJMP \\v\n.endm\nj ($1234)", 3), "6c3412")
        self.assertEqual(self.code(".macro w\n.l\\@: BNE .l\\@\n.endm\nf: w\nw", 4), "d0fed0fe")
        self.assertEqual(self.code(".macro s t\n.db \\t, \"\\t\"\n.endm\ns \"a,;\"", 5), "612c3b5c74")
        self.assertEqual(self.code(".macro a1 v\n.db \\v\n.endm\n.macro b1 v\n.if \\v > 1\na1 \\v\n.endif\n.endm\nb1 1\nb1 2", 1), "02")
        errors = self.fails(".macro m v\nLDA #\\v\n.endm\nNOP\nm 256", "main.asm:2: ", "main.asm:5 で呼んだマクロ m")
        self.assertEqual(len(errors), 1)
        self.fails(".macro m v\n.endm\nm", "1 個だが、0 個")
        self.fails(".macro m\n.endm\nm 1", "0 個だが、1 個")
        self.fails(".macro m v\n.db \\w\n.endm\nm 1", "引数は無い")
        self.fails(".macro m\nm\n.endm\nm", "段より深い")
        self.fails(".macro m\nNOP", ".endm が無い")
        self.fails(".endm", ".macro が無い")
        self.fails(".macro m\n.endm\n.macro m\n.endm", "main.asm:3: ", "二重")
        self.fails(".macro lda\n.endm", "命令か")
        self.fails(".macro m\n.db \"a\n.endm\nm", "main.asm:2: ", "引用符")
        self.fails(".macro m v\n.db \\v, \"a\n.endm\nm 1", "main.asm:2: ", "引用符")


class Placement(Base):
    """.at と自由な区画"""

    def test_at(self):
        r = self.build("RTS\n.at $E010\nRTS\nRTS\n.at $E012\nRTS\n.at $FFFA\n.dw 1,2,3")
        self.assertEqual(len(r.rom), 8192)
        self.assertEqual(r.free, [(0xE001, 15), (0xE013, 0xFFFA - 0xE013)])
        self.assertEqual(r.rom[:0x13].hex(), "60" + "ff" * 15 + "606060")
        self.assertEqual(self.code(".gapfill $EA\n.at $E002\nRTS", 3), "eaea60")
        self.assertEqual(self.build("").free, [(0xE000, 8192)])
        self.assertEqual(self.build(".at $E100\n.at $E200").free, [(0xE000, 8192)])   # 続いた空きは 1 つ
        self.assertEqual(self.build(".at $FFFF\nRTS").rom[-1], 0x60)

    def test_at_errors(self):
        self.fails(".at $E010\n.ds 7\n.at $E014\nRTS", "main.asm:3: ", "3 バイトはみ出した")
        self.fails(".at $E010\n.ds 7\n.at $E008\nRTS", "main.asm:3: ", "もう通り過ぎた")
        self.fails(".ds 5\n.at $E004\nRTS", "main.asm:2: ", "1 バイトはみ出した")     # 境目の 1 バイト
        # はみ出しは、1 回で全部を見つける
        self.assertEqual(len(self.fails(".ds 3\n.at $E001\n.ds 3\n.at $E002\nRTS")), 2)
        self.fails(".at $FFFE\n.ds 3", "main.asm:2: ", "1 バイトはみ出した")
        self.fails(".at $DFFF", "範囲")
        self.fails(".at $10000", "範囲")
        self.fails("f:\n.at f", "定数だけ")
        self.fails("f: .at $E010", "同じ行")
        self.fails(".gapfill 1\n.gapfill 1", "2 回")
        self.fails(".gapfill 256", "範囲")

    def test_segments(self):
        """空き 4・8・残り に、大きさ 3・5・8 の区画を詰める。大きい物から、ぴったりに近い空きへ入る。"""
        fixed = "RTS\n.at $E005\nRTS\n.at $E00E\nRTS\n.at $FFFA\nJMP s3\n.ds 3\n"
        segments = [f".segment s{n}_\ns{n}: .ds {n - 1},{n}\nRTS\n.endsegment\n" for n in (3, 5, 8)]
        r = self.build(fixed + "".join(segments))
        self.assertEqual({n: r.labels[n] for n in ("s3", "s5", "s8")}, dict(s8=0xE006, s3=0xE001, s5=0xE00F))
        self.assertEqual(r.segments, [(0xE001, 3, "s3_"), (0xE006, 8, "s8_"), (0xE00F, 5, "s5_")])
        self.assertEqual(r.free, [(0xE004, 1), (0xE014, 0xFFFA - 0xE014)])
        self.assertEqual(r.rom[:0x15].hex(), "60" "030360" "ff" "60" "08080808080808" "60" "60" "05050505" "60" "ff")
        # 書く順番を変えても、置き場所は同じ
        self.assertEqual(self.build(fixed + "".join(reversed(segments))).rom, r.rom)
        self.assertEqual(self.build("".join(segments) + fixed).rom, r.rom)

    def test_segment_takes_the_smallest_gap(self):
        """前に大きな空きがあっても、後ろのちょうどよい空きを選ぶ（大きい空きを残す）。"""
        r = self.build(".at $E010\nRTS\n.at $E014\nRTS\n.at $FFFA\n.ds 6\n.segment s\nf: NOP\nNOP\nRTS\n.endsegment")
        self.assertEqual(r.labels["f"], 0xE011)

    def test_segments_try_other_orders(self):
        """空き 10・9 に 6・5・4・4 を入れる。大きい順（6→9、5→10、4→5、4 は入らない）では余るが、順番を変えると 6＋4 と 5＋4 で入る。"""
        fixed = ".at $E00A\nRTS\n.at $E014\n" + ".ds " + str(0x2000 - 0x14) + "\n"
        segments = [f".segment s{i}_\n.ds {n - 1},{i}\nRTS\n.endsegment\n" for i, n in enumerate((6, 5, 4, 4), 1)]
        r = self.build(fixed + "".join(segments))
        self.assertEqual(r.free, [])
        self.assertEqual(self.build(fixed + "".join(reversed(segments))).rom, r.rom)   # 何度やっても同じ
        # 大きさが 2 倍より違う区画の順番も入れ替える：空き 10・9 に 7・3・3・3・3（3 を 3 つ先に置かないと入らない）
        segments = [f".segment t{i}_\n.ds {n - 1},{i}\nRTS\n.endsegment\n" for i, n in enumerate((7, 3, 3, 3, 3), 1)]
        self.assertEqual(self.build(fixed + "".join(segments)).free, [])

    def test_onepage(self):
        """ページをまたぐ置き方になる時は、空きの中の並べ順を変えて避ける。避けられない時と、書き方の間違いはエラー。"""
        # $E0F0 からの空き 32 に 20 と 12 を入れる。大きい順に置くと、g〜h が $E0F9〜$E102 でページをまたぐ。逆の順なら $E105〜$E10E
        fixed = ".ds 239,$EA\nRTS\n.at $E110\n.ds " + str(0x2000 - 0x110) + "\n"
        big = ".segment big\n{}f: .ds 9,1\ng: .ds 9,2\nh: .db 3\nRTS\n.endsegment\n"
        small = ".segment small\n.ds 11,4\nRTS\n.endsegment\n"
        self.assertEqual(self.build(fixed + big.format("") + small).labels["g"], 0xE0F9)
        r = self.build(fixed + big.format(".onepage g, h\n") + small)
        self.assertEqual((r.labels["g"], r.labels["h"], r.free), (0xE105, 0xE10E, []))
        for text in (fixed + big.format(".onepage f, h\n") + small,        # どちらの順でもまたぐ
                     fixed + big.format(".onepage h, g\n") + small,        # 順番が逆
                     fixed + big.format(".onepage g\n") + small,           # ラベルが 1 つ
                     ".onepage a, b\na: NOP\nb: RTS"):                    # 自由な区画の外
            with self.assertRaises(AsmError):
                self.build(text)

    def test_segment_labels_move_together(self):
        r = self.build(".ds 256,$EA\nJMP f\n.at $FFFA\n.ds 6\n.segment s\nBNE f\nf: .l: LDA t,X\nBNE .l\nRTS\nt: .dw f, *\n.endsegment")
        base = 0xE103
        self.assertEqual(r.labels["f"], base + 2)
        self.assertEqual(r.rom[0x103:0x103 + 12].hex(), "d000" "bd0be1" "d0fb" "60" "05e1" "0be1")

    def test_segment_errors(self):
        full = ".ds 8000\nRTS\n.at $FFF0\n.ds 16\n"               # 空きは 8192-8001-16 = 175
        errors = self.fails(full + ".segment big\n.ds 180\n.endsegment\n.segment ok\n.ds 170\n.endsegment",
                            "main.asm:5: ", "big（180 バイト）", "175 バイト足りない")
        self.assertEqual(len(errors), 1)
        self.assertIn("一番大きい空きは 5 バイト", errors[0])
        self.fails(".segment s\nNOP", "main.asm:1: ", ".endsegment")
        self.fails(".segment s\n.segment t", "閉じていない")
        self.fails(".endsegment", "合う .segment")
        self.fails(".segment s\n.at $E100\n.endsegment", "中では使えない")
        self.fails(".segment s\nRTS\n.endsegment\n.segment s\nRTS\n.endsegment", "main.asm:4: ", "二重")
        self.fails(".segment s\nf:\n.endsegment", "中身が無く")
        self.fails("f: RTS\n.segment s\n.l: RTS\n.endsegment", "親になるラベル")
        self.fails(".segment s\nRTS\n.include \"a.inc\"", "組になっていない", a=".endsegment")

    def test_warnings(self):
        self.assertIn("main.asm:1: LDA の後ろ", self.build("LDA #1").warnings[0])
        self.assertIn("main.asm:2: LDA の後ろ", self.build(".segment s\nLDA #1\n.endsegment").warnings[0])
        self.assertIn("中身が無い", self.build(".at $E100\nf:\n.at $E200\nRTS").warnings[0])
        self.assertIn("6502 の癖", self.build("JMP ($02FF)").warnings[0])
        self.assertEqual(self.build("f: RTS\ne:\n.at $E010\nBNE *\n.nofall\n.at $E020\nJSR f\n.db 1").warnings, [])

    def test_branch_may_fall_through(self):
        """分岐は成り立たなければ次へ進むので、終わりにあれば注意。.nofall を書いた時だけ出さない。"""
        for text in ("LDA $00\nBNE *{}\n.at $E100\nRTS", ".segment s\nLDA $00\nBNE *{}\n.endsegment"):
            warnings = self.build(text.format("")).warnings
            self.assertEqual(len(warnings), 1)
            self.assertIn("BNE の後ろ", warnings[0])
            marked = self.build(text.format("\n.nofall"))
            self.assertEqual(marked.warnings, [])
            self.assertEqual(marked.rom, self.build(text.format("")).rom)     # 印はバイトを変えない
        # 印は、すぐ前の命令だけに効く
        self.assertIn("LDA の後ろ", self.build("BNE *\n.nofall\nLDA #1").warnings[0])
        self.fails(".nofall 1", "余分")

    def test_jump_to_hollow_label(self):
        """終わりにある中身の無いラベルは、飛び先に使った時だけ注意。大きさの計算に使うのは正しい。"""
        for text in ("JSR m\nRTS\nm:\n.at $E100\nRTS", "RTS\nBEQ m\nRTS\nm: .n:", "JMP k\nk = m\nm:",
                     ".segment s\nJMP m\nm:\n.endsegment"):
            warnings = self.build(text).warnings
            self.assertEqual(len(warnings), 1, text)
            self.assertIn("飛び先のラベル m", warnings[0])
        self.assertEqual(self.build("LDX #e-t\nLDA e-1\nJMP e-3\nt: .db 1,2\ne:").warnings, [])
        self.assertEqual(self.build("JMP m\nm:\n.at $E003\nRTS").warnings, [])     # 空きが無く、すぐ続く


class Command(Base):
    """コマンドとして呼んだ時の、終わりの番号と出力のファイル"""

    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = asm6502.main(list(args))
            except SystemExit as e:
                status = e.code
        return status, out.getvalue(), err.getvalue()

    def test_outputs(self):
        src = self.write("main.asm", "P = $12\nf: LDA P ; 注釈\n.l: JMP .l\n.at $E010\n.ds 9,1\nRTS\n.segment s\ng: RTS\n.endsegment\n")
        runs = []
        for n in "12":                                              # 同じ入力なら、全部の出力が同じになる
            paths = [os.path.join(self.dir, k + n) for k in ("rom", "sym", "lst", "free")]
            status, out, err = self.call(src, "-o", paths[0], "--sym", paths[1], "--lst", paths[2], "--free", paths[3])
            self.assertEqual((status, err), (0, ""))
            runs.append([self.read(p) for p in paths])
        self.assertEqual(runs[0], runs[1])
        rom, sym, lst, free = [runs[0][0]] + [b.decode("utf-8") for b in runs[0][1:]]
        self.assertEqual(len(rom), 8192)
        self.assertIn("E000 f\nE002 f.l\nE005 g\n", sym)
        self.assertIn("= 0012 P\n", sym)
        self.assertIn("E000  A5 12", lst)
        self.assertIn("2  f: LDA P ; 注釈", lst)
        self.assertIn("全部で 9 バイト", lst)
        self.assertIn("E006-E00F    10\nE01A-FFFF  8166\n; 合計 8176 バイト（2 か所", free)
        self.assertIn("E005-E005     1 s\n", free)

    def test_failures_write_nothing(self):
        rom = os.path.join(self.dir, "out.rom")
        src = self.write("main.asm", "NOP\nJMP nai\n")
        status, _, err = self.call(src, "-o", rom)
        self.assertEqual(status, 1)
        self.assertTrue(err.startswith("main.asm:2: 未定義の名前「nai」"))
        self.assertFalse(os.path.exists(rom))
        self.assertEqual(self.call(self.dir + "/nai.asm", "-o", rom)[0], 1)
        self.assertEqual(self.call(src)[0], 1)                      # -o を忘れた
        good = self.write("good.asm", "RTS\n")
        self.assertEqual(self.call(good, "-o", good)[0], 1)         # ソースを上書きしない
        self.assertEqual(self.read(good), b"RTS\n")
        self.assertEqual(self.call(good, "-o", rom, "--sym", rom)[0], 1)
        self.assertEqual(self.call(good, "-o", self.dir + "/nai/x.rom")[0], 1)

    def test_partial_failure_restores_everything(self):
        """2 つ目以降の出力で失敗したら、前の出力も元のまま。一時ファイルも残さない。"""
        src = self.write("main.asm", "RTS\n")
        rom, sym = self.write("a.rom", "old"), os.path.join(self.dir, "a.sym")
        before = sorted(os.listdir(self.dir))
        self.assertEqual(self.call(src, "-o", rom, "--sym", self.dir + "/nai/a.sym")[0], 1)   # フォルダが無い
        self.assertEqual(self.call(src, "-o", rom, "--sym", self.dir)[0], 1)                  # フォルダを指した
        self.assertEqual((self.read(rom), sorted(os.listdir(self.dir))), (b"old", before))
        # 置き換えの途中（3 つ目）で失敗した時：前からあった物は戻し、新しく出来た物は消す
        real_replace, count = os.replace, []

        def broken(a, b):
            count.append(b)
            if len(count) == 3:
                raise PermissionError(13, "だめ")
            real_replace(a, b)
        with unittest.mock.patch.object(asm6502.os, "replace", broken):
            status, _, err = self.call(src, "-o", rom, "--sym", sym, "--lst", self.dir + "/a.lst")
        self.assertEqual((status, len(count)), (1, 3))
        self.assertIn("a.lst に書けない", err)
        self.assertEqual((self.read(rom), sorted(os.listdir(self.dir))), (b"old", before))
        # うまくいく時は、前からあった物も置き換わる。機器（捨てる先）にも書ける
        self.assertEqual(self.call(src, "-o", rom, "--sym", sym, "--lst", os.devnull)[0], 0)
        self.assertEqual((len(self.read(rom)), sorted(os.listdir(self.dir))), (8192, sorted(before + ["a.sym"])))

    def test_hard_link_to_source_is_refused(self):
        src, link = self.write("main.asm", "RTS\n"), os.path.join(self.dir, "link.rom")
        try:
            os.link(src, link)
        except OSError:
            self.skipTest("このドライブではハードリンクを作れない")
        self.assertEqual(self.call(src, "-o", link)[0], 1)
        self.assertEqual(self.read(src), b"RTS\n")


class OldPython(unittest.TestCase):
    """Python 3.12 より前でも読めるか"""

    @unittest.skipUnless(hasattr(tokenize, "FSTRING_START"), "f 文字列の中を単語に分けられるのは Python 3.12 から")
    def test_no_new_fstring_syntax(self):
        """f 文字列の { } の中に、\\ と、外側と同じ引用符が無い（どちらも 3.12 より前では構文エラー）。"""
        with open(asm6502.__file__, "rb") as f:
            tokens = list(tokenize.tokenize(f.readline))
        quotes = []                                     # 今入っている f 文字列の引用符。後ろほど内側
        for token in tokens:
            if token.type == tokenize.FSTRING_START:
                self.assertNotIn(token.string[-1], quotes, f"{token.start[0]} 行目")
                quotes.append(token.string[-1])
            elif token.type == tokenize.FSTRING_END:
                quotes.pop()
            elif quotes and token.type != tokenize.FSTRING_MIDDLE:
                self.assertNotIn("\\", token.string, f"{token.start[0]} 行目")
                self.assertFalse(token.type == tokenize.STRING and token.string[-1] in quotes, f"{token.start[0]} 行目")


if __name__ == "__main__":
    unittest.main()
