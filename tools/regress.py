r"""手持ちの 245 本を FCEUmm で流し、本物の BIOS と自作の BIOS で、画面・保存後のディスク・セーブ復帰を比べる道具。

何のためか
    自作の BIOS を直すたびに流し、前の版の表（regress/<版>.tsv）より悪くなったゲームが無いかを見る。

使い方（tools/ の中で。PYTHONUTF8=1 と PYTHONDONTWRITEBYTECODE=1 を付ける）
    python regress.py run 本物のフォルダ 自作のフォルダ --core fceumm_libretro.dll --disks ゲームのフォルダ --out 出力
                         [--range 1-245] [--jobs 8]              結果の表は 出力/result.tsv
                                                              （使った BIOS などの CRC32 は 出力/run.txt）
    python regress.py compare 前の表.tsv 新しい表.tsv              前より違いが増えたゲームを並べる
    BIOS のフォルダには、disksys.rom の名前で置く。字の形の違いを数えないためには、自作の側に「字だけ本物にした版」を使う
    （本物の中身を含むので、リポジトリの外に置く。mix_rom.py で作る）。
    終わりの番号：0＝全部を流せて（比べて）悪い物なし、1＝悪い物あり、2＝流せなかった物・表に無い物・比べられなかった物がある。
    run の「悪い物」は、ディスクの中身が違う物と、保存の操作で書き込みが起きない物だけ。画面の違いは一覧に出すだけなので、前の版より増えたかを compare で見る。

流し方（1 本につき）
    題名   操作なしで 2,200 フレーム。ゲームへ渡った後の画面を比べる
    操作   番号を種にした乱数で決めたボタンと、ディスクの面替え 2 回。6,000 フレーム。1,301 フレーム目から画面を比べ、
           終わりのディスクの中身も比べる
    復帰   操作でディスクに書き込みがあったゲームだけ。それぞれの保存後のディスクから起動し直し、12,000 フレーム流して比べる。
           保存した後は面を替える時が変わるので、本物の BIOS で画面が止まった時だけ面を替えて操作を記録し、同じ操作を自作でも使う
           （決めた時に替えていた頃は、27 本のうち 10 本が面替え待ちやエラーの画面で止まったまま「同じ」になっていた）

    保存   上の操作では書き込みが起きない 14 本（SAVES の表）だけ。書き込みが起きると分かっている別の操作で、
           保存後のディスクと、そこから起動し直した後を比べる。書き込みが起きなければ「書き込みなし」と書き、悪い物に数える

    題名を分けて流すのは、操作だけだと題名の画面をすぐ抜けてしまい、そこの違いを見落とすため（2026-12-24 に 2 本あった）。

ゲームの一覧は、regress/20261224.tsv の番号と題を使う（番号を版の間で変えないため）。
出力には、ゲームの中身が入る一時ファイルが出来る。リポジトリの中は断る。
"""
import argparse
import json
import random
import shutil
import subprocess
import sys
import traceback
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from local_settings import PlaceError, check_place  # noqa: E402  （道具の場所を足した後でないと読めない）

LIST = HERE.parent / "regress" / "20261224.tsv"
HEAD = ["番号", "題", "状態", "題名：違うフレーム", "操作：違うフレーム", "書き込み", "保存後のディスク", "復帰：違うフレーム", "復帰：ディスク",
        "保存：違うフレーム", "保存：ディスク", "保存の復帰：違うフレーム", "保存の復帰：ディスク"]
# ボタンの番号（libretro の決まり）：0＝B、2＝SELECT、3＝START、4〜7＝上下左右、8＝A。10＝面を替える、11＝ディスクを出す・入れる（FCEUmm）
PRESS = [3, 3, 8, 8, 8, 0, 2, 4, 5, 6, 7, 7]      # START と A を多めにして、先へ進みやすくする
# 別の操作（save_keys）で書き込みが起きるゲームと、面を替えるフレーム。FCEUmm で本物の BIOS を使って見つけた（2026-12-24）
SAVES = {60: [1200], 68: [], 74: [900, 1500], 112: [1200], 146: [1200], 151: [], 153: [], 162: [1200], 175: [], 229: [1200, 2400],
         168: [1791, 4061], 190: [2825, 4656], 191: [2834, 4657], 221: [1108, 1866, 2295, 2724, 3121, 3550, 4506, 5396]}
