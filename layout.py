#!/usr/bin/env python3
"""互換 BIOS の番地の決まりの表。

役割：動かしてはいけない番地と、部分（分担）ごとの範囲を、機械が読める形で 1 か所に持つ。
使う所：build.py（組み立てるたびに check() を呼ぶ）、tools/mix_rom.py（部分ごとの範囲を使う）。
説明の文書は 設計.md 3 章・4 章。番地を変える時は、両方を直す。
"""

# 部分の名前 → 受け持つ範囲（始まり, 終わり）の並び。両端を含む。全部を合わせると $E000〜$FFFF に重なりなく並ぶ。
PARTS = {
    "disk":   [(0xE149, 0xE1F7), (0xE4F9, 0xE7BA), (0xEE17, 0xEE23), (0xF800, 0xF8FF)],
    "file":   [(0xE1F8, 0xE4F8), (0xF900, 0xF9FF)],
    "vram":   [(0xE7BB, 0xE9B0), (0xEA84, 0xEB12), (0xFA00, 0xFAFF)],
    "input":  [(0xE9B1, 0xEA83), (0xEB13, 0xED36), (0xFB00, 0xFBFF)],
    "boot":   [(0xED37, 0xEE16), (0xEE24, 0xF0FF)],
    "screen": [(0xE000, 0xE148), (0xF100, 0xF7FF), (0xFC00, 0xFFF5)],
    "end":    [(0xFFF6, 0xFFFF)],
}

