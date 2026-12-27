r"""Mesen と MAME で手持ちの 245 本を流し、本物の BIOS と自作の BIOS の画面を比べる道具。

何のためか
    FCEUmm（regress.py）だけに合った直しになっていないかを、節目（取り込みの前・配る前）に見る。

使い方（tools/ の中で。PYTHONUTF8=1 と PYTHONDONTWRITEBYTECODE=1 を付ける）
    python other_emu.py mesen 本物のフォルダ 自作のフォルダ --emu mesen_libretro.dll --disks ゲームのフォルダ --out 出力 [--range 1-245] [--jobs 8]
    python other_emu.py mame  本物のフォルダ 自作のフォルダ --emu mame.exe          --disks …              --out …
    本物の BIOS の結果は、--reuse-real 前の出力 で使い回せる（条件が違えば止まる）。条件は 出力/run.json に書く。
    結果の表は 出力/result.tsv。regress/20261228_MesenとMAME.tsv の数と違うゲームを、最後に並べる。
    フォルダの決まり（字だけ本物にした版・リポジトリの外に置く）は regress.py と同じ。
    終わりの番号：0＝表と全部同じ、1＝表と違う物がある、2＝流せなかった物がある。

流し方（1 本につき 3,000 フレーム。操作は番号を種にした乱数なので、毎回同じ）
    ボタンを 1 秒に 1 回ほど押し、1,700 フレームで B 面に替える（片面のゲームは替えない）。1,001 フレーム目から画面を比べる
    （MAME は 4 フレームに 1 回）。画面が 1 種類しか出なかったゲームは、違い 0 でも先へ進んでいないので、別に並べる。

注意
    ディスクの中身は比べない（MAME では、本物の BIOS でも書き込みが途中で止まる。書き込みは regress.py で見る）。
    画面の違いは、悪い物とは限らない。渡る時刻が 1 サイクル違うだけで、乱数を使うゲームは変わる（互換性.md）。
"""
import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import traceback
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from regress import HERE, LIST, check_out, die

END, FROM, SIDE = 3000, 1000, 1700        # 終わり、比べ始め（この次のフレームから）、面を替えるフレーム
TABLE = HERE.parent / "regress" / "20261228_MesenとMAME.tsv"
COLUMN = {"mesen": 2, "mame": 3}          # 上の表で、それぞれの結果が入っている列
# MAME が BIOS を読む時の名前（版違いの 2 つ）。どちらにも、比べる BIOS を置く。片方でも本物のままだと、本物どうしを比べて「違い 0」になる
MAME_BIOS = ("rp2c33-01.bin", "rp2c33a-01a.bin")
# 押すボタン。START と A を多めにして、先へ進みやすくする。数字の意味は regress.py の PRESS の所
PRESS = {"mesen": [3, 3, 8, 8, 8, 0, 2, 4, 5, 6, 7, 7],
         "mame": ["START", "START", "A", "A", "A", "B", "SELECT", "UP", "DOWN", "LEFT", "RIGHT", "RIGHT"]}
QUIET = {"mesen": 1980, "mame": 1860}     # 面を替えた後、ここまではボタンを押さない（読み込みを待つ。表を作った時の値）


def mame_side(sides):
    """MAME で B 面に替える操作を作る。mame が呼ぶ。

    MAME のボタンは、1 回押すごとに 1 面→2 面→…→最後の面→ディスクを出した状態→1 面、と進む。1 回だけ押すと、ディスクを出さずに
    2 面になり、「出されて、入れられた」のを待つゲームは先へ進まない。だから、出した状態まで押し、1 秒ほど待ってから 2 面まで押す。
    """
    if sides < 2:
        return []
    out = [SIDE + 8 * i for i in range(sides)]            # 1 面から、出した状態まで
    return [["SIDE", f, 4] for f in out + [out[-1] + 78, out[-1] + 86]]