SAVE_SHIFT = {151: 0, 168: 48, 190: 48, 191: 48, 221: 48}   # 操作の始まりをずらすフレーム（書き込みが起きた値）。表に無い物は 40
END_TITLE, END_PLAY, END_SAVE, END_BACK = 2200, 6000, 6600, 12000
PLAY_FROM = 1300                                  # どのゲームも、ここまでに起動の画面が終わっている
STILL = 600                                       # 画面が止まったと見る長さ（10 秒）
BOOT_FROM = 600                                   # いちばん早いゲームが渡る頃。ここから、画面がそろう所を探す


def die(text):
    """始められない・比べられない時に、理由を出して 2 で終わる（1 は「悪い物あり」なので、取り違えないように分ける）。"""
    print(text, file=sys.stderr)
    sys.exit(2)


def check_out(out):
    """出力のフォルダが、書いてよい場所でなければ止める（ゲームの中身が入るので、リポジトリの中は断る）。"""
    try:
        check_place(out / "x")
    except PlaceError as e:
        die(f"--out：{e}")


def play_keys(n):
    """n 番のゲームの操作 [[ボタン, 始めのフレーム, 長さ], …] を返す。n だけで決まるので、どの BIOS でも同じ。"""
    r, keys = random.Random(n), []
    for f in range(800, END_PLAY, 60):            # 1 秒に 1 回、どれかのボタン
        if 2380 <= f < 2700 or 4180 <= f < 4500:  # 面替えの前後は押さない
            continue
        keys.append([r.choice(PRESS), f + r.randrange(20), r.choice([4, 6, 20])])
    for f in (2400, 4200):                        # 出す → 面を替える → 入れる
        keys += [[11, f, 6], [10, f + 60, 6], [11, f + 160, 6]]
    return keys