# 動かせない番地：（番地, 名前, 種類, 理由）。名前は src のラベルと同じ。
# 種類：動＝ゲームが動いて使った、静＝ディスクのプログラムの中に呼び出しがある（実行は未確認）、
#       公＝公開の説明に名前がある・同じ組の入口、念＝使うゲームが確かめきれないが念のため、表＝CPU やゲームが値を読む
FIXED = [
    (0xE000, "FontPad", "表", "ここから絵として写す 3 本（55・100・145）"),
    (0xE001, "Font", "表", "文字の絵。50 本以上が直接読む"),
    (0xE149, "Delay131", "動", "63 本"),
    (0xE153, "Delayms", "動", "28 本"),
    (0xE161, "DisPFObj", "動", "57 本"),
    (0xE165, "SetMaskFromA", "静", "途中の入口。216"),
    (0xE16B, "EnPFObj", "動", "42 本"),
    (0xE171, "DisObj", "動", "17 本"),
    (0xE178, "EnObj", "動", "4 本"),
    (0xE17E, "DisPF", "動", "14 本"),
    (0xE185, "EnPF", "動", "41 本"),
    (0xE18B, "NmiEntry", "公", "NMI のベクターの行き先"),
    (0xE1B2, "VINTWait", "動", "54 本"),
    (0xE1BC, "VINTWaitArm", "動", "途中の入口。26・27"),
    (0xE1C7, "IrqEntry", "公", "IRQ のベクターの行き先"),
    (0xE1F7, "RtiOnly", "動", "223 が NMI と IRQ の行き先に書く。中身は RTI"),
    (0xE1F8, "LoadFiles", "動", "194 本"),
    (0xE21A, "LoadFilesBody", "念", "66 の中に呼び出しがある（実行は未確認）"),
    (0xE237, "AppendFile", "動", "1 本（静 22）"),
    (0xE239, "WriteFile", "動", "21 本（静 40）"),
    (0xE26B, "WriteBody", "念", "66"),
    (0xE290, "VerifyBody", "念", "66"),
    (0xE2AB, "SetCountBody", "念", "66"),
    (0xE2B7, "CheckFileCount", "静", "4 本"),
    (0xE2BB, "AdjustFileCount", "動", "1 本（静 8）"),
    (0xE2F7, "GetCountBody", "念", "66"),
    (0xE301, "SetFileCount1", "静", "9 本"),
    (0xE305, "SetFileCount", "動", "4 本（静 15）"),
    (0xE32A, "GetDiskInfo", "動", "4 本（静 7）"),
    (0xE345, "RtsOnly", "静", "223 が「すぐ戻る所」として呼ぶ。中身は RTS"),
    (0xE346, "DiskInfoBody", "念", "66"),
    (0xE3DA, "AddToAddr", "念", "66"),
    (0xE3E7, "ReadArgs", "動", "3 本（静では 30・70・223・239・241）"),
    (0xE3EA, "ReadArgsWP", "公", ""),
    (0xE445, "CheckDiskHeader", "動", "3 本（静では 70・223・239・241）"),
    (0xE484, "GetNumFiles", "動", "3 本（同じ 4 本）"),
    (0xE492, "SetNumFiles", "静", "46・47・92・93・173・236"),
    (0xE4A0, "FileMatchTest", "動", "2 本（静では 70・223・239・241）"),
    (0xE4DA, "SkipFiles", "公", ""),
    (0xE4F9, "LoadData", "動", "2 本（静では 70・223・239・241）"),
    (0xE506, "ReadData", "公", "GetDiskInfo の本体も使う"),
    (0xE583, "SetupSource", "公", ""),
    (0xE5B5, "SaveData", "公", ""),
    (0xE64D, "WaitDriveReady", "静", "46・47・92・93・173・236"),
    (0xE685, "StopMotor", "公", ""),
    (0xE68F, "ReadBlock", "動", "2 本（静 11）"),
    (0xE6B0, "WriteBlock", "静", "46・47・92・93・173・236"),
    (0xE6E3, "DiskHeadStart", "静", "30"),
    (0xE706, "EndRead", "静", "46・47・92・93・173・236"),
    (0xE729, "EndWrite", "静", "46・47・92・93・173・236"),
    (0xE74C, "EndBlock", "静", "30・46・47・92・93・173・236"),
    (0xE761, "SaveCrc", "公", ""),
    (0xE778, "XferDone", "動", "15 本（静 17）"),
    (0xE77C, "ErrorIfC", "公", ""),
    (0xE77F, "ErrorIfNZ", "公", ""),
    (0xE781, "XferFail", "静", "30 が JMP で入る"),
    (0xE794, "Xfer1stByte", "公", ""),
    (0xE7A3, "XferByte", "静", "30・46・47・92・93・173・236"),
    (0xE7A7, "IncAddr", "公", ""),
    (0xE7AD, "DecSize", "静", "30"),
    (0xE7BB, "VramStructWrite", "動", "52 本"),
    (0xE815, "VramStructNext", "念", "引数を読まない始まり。使うゲームは見つかっていない"),
    (0xE844, "FetchDirectPtr", "動", "19 本"),
    (0xE86A, "WriteVramBuffer", "動", "54 本"),
    (0xE8B3, "ReadVramBuffer", "動", "1 本（静 3）"),
    (0xE8D2, "PrepareVramString", "動", "40 本"),
    (0xE8DB, "PrepareStringArgs", "動", "途中の入口。12・184"),
    (0xE8E1, "PrepareVramStrings", "動", "34 本"),
    (0xE93C, "VbufRoom", "静", "途中の入口。21"),
    (0xE94F, "GetVramBufferByte", "動", "1 本（静 3）"),
    (0xE97D, "PixelToNam", "動", "6 本（静 14）"),
    (0xE997, "NamToPixel", "動", "1 本（静 5）"),
    (0xE9B1, "Random", "動", "42 本"),
    (0xE9C8, "SpriteDMA", "動", "110 本"),
    (0xE9D3, "CounterLogic", "動", "4 本"),
    (0xE9EB, "ReadPads", "公", ""),
    (0xEA0D, "OrPads", "公", ""),
    (0xEA1A, "ReadDownPads", "動", "5 本"),
    (0xEA1F, "ReadOrDownPads", "動", "97 本"),
    (0xEA36, "ReadDownVerifyPads", "静", "218"),
    (0xEA4C, "ReadOrDownVerifyPads", "動", "27 本"),
    (0xEA68, "ReadDownExpPads", "動", "2 本（静では 10・129・165）"),
    (0xEA84, "VramFill", "動", "113 本"),
    (0xEAD2, "MemFill", "動", "75 本"),
    (0xEAEA, "SetScroll", "動", "86 本"),
    (0xEAED, "SetScrollNoStat", "動", "途中の入口。28・83〜89"),
    (0xEAFD, "JumpEngine", "動", "40 本"),
    (0xEB13, "ReadKeyboard", "静", "138"),
    (0xEBAF, "LoadTileset", "動", "81 本"),
    (0xEBB8, "LoadTilesetArgs", "静", "途中の入口。105"),
    (0xEC22, "UploadObject", "動", "21 本"),
    (0xEE17, "MotorStart", "念", "132 が $FFF9＝0 の時だけ飛び込む"),
    (0xEE24, "Reset", "動", "44 本以上が JMP で始めからやり直す"),
    (0xEFF5, "BootDiskId", "念", "起動の読み込みの引数。22・183 の中に同じ番地を使う並びがある（実行は未確認）"),
    (0xF100, "ScreenInit", "作", "部分 boot と screen の約束"),
    (0xF103, "ScreenVblank", "作", "同じ"),
    (0xF106, "ScreenFrame", "作", "同じ"),
    (0xF109, "LicenseInit", "作", "同じ"),
    (0xF10C, "LicenseVblank", "作", "同じ"),
    (0xF10F, "LicenseFrame", "作", "同じ"),
    (0xF112, "ErrorInit", "作", "同じ"),
    (0xFFF9, "BiosVersion", "表", "132 が 0 かどうかを見る"),
    (0xFFFA, "Vectors", "表", "CPU のベクター。約 70 本が JMP ($FFFC) を使う"),
]