def keys(emu, n):
    """n 番のゲームの操作 [[ボタン, 押し始めるフレーム, 長さ], …] を作る。面替えは入れない。乱数の使い方を変えると、表と比べられなくなる。"""
    r, out = random.Random(n), []
    for f in range(800 if emu == "mesen" else 900, END, 60):
        if 1680 <= f < QUIET[emu]:
            continue
        out.append([r.choice(PRESS[emu]), f + r.randrange(20), r.choice([4, 6, 20])])
    return out


def mesen_worker(core_path, bios, disk, n, out):
    """Mesen（libretro のコア）を 1 回動かし、毎フレームの画面の CRC32 を out/marks.txt に書く。別のプロセスで動く（mesen が呼ぶ）。"""
    from ctypes import (CDLL, CFUNCTYPE, POINTER, Structure, addressof, byref, c_bool, c_char_p, c_short, c_size_t,
                        c_uint, c_void_p, cast, create_string_buffer, string_at)
    from PIL import Image
    U, P, B, Z = c_uint, c_void_p, c_bool, c_size_t
    core, press = CDLL(core_path), keys("mesen", n)
    sysdir, savedir = create_string_buffer(bios.encode()), create_string_buffer(out.encode())
    st, buttons = {"fmt": 0, "frame": None, "i": 0}, []

    class Desc(Structure):                        # コアが知らせるボタンの説明の形
        _fields_ = [("port", U), ("dev", U), ("index", U), ("id", U), ("text", c_char_p)]

    def env(cmd, ptr):                            # コアからの問い合わせ
        cmd &= 0xFFFF                             # 上の方のビットは「試しの機能」の印なので外す
        if cmd in (9, 30, 31):                    # 9＝BIOS のフォルダ、30・31＝部品とセーブのフォルダ
            cast(ptr, POINTER(P))[0] = addressof(sysdir if cmd == 9 else savedir)
        elif cmd == 10:                           # 画面の点の形
            st["fmt"] = cast(ptr, POINTER(U))[0]
        elif cmd == 3:                            # 同じ画面を省いてよいか：よい（省かれた時は前の画面を使う）
            cast(ptr, POINTER(B))[0] = True
        elif cmd == 17:                           # 設定が変わったか：変わらない
            cast(ptr, POINTER(B))[0] = False
        elif cmd == 11:                           # ボタンの説明。面を替えるボタンの番号を、名前で探すために残す
            d, k = cast(ptr, POINTER(Desc)), 0
            while d[k].text:
                if d[k].port == 0:
                    buttons.append((d[k].id, d[k].text.decode()))
                k += 1
        else:
            return False
        return True

    def video(buf, w, h, pitch):
        if buf:
            st["frame"] = (string_at(buf, pitch * h), w, h, pitch)
        st["new"] = True                          # 同じ画面を省いた時も、buf が空で呼ばれる。呼ばれもしない時だけを異常と見る

    def pressed(port, dev, idx, k):
        return int(port == 0 and any(k == b and f <= st["i"] < f + t for b, f, t in press))

    calls = {
        "environment": CFUNCTYPE(B, U, P)(env),
        "video_refresh": CFUNCTYPE(None, P, U, U, Z)(video),
        "audio_sample": CFUNCTYPE(None, c_short, c_short)(lambda l, r: None),
        "audio_sample_batch": CFUNCTYPE(Z, P, Z)(lambda p, c: c),
        "input_poll": CFUNCTYPE(None)(lambda: None),
        "input_state": CFUNCTYPE(c_short, U, U, U, U)(pressed),
    }
    core.retro_set_environment(calls["environment"])
    core.retro_init()                             # Mesen は、ほかの呼び出し先を渡す前に準備が要る（FCEUmm と順番が違う）
    for name, func in calls.items():
        if name != "environment":
            getattr(core, "retro_set_" + name)(func)

    class Game(Structure):
        _fields_ = [("path", c_char_p), ("data", c_char_p), ("size", Z), ("meta", P)]

    data = Path(disk).read_bytes()
    core.retro_load_game.restype = B
    game = Game(disk.encode(), data, len(data), None)
    if not core.retro_load_game(byref(game)):
        sys.exit("ディスクを読めません")
    side = [k for k, text in buttons if "Switch Disk Side" in text]
    if side:                                      # 片面だけのゲームでは、面を替えるボタンが無い
        press.append([side[0], SIDE, 6])
    elif len(data) // 65500 > 1:                  # 1 面は 65,500 バイト。替えないまま比べると、両方が B 面待ちで「同じ」になる
        sys.exit("面を替えるボタンが見つかりません")
    marks = []
    for i in range(1, END + 1):
        st["i"] = i
        st["new"] = False
        core.retro_run()
        if not st["new"]:
            sys.exit(f"{i} フレーム目の画面が来ない")
        marks.append(f"{zlib.crc32(st['frame'][0]):08x}")
    b, w, h, p = st["frame"]
    Image.frombytes("RGB", (w, h), b, "raw", {2: "BGR;16", 1: "BGRX", 0: "BGR;15"}[st["fmt"]], p).save(Path(out) / "last.png")
    (Path(out) / "marks.txt").write_text("\n".join(marks))   # 最後に書く。これがあれば、終わりまで動いた印になる
    sys.stdout.flush()
    os._exit(0)                                   # ふつうに終わると、コアの後片付けで止まる事があるため