def save_keys(n):
    """SAVES のゲームの、保存まで進める操作。START・A・B・方向を 1 フレームずつ決まった周期で押す（play_keys と同じ形で返す）。"""
    keys, shift = [], SAVE_SHIFT.get(n, 40)
    for f in range(240 + shift, END_SAVE):
        g = f - shift
        p, push = g % 120, []
        if p < 6:                                 # 2 秒ごとに START
            push.append(3)
        if 40 <= p < 46 or 80 <= p < 86:          # その間に A を 2 回
            push.append(8)
        if 60 <= p < 64 and g % 600 > 300:        # 10 秒のうち後の 5 秒だけ B
            push.append(0)
        if g > 1500:                              # 始まって 25 秒から、方向を 45 フレームずつ（右 3・下・左・上）
            push.append([7, 7, 7, 5, 6, 4][(g // 45) % 6])
        if g % 1400 > 1390:                       # 約 23 秒ごとに SELECT
            push.append(2)
        keys += [[k, f, 1] for k in push]
    for f in SAVES[n]:                            # 出す → 面を替える → 入れる
        keys += [[11, f, 6], [10, f + 60, 6], [11, f + 160, 6]]
    return keys


def flip_now(keys, i):
    """操作の一覧に、i フレーム目からの面替え（出す → 面を替える → 入れる）をはさんで返す。その間の 260 フレームは、ほかのボタンを押さない。"""
    done = [[k, f, min(t, i - f)] for k, f, t in keys if f < i]        # 押している途中の物は、ここで離す
    return done + [[11, i + 1, 6], [10, i + 60, 6], [11, i + 160, 6]] + [x for x in keys if x[1] > i + 260]


def worker(spec_path):
    """1 回だけ動かす側（別のプロセスで動く。コアは 1 つのプロセスで何度も使えないため）。

    仕様の json（core・bios・disk・end・keys・out）を読み、out に hash.txt（全フレームの画面の CRC32）・
    last.png（終わりの画面）・save.fds（終わりのディスク）を書く。
    still（フレーム）があれば、そこから後は、画面が STILL フレームの間ほとんど変わらない時だけ面を替え、実際にした操作と
    面を替えたフレームを keys.json に書く（long_test.py が使う）。
    """
    from ctypes import (CDLL, CFUNCTYPE, POINTER, Structure, addressof, byref, c_bool, c_char_p, c_short, c_size_t,
                        c_uint, c_void_p, cast, create_string_buffer, string_at)
    from PIL import Image
    s = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    out, disk = Path(s["out"]), Path(s["disk"])
    U, P, B, Z = c_uint, c_void_p, c_bool, c_size_t
    core = CDLL(s["core"])
    sysdir, savedir = create_string_buffer(s["bios"].encode()), create_string_buffer(str(out).encode())
    st = {"fmt": 0, "frame": None, "keys": set()}

    def env(cmd, ptr):                            # コアからの問い合わせ。答えるのは、フォルダ・画面の形・設定の変更なし、だけ
        if cmd in (9, 30, 31):                    # 9＝BIOS のフォルダ、30・31＝部品とセーブのフォルダ
            cast(ptr, POINTER(P))[0] = addressof(sysdir if cmd == 9 else savedir)
        elif cmd == 10:                           # 画面の点の形
            st["fmt"] = cast(ptr, POINTER(U))[0]
        elif cmd == 3:                            # 同じ画面を省くか：省かない
            cast(ptr, POINTER(B))[0] = False
        else:
            return False
        return True

    def video(buf, w, h, pitch):                  # 1 フレームの画面を受け取る
        if buf:
            st["frame"], st["new"] = (string_at(buf, pitch * h), w, h, pitch), True

    calls = {
        "environment": CFUNCTYPE(B, U, P)(env),
        "video_refresh": CFUNCTYPE(None, P, U, U, Z)(video),
        "audio_sample": CFUNCTYPE(None, c_short, c_short)(lambda l, r: None),
        "audio_sample_batch": CFUNCTYPE(Z, P, Z)(lambda p, n: n),
        "input_poll": CFUNCTYPE(None)(lambda: None),
        "input_state": CFUNCTYPE(c_short, U, U, U, U)(lambda port, dev, idx, k: int(port == 0 and k in st["keys"])),
    }
    for name, func in calls.items():
        getattr(core, "retro_set_" + name)(func)

    class Game(Structure):
        _fields_ = [("path", c_char_p), ("data", c_char_p), ("size", Z), ("meta", P)]

    data = disk.read_bytes()
    game = Game(str(disk).encode(), data, len(data), None)
    core.retro_init()
    core.retro_load_game.restype = B
    if not core.retro_load_game(byref(game)):
        sys.exit("ディスクを読めません")
    core.retro_get_memory_data.restype, core.retro_get_memory_size.restype = P, Z
    marks, still, flips = [], s.get("still"), []
    for i in range(1, s["end"] + 1):
        # 3 種類までは「止まっている」と見る（字が点滅するだけの「B 面を入れてください」の画面があるため）
        if still and i >= still and len(marks) >= STILL and len(set(marks[-STILL:])) <= 3:
            s["keys"] = flip_now(s["keys"], i)
            flips.append(i)
            still = i + 1200                      # 替えた後の読み込みを、20 秒は待つ
        st["keys"] = {k for k, f, t in s["keys"] if f <= i < f + t}
        st["new"] = False
        core.retro_run()
        if not st["new"]:                         # 画面が来ないのに続けると、前の画面を数え続けて「同じ」になる
            sys.exit(f"{i} フレーム目の画面が来ない")
        marks.append(f"{zlib.crc32(st['frame'][0]):08x}")
    b, w, h, p = st["frame"]
    Image.frombytes("RGB", (w, h), b, "raw", {2: "BGR;16", 1: "BGRX", 0: "BGR;15"}[st["fmt"]], p).save(out / "last.png")
    size = core.retro_get_memory_size(0)          # 0＝コアの「セーブ用メモリー」。FCEUmm ではディスクの全部の面
    if not size:
        sys.exit("書いた後のディスクを取り出せません")
    (out / "save.fds").write_bytes(string_at(core.retro_get_memory_data(0), size))
    if still:
        (out / "keys.json").write_text(json.dumps([s["keys"], flips]))
    (out / "hash.txt").write_text("\n".join(marks))   # 最後に書く。これがあれば、終わりまで動いた印になる


def run_one(a, n, kind, who, disk, keys, end, still=None):
    """n 番のゲームを、別のプロセスで 1 回動かす。（画面の CRC の一覧, 終わりのディスクの中身）を返す。失敗は例外。still は worker の説明を参照。"""
    out = a.out / kind / f"{n}_{who}"
    shutil.rmtree(out, ignore_errors=True)        # 前の回の記録を、今の回の物と取り違えないように消す
    out.mkdir(parents=True)
    game = out / "game.fds"
    game.write_bytes(disk)
    spec = out / "spec.json"
    bios = a.real if who == "real" else a.mine
    spec.write_text(json.dumps(dict(core=str(a.core), bios=str(bios), disk=str(game), out=str(out), end=end, keys=keys, still=still)), encoding="utf-8")
    try:
        p = subprocess.run([sys.executable, str(HERE / "regress.py"), "worker", str(spec)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=600)
        if p.returncode or not (out / "hash.txt").exists():
            raise RuntimeError(f"{kind} {who}: 番号 {p.returncode} {(p.stderr.strip().splitlines() or ['記録なし'])[-1][:120]}")
        marks, save = (out / "hash.txt").read_text().split(), (out / "save.fds").read_bytes()
    finally:                                      # 失敗した時も、ゲームの中身は残さない
        game.unlink(missing_ok=True)
        (out / "save.fds").unlink(missing_ok=True)
    if len(marks) != end:
        raise RuntimeError(f"{kind} {who}: 画面の記録が {len(marks)} 個（{end} 個のはず）")
    want = len(disk) - (16 if disk[:4] == b"FDS\x1a" else 0)       # 先頭に 16 バイトの見出しが付く形もある。戻るディスクには付かない
    if len(save) != want:                         # 大きさが違うと、書き込みの有る無しも、本物と自作の違いも、正しく見られない
        raise RuntimeError(f"{kind} {who}: 終わりのディスクが {len(save)} バイト（{want} バイトのはず）")
    if keys and len(set(marks[PLAY_FROM:])) == 1:  # 操作をしたのに画面が 1 種類だけ＝動いていない。両方が同じ所で止まると、違いは 0 になる
        raise RuntimeError(f"{kind} {who}: 画面が動かない")
    return marks, save


def after_boot(x, y):
    """本物と自作の画面が初めて 4 フレーム続けて同じになった所から後の、違うフレームの数。

    起動の画面は自作の絵なので、本物と違ってよい。そこを数えないために、そろう所を探す。PLAY_FROM までにそろい始めない物は、
    起動が遅い・途中で止まったと見て、BOOT_FROM から全部を数える（後の暗い画面でたまたまそろっても、見逃さないように）。
    """
    end = min(len(x), len(y))
    start = next((i for i in range(BOOT_FROM, min(end - 3, PLAY_FROM)) if x[i:i + 4] == y[i:i + 4]), BOOT_FROM)
    return sum(x[i] != y[i] for i in range(start, end))


def restart_pair(a, n, kind, disks):
    """保存した後のディスク（本物, 自作）から起動し直し、（本物の画面の一覧, 終わりのディスク, 自作の画面の一覧, 終わりのディスク）を返す。restart と write_test.py が呼ぶ。"""
    r = random.Random(n)
    keys = [[r.choice(PRESS), f + r.randrange(20), r.choice([4, 6, 20])] for f in range(800, END_BACK, 60)]      # 1 秒に 1 回、どれかのボタン
    h1, s1 = run_one(a, n, kind, "real", disks[0], keys, END_BACK, still=PLAY_FROM)
    keys = json.loads((a.out / kind / f"{n}_real" / "keys.json").read_text())[0]      # 面替えの入った、実際の操作
    return h1, s1, *run_one(a, n, kind, "mine", disks[1], keys, END_BACK)


def restart(a, n, kind, disks):
    """保存した後のディスク（本物, 自作）から起動し直して比べ、（違うフレームの数, ディスクが「同じ」か「違う」か）を返す。one が呼ぶ。"""
    h1, s1, h2, s2 = restart_pair(a, n, kind, disks)
    return [sum(x != y for x, y in zip(h1[PLAY_FROM:], h2[PLAY_FROM:])), "同じ" if s1 == s2 else "違う"]


def one(a, n, title):
    """1 本を全部の流し方で比べて、表の 1 行（HEAD の順）を返す。流せなかった時は、状態に理由を書く。"""
    try:
        with zipfile.ZipFile(a.disks / f"{title}.zip") as z:
            names = [x for x in z.namelist() if x.lower().endswith(".fds")]
            if len(names) != 1:                   # 2 つ以上あると、どれを流したか分からなくなる
                raise RuntimeError(f"zip の中の .fds が {len(names)} 個")
            disk = z.read(names[0])
        body = disk[16:] if disk[:4] == b"FDS\x1a" else disk      # 先頭に 16 バイトの見出しが付く形もある
        t = [run_one(a, n, "title", w, disk, [], END_TITLE)[0] for w in ("real", "mine")]
        keys = play_keys(n)
        (hr, sr), (hm, sm) = [run_one(a, n, "play", w, disk, keys, END_PLAY) for w in ("real", "mine")]
        row = [n, title, "ok", after_boot(*t), sum(x != y for x, y in zip(hr[PLAY_FROM:], hm[PLAY_FROM:])),
               "あり" if sr != body else "", "同じ" if sr == sm else "違う", "", "", "", "", "", ""]
        if sr != body or sm != body:              # どちらかが書き込んだら、保存したディスクから起動し直す
            row[7:9] = restart(a, n, "back", (sr, sm))
        if n in SAVES:
            keys = save_keys(n)
            (hr, sr), (hm, sm) = [run_one(a, n, "save", w, disk, keys, END_SAVE) for w in ("real", "mine")]
            row[9:] = [sum(x != y for x, y in zip(hr[PLAY_FROM:], hm[PLAY_FROM:])),
                       "書き込みなし" if sr == body else "同じ" if sr == sm else "違う",
                       *restart(a, n, "saveback", (sr, sm))]
        return row
    except Exception as e:                        # 1 本の失敗で全部を止めない。理由は表に残し、終わりの番号も 2 にする
        return [n, title, "失敗：" + str(e).replace("\t", " ").replace("\n", " ")] + [""] * 10


def run(a):
    """run の命令。245 本を流して表を書き、終わりの番号を返す。"""
    a.real, a.mine, a.core, a.disks, a.out = (Path(x).resolve() for x in (a.real, a.mine, a.core, a.disks, a.out))
    check_out(a.out)
    (a.out / "result.tsv").unlink(missing_ok=True)      # この後のどこで止まっても、前の回の表を今の結果と取り違えないように、先に消す
    for p in (a.real / "disksys.rom", a.mine / "disksys.rom", a.core, a.disks):
        if not p.exists():
            die(f"見つかりません：{p}")
    crc = {name: f"{zlib.crc32(p.read_bytes()):08x}" for name, p in
           (("本物の BIOS", a.real / "disksys.rom"), ("自作の BIOS", a.mine / "disksys.rom"), ("コア", a.core), ("この道具", HERE / "regress.py"))}
    if crc["本物の BIOS"] == crc["自作の BIOS"]:    # 同じ物どうしを比べると、全部が「同じ」になってしまう
        die("本物と自作の disksys.rom が同じ物です")
    lo, _, hi = a.range.partition("-")
    games = [(int(l.split("\t")[0]), l.split("\t")[1]) for l in LIST.read_text(encoding="utf-8").splitlines()[1:]]
    games = [g for g in games if int(lo) <= g[0] <= int(hi or lo)]
    if len(games) != int(hi or lo) - int(lo) + 1:
        die(f"--range {a.range} のうち、一覧にあるのは {len(games)} 本だけです")
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "run.txt").write_text("".join(f"{k}\t{v}\n" for k, v in crc.items()) + f"範囲\t{a.range}\n", encoding="utf-8")
    rows = []
    with ThreadPoolExecutor(a.jobs) as ex, open(a.out / "result.tsv", "w", encoding="utf-8", newline="\n") as f:
        f.write("\t".join(HEAD) + "\n")
        for row in ex.map(lambda g: one(a, *g), games):
            rows.append(row)
            f.write("\t".join(map(str, row)) + "\n")
            f.flush()
    ok = [r for r in rows if r[2] == "ok"]
    disks = (6, 8, 10, 12)                        # ディスクの中身を比べた列。空（流していない）か「同じ」でなければ悪い物
    bad = [r for r in ok if any(r[i] not in ("", "同じ") for i in disks)]
    print(f"{len(rows)} 本：流せた {len(ok)}、題名が同じ {sum(r[3] == 0 for r in ok)}、操作の画面が同じ {sum(r[4] == 0 for r in ok)}、"
          f"保存後のディスクが違う {len(bad)}、復帰を見た {sum(r[8] != '' or r[12] != '' for r in ok)}")
    for r in rows:
        if r not in ok or r in bad or r[3] or r[4] or r[7] or r[9] or r[11]:
            print("\t".join(map(str, r)))
    return 2 if len(ok) < len(rows) or not rows else 1 if bad else 0


def compare(a):
    """compare の命令。前の表より、違うフレームが増えた・ディスクが違うようになった・流せなくなったゲームを並べる。

    どちらかの表に無い・流せていない・前は見たのに今回は見ていない物は、「確かめられなかった」に数えて 2 で終わる。
    """
    def load(p):
        lines = [l.split("\t") for l in Path(p).read_text(encoding="utf-8").splitlines()]
        if not lines or lines[0] != HEAD or any(len(l) != len(HEAD) for l in lines):
            die(f"表の形が違います（この道具の run で作った表を渡す）：{p}")
        rows = {int(l[0]): l for l in lines[1:]}
        # 番号の重なりと、流せたのに必ず入るはずの欄が空の行は、違い 0 と取り違えるので断る
        if len(rows) != len(lines) - 1 or any(l[2] == "ok" and "" in (l[3], l[4], l[6]) for l in rows.values()):
            die(f"表の中身がおかしい（番号の重なりか、空の欄）：{p}")
        return rows
    old, new = load(a.old), load(a.new)
    missing, worse, both = [], [], 0
    for n in sorted(set(old) | set(new)):
        o, r = old.get(n), new.get(n)
        if o is None or r is None or o[2] != "ok" or r[2] != "ok":
            missing.append(n)
            print(n, (r or o)[1], "比べられない：前の表", o[2] if o else "無い", "／新しい表", r[2] if r else "無い")
            continue
        both += 1
        lost = [HEAD[i] for i in range(7, 13) if o[i] != "" and r[i] == ""]      # 前は流したのに、今回は流していない列
        if lost:
            missing.append(n)
            print(n, r[1], "今回は見ていない：" + "、".join(lost))
        more = [HEAD[i] for i in (3, 4, 7, 9, 11) if int(r[i] or 0) > int(o[i] or 0)]
        more += [HEAD[i] for i in (6, 8, 10, 12) if r[i] not in ("", "同じ") and o[i] in ("", "同じ")]
        if more:
            worse.append(n)
            print(n, r[1], "悪くなった：" + "、".join(more), o[3:], "→", r[3:])
    print(f"比べた {both} 本、悪くなった {len(worse)} 本、確かめられなかった {len(missing)} 本 {missing}")
    return 2 if missing or not both else 1 if worse else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        worker(sys.argv[2])
        sys.exit(0)
    p = argparse.ArgumentParser(description="245 本を流して、本物の BIOS と自作の BIOS を比べる")
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("run")
    q.add_argument("real")
    q.add_argument("mine")
    q.add_argument("--core", required=True)
    q.add_argument("--disks", required=True)
    q.add_argument("--out", required=True)
    q.add_argument("--range", default="1-245")
    q.add_argument("--jobs", type=int, default=8)
    q = sub.add_parser("compare")
    q.add_argument("old")
    q.add_argument("new")
    a = p.parse_args()
    try:
        code = run(a) if a.cmd == "run" else compare(a)
    except Exception:                             # 思わぬ失敗も 2 にする（Python の決まりでは 1 になり、「悪い物あり」と混ざる）
        traceback.print_exc()
        code = 2
    sys.exit(code)