# 中身が決まったバイト：（番地, バイトの並び, 理由）
BYTES = [
    (0xE000, b"\x00", "ここから絵として写すゲームで、文字の上の 1 段が空白になる"),
    (0xE121, bytes(8), "文字 36（空白）"),
    (0xE1F7, b"\x40", "RTI。223 番"),
    (0xE345, b"\x60", "RTS。223 番"),
    (0xEFF5, b"\xFF\xFF\xFF\xFF\xFF\xFF\x00\x00\xFF\xFF", "起動の読み込みの引数"),
    (0xFFF6, b"\xFF\xFF\xFF", "使わない所"),
    (0xFFF9, b"\x01", "版の印。132 番"),
    (0xFFFA, b"\x8B\xE1\x24\xEE\xC7\xE1", "NMI＝$E18B、リセット＝$EE24、IRQ＝$E1C7"),
]
# この値にしてはいけないバイト：（番地, 値, 理由）
NOT_BYTES = [
    (0xF73F, 0xFF, "208 番が、$FF かどうかで音を変える"),
]


def check(rom, labels):
    """組み立てた ROM と名前の表が、上の決まりと合うかを調べる。合わない所の説明の並びを返す（空なら合格）。
    rom：8192 バイト。labels：名前 → 番地（asm6502.assemble の結果の labels）。"""
    bad = []
    for address, name, _, _ in FIXED:
        got = labels.get(name)
        if got != address:
            bad.append(f"{name} は ${address:04X} に置く決まりだが、" + ("無い" if got is None else f"${got:04X} にある"))
    for address, want, why in BYTES:
        got = bytes(rom[address - 0xE000:address - 0xE000 + len(want)])
        if got != want:
            bad.append(f"${address:04X} は {want.hex(' ').upper()} の決まりだが、{got.hex(' ').upper()}（{why}）")
    for address, value, why in NOT_BYTES:
        if rom[address - 0xE000] == value:
            bad.append(f"${address:04X} は ${value:02X} にしない決まり（{why}）")
    return bad


def part_of(address):
    """番地を受け持つ部分の名前を返す。"""
    for name, ranges in PARTS.items():
        if any(lo <= address <= hi for lo, hi in ranges):
            return name
    raise ValueError(f"${address:04X} を受け持つ部分が無い")