def mesen(a, n, who, disk, out):
    """Mesen を別のプロセスで 1 回動かす（コアは 1 つのプロセスで何度も使えない）。"""
    return subprocess.run([sys.executable, str(HERE / "other_emu.py"), "mesen_worker", str(a.emu), str(getattr(a, who)), str(disk), str(n), str(out)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)


def lua_sum(data):
    """other_emu.lua の sum と同じ計算。MAME が読んだ BIOS が、渡した物と同じかを見るために使う。"""
    h = 0
    for i in range(0, len(data) - 3, 4):
        h = (h * 31 + int.from_bytes(data[i:i + 4], "little")) & 0xFFFFFFFFFFFF
    return f"{h:x}"


def mame(a, n, who, disk, out):
    """MAME を画面と音なしで 1 回動かす。操作と記録は other_emu.lua がする。設定やセーブは、全部 out の中に書かせる。"""
    press = ",".join(f"{b}:{f}:{t}" for b, f, t in keys("mame", n) + mame_side(disk.stat().st_size // 65500))
    env = dict(os.environ, T_OUT=(out / "raw.txt").as_posix(), T_END=str(END), T_KEYS=press)
    cmd = [str(a.emu), "fds", "-flop", str(disk), "-rompath", str(a.out / f"rom_{who}"), "-homepath", str(out), "-video", "none", "-sound", "none",
           "-nothrottle", "-skip_gameinfo", "-noreadconfig", "-plugin", "", "-seconds_to_run", str(END // 50),
           "-autoboot_script", str(HERE / "other_emu.lua"), "-autoboot_delay", "0"]
    for x in ("cfg", "nvram", "snapshot", "diff", "state"):
        cmd += [f"-{x}_directory", str(out / x)]
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=out, timeout=1800)
    if (out / "raw.txt").exists():
        rows = [l.split() for l in (out / "raw.txt").read_text().splitlines()]
        want = lua_sum((getattr(a, who) / "disksys.rom").read_bytes())
        if rows and rows[0] != ["bios", want]:            # 1 行目は、CPU から見えた BIOS の値
            raise RuntimeError(f"{who}: MAME が別の BIOS を読んでいる")
        if [r[0] for r in rows[1:]] == [str(i) for i in range(1, END + 1)]:      # 抜けや重なりがあれば、記録なしとして扱う
            (out / "marks.txt").write_text("\n".join(r[1] for r in rows[1:]))
    return p


def conditions(a):
    """本物の BIOS の結果を左右する物の CRC32 を辞書で返す。main が 出力/run.json に書き、--reuse-real の時に前の回と比べる。"""
    files = {"real": a.real / "disksys.rom", "emu": a.emu, "py": HERE / "other_emu.py", "lua": HERE / "other_emu.lua"}
    return {"kind": a.kind, "disks": str(a.disks), **{k: f"{zlib.crc32(p.read_bytes()):08x}" for k, p in files.items()}}


def one(a, n, title):
    """1 本を本物と自作で流し、表の 1 行 [番号, 題, 状態, 違うフレームの数, 最初, 最後, 画面の種類：本物, 同：自作] を返す。流せなかった時は、状態に理由を書く。"""
    try:
        got = {}
        for who in ("real", "mine"):
            if who == "real" and a.reuse_real:            # 条件が同じ事は main が確認済み。記録が無い・足りないゲームは下で失敗になる
                got[who] = (a.reuse_real / "play" / f"{n}_real" / "marks.txt").read_text().split()
                if len(got[who]) != END:
                    raise RuntimeError(f"使い回す本物の記録が {len(got[who])} 個（{END} 個のはず）")
                continue
            out = a.out / "play" / f"{n}_{who}"
            shutil.rmtree(out, ignore_errors=True)        # 前の回の記録を、今の回の物と取り違えないように消す
            out.mkdir(parents=True)
            disk = out / "game.fds"
            with zipfile.ZipFile(a.disks / f"{title}.zip") as z:
                names = [x for x in z.namelist() if x.lower().endswith(".fds")]
                if len(names) != 1:
                    raise RuntimeError(f"zip の中の .fds が {len(names)} 個")
                disk.write_bytes(z.read(names[0]))
            try:
                p = {"mesen": mesen, "mame": mame}[a.kind](a, n, who, disk, out)
            finally:                                      # 失敗した時も、ゲームの中身は残さない
                disk.unlink(missing_ok=True)
                for x in ("nvram", "diff", "state"):
                    shutil.rmtree(out / x, ignore_errors=True)
            if p.returncode or not (out / "marks.txt").exists():
                raise RuntimeError(f"{who}: 番号 {p.returncode} {((p.stderr or p.stdout).strip().splitlines() or ['記録なし'])[-1][:120]}")
            got[who] = (out / "marks.txt").read_text().split()
            if len(got[who]) != END:
                raise RuntimeError(f"{who}: 画面の記録が {len(got[who])} 個（{END} 個のはず）")
        diff = [i + 1 for i in range(FROM, END) if got["real"][i] != got["mine"][i]]
        kinds = [len(set(got[w][FROM:]) - {"0"}) for w in ("real", "mine")]      # 0 は、MAME で画面を見ていないフレーム
        return [n, title, "ok", len(diff), diff[0] if diff else "", diff[-1] if diff else "", *kinds]
    except Exception as e:                                # 1 本の失敗で全部を止めない。理由は表に残し、終わりの番号も 2 にする
        return [n, title, "失敗：" + str(e).replace("\t", " ").replace("\n", " "), "", "", "", "", ""]


def main(a):
    """範囲のゲームを流して表を書き、残してある表と比べて、終わりの番号を返す。"""
    a.real, a.mine, a.emu, a.disks, a.out = (Path(x).resolve() for x in (a.real, a.mine, a.emu, a.disks, a.out))
    check_out(a.out)
    (a.out / "result.tsv").unlink(missing_ok=True)        # この後のどこで止まっても、前の回の表を今の結果と取り違えないように、先に消す
    for p in (a.real / "disksys.rom", a.mine / "disksys.rom", a.emu, a.disks):
        if not p.exists():
            die(f"見つかりません：{p}")
    if (a.real / "disksys.rom").read_bytes() == (a.mine / "disksys.rom").read_bytes():
        die("本物と自作の disksys.rom が同じ物です")
    lo, _, hi = a.range.partition("-")
    games = [(int(l.split("\t")[0]), l.split("\t")[1]) for l in LIST.read_text(encoding="utf-8").splitlines()[1:]]
    games = [g for g in games if int(lo) <= g[0] <= int(hi or lo)]
    if len(games) != int(hi or lo) - int(lo) + 1 or not games:
        die(f"--range {a.range} のうち、一覧にあるのは {len(games)} 本だけです")
    now = conditions(a)
    if a.reuse_real:
        a.reuse_real = Path(a.reuse_real).resolve()
        if a.reuse_real == a.out:
            die("--reuse-real と --out が同じフォルダです")
        log = a.reuse_real / "run.json"
        if not log.exists() or json.loads(log.read_text(encoding="utf-8"))["conditions"] != now:
            die(f"本物の結果を使い回せません（{log} が無いか、BIOS・エミュレーター・道具が前の回と違います）")
    a.out.mkdir(parents=True, exist_ok=True)
    mine = f"{zlib.crc32((a.mine / 'disksys.rom').read_bytes()):08x}"
    (a.out / "run.json").write_text(json.dumps({"mine": mine, "conditions": now}, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.kind == "mame":                                  # MAME は「機械の名前のフォルダの中の ROM」を読むので、その形に置く
        for who in ("real", "mine"):
            d = a.out / f"rom_{who}" / "fds"
            d.mkdir(parents=True, exist_ok=True)
            for name in MAME_BIOS:
                shutil.copyfile(getattr(a, who) / "disksys.rom", d / name)
    rows = []
    with ThreadPoolExecutor(a.jobs) as ex, open(a.out / "result.tsv", "w", encoding="utf-8", newline="\n") as f:
        f.write("番号\t題\t状態\t違うフレーム\t最初\t最後\t画面の種類：本物\t画面の種類：自作\n")
        for row in ex.map(lambda g: one(a, *g), games):
            rows.append(row)
            f.write("\t".join(map(str, row)) + "\n")
            f.flush()
    # 数の後ろに「（本物でも映らない）」と書いてある行があるので、頭の数だけを読む
    old = {int(l.split("\t")[0]): int(re.match(r"\d+", l.split("\t")[COLUMN[a.kind]])[0]) for l in TABLE.read_text(encoding="utf-8").splitlines()[1:]}
    ok = [r for r in rows if r[2] == "ok"]
    moved = [r for r in ok if r[3] != old[r[0]]]
    print(f"{len(rows)} 本：流せた {len(ok)}、比べた画面が全部同じ {sum(r[3] == 0 for r in ok)}、残してある表と違う {len(moved)}")
    for r in rows:
        if r not in ok:
            print(f"{r[0]}\t{r[1]}\t{r[2]}")
        elif r in moved:
            print(f"{r[0]}\t{r[1]}\t違うフレーム {old[r[0]]} → {r[3]}")
    print("画面が 1 種類だけ（先へ進んでいない）：本物", [r[0] for r in ok if r[6] < 2], "自作", [r[0] for r in ok if r[7] < 2])
    return 2 if len(ok) < len(rows) else 1 if moved else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["mesen_worker"]:                 # mesen が別のプロセスとして呼ぶ時の入口
        core_, bios_, disk_, n_, out_ = sys.argv[2:7]
        mesen_worker(core_, bios_, disk_, int(n_), out_)
    p = argparse.ArgumentParser(description="Mesen・MAME で 245 本を流し、本物の BIOS と自作の BIOS の画面を比べる")
    p.add_argument("kind", choices=["mesen", "mame"])
    p.add_argument("real")
    p.add_argument("mine")
    p.add_argument("--emu", required=True)
    p.add_argument("--disks", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--range", default="1-245")
    p.add_argument("--reuse-real", help="前に流した時の --out のフォルダ。本物の BIOS の結果をそこから読み、自作だけを流す")
    p.add_argument("--jobs", type=int, default=8)
    try:
        code = main(p.parse_args())
    except Exception:                                     # 思わぬ失敗は 2（Python の決まりでは 1 になり、「表と違う」と混ざる）
        traceback.print_exc()
        code = 2
    sys.exit(code)
