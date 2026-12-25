r"""手持ちの 245 本を 1 本約 8 分ずつ流し、本物の BIOS と自作の BIOS を比べる道具（FCEUmm）。regress.py より先の場面まで見る。

いつ使うか
    regress.py で悪くなった物が無い事を見た後、節目（取り込みの前・配る前）に流す。12 本ずつ同時で 40 分ほど。

使い方（tools/ の中で。PYTHONUTF8=1 と PYTHONDONTWRITEBYTECODE=1 を付ける）
    python long_test.py 本物のフォルダ 自作のフォルダ --core fceumm_libretro.dll --disks ゲームのフォルダ --out 出力
                        [--range 1-245] [--jobs 12] [--still 1500] [--seed 0] [--press 3,3,8,8,8,8,0,2,4,5,6,7,7]
    結果の表は 出力/long.tsv。フォルダの決まり（字だけ本物にした版・リポジトリの外に置く）は regress.py と同じ。
    終わりの番号：0＝ディスクが全部同じ、1＝ディスクが違う物・片方だけ画面が止まった物がある、2＝流せなかった物がある。

流し方（1 本につき 3 回）
    1. 本物の BIOS で、乱数で決めたボタンを押しながら流す。画面が 10 秒ほど変わらない時だけ、ディスクの面を替える。した操作を記録する
    2. 記録した操作を、本物の BIOS でもう 1 回流す（1 と画面が違えば、記録の間違いなので失敗にする）
    3. 同じ操作を、自作の BIOS で流して比べる

結果の見方
    画面の違いは、悪い物とは限らない。渡る時刻が数サイクル違うだけで、乱数を使うゲームは敵や牌が変わり、長く流すほど離れていく。
    終わりの画面（出力/play/番号_real・番号_mine の last.png）が同じような場面かを見る。面替えは本物に合わせた時刻なので、
    自作の側の進み方がずれると、面が合わずに「DISK ERROR 07」などになる事もある。見分け方は 設計.md の 10 章。

先へ進まないゲーム
    --still を遅く（4000 など。始めの読み込みの途中でディスクを抜かない）、--press で SELECT（2）や方向（4〜7）を増やすと、
    名前の登録などを抜けられる事がある（48・51・138・224 番で確かめた）。
"""
import argparse
import json
import random
import sys
import traceback
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from regress import LIST, PLAY_FROM, check_out, die, run_one

END = 30000                                       # 約 8 分（1 秒に 60 フレーム）
HEAD = ["番号", "題", "状態", "違うフレーム", "最初に違ったフレーム", "書き込んだバイト", "ディスク", "画面の種類：本物", "画面の種類：自作",
        "終わりの 50 秒の種類：本物", "終わりの 50 秒の種類：自作", "面を替えた回数"]


def press_keys(n, a):
    """n 番のゲームのボタン操作を、番号と --seed で決まる乱数で作る。40 フレームに 1 回、--press の中のどれかを押す（形は regress.py と同じ）。"""
    r, buttons = random.Random(5000 + n + a.seed), [int(x) for x in a.press.split(",")]
    return [[r.choice(buttons), f + r.randrange(12), r.choice([4, 8, 25])] for f in range(800, END, 40)]


def one(a, n, title):
    """1 本を流して比べ、表の 1 行（HEAD の順）を返す。流せなかった時は、状態に理由を書く。"""
    try:
        with zipfile.ZipFile(a.disks / f"{title}.zip") as z:
            names = [x for x in z.namelist() if x.lower().endswith(".fds")]
            if len(names) != 1:
                raise RuntimeError(f"zip の中の .fds が {len(names)} 個")
            disk = z.read(names[0])
        body = disk[16:] if disk[:4] == b"FDS\x1a" else disk      # 先頭に 16 バイトの見出しが付く形もある
        h0, _ = run_one(a, n, "drive", "real", disk, press_keys(n, a), END, a.still)
        keys, flips = json.loads((a.out / "drive" / f"{n}_real" / "keys.json").read_text())
        (hr, sr), (hm, sm) = [run_one(a, n, "play", w, disk, keys, END) for w in ("real", "mine")]
        if hr != h0:
            raise RuntimeError("記録した時と、本物の画面が違う")
        if len(sr) != len(body) or len(sm) != len(body):
            raise RuntimeError(f"ディスクの大きさが違う：元 {len(body)}、本物 {len(sr)}、自作 {len(sm)}")
        diff = [i + 1 for i in range(PLAY_FROM, END) if hr[i] != hm[i]]
        kinds = [len(set(h[f:])) for f in (PLAY_FROM, END - 3000) for h in (hr, hm)]      # 出た画面の種類の数。1 なら動いていない
        return [n, title, "ok", len(diff), diff[0] if diff else "", sum(x != y for x, y in zip(sr, body)),
                "同じ" if sr == sm else "違う", *kinds, len(flips)]
    except Exception as e:                        # 1 本の失敗で全部を止めない。理由は表に残し、終わりの番号も 2 にする
        return [n, title, "失敗：" + str(e).replace("\t", " ").replace("\n", " ")] + [""] * (len(HEAD) - 3)


def main(a):
    """範囲のゲームを流して表を書き、終わりの番号を返す。"""
    a.real, a.mine, a.core, a.disks, a.out = (Path(x).resolve() for x in (a.real, a.mine, a.core, a.disks, a.out))
    check_out(a.out)
    for p in (a.real / "disksys.rom", a.mine / "disksys.rom", a.core, a.disks):
        if not p.exists():
            die(f"見つかりません：{p}")
    if (a.real / "disksys.rom").read_bytes() == (a.mine / "disksys.rom").read_bytes():
        die("本物と自作の disksys.rom が同じ物です")
    if a.still < 1:
        die("--still は 1 以上のフレーム")
    lo, _, hi = a.range.partition("-")
    games = [(int(l.split("\t")[0]), l.split("\t")[1]) for l in LIST.read_text(encoding="utf-8").splitlines()[1:]]
    games = [g for g in games if int(lo) <= g[0] <= int(hi or lo)]
    if len(games) != int(hi or lo) - int(lo) + 1:
        die(f"--range {a.range} のうち、一覧にあるのは {len(games)} 本だけです")
    a.out.mkdir(parents=True, exist_ok=True)
    rows = []
    with ThreadPoolExecutor(a.jobs) as ex, open(a.out / "long.tsv", "w", encoding="utf-8", newline="\n") as f:
        f.write("\t".join(HEAD) + "\n")
        for row in ex.map(lambda g: one(a, *g), games):
            rows.append(row)
            f.write("\t".join(map(str, row)) + "\n")
            f.flush()
    ok = [r for r in rows if r[2] == "ok"]
    bad = [r for r in ok if r[6] != "同じ" or (r[9] == 1) != (r[10] == 1)]      # ディスクが違う・片方だけ終わりの画面が止まった
    print(f"{len(rows)} 本：流せた {len(ok)}、画面が全部同じ {sum(r[3] == 0 for r in ok)}、書き込みがあった {sum(r[5] > 0 for r in ok)}、"
          f"見直す物 {len(bad)}")
    for r in rows:
        if r not in ok or r in bad or r[3] > 20:
            print("\t".join(map(str, r)))
    return 2 if len(ok) < len(rows) else 1 if bad else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="245 本を約 8 分ずつ流して、本物の BIOS と自作の BIOS を比べる")
    p.add_argument("real")
    p.add_argument("mine")
    p.add_argument("--core", required=True)
    p.add_argument("--disks", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--range", default="1-245")
    p.add_argument("--jobs", type=int, default=12)
    p.add_argument("--still", type=int, default=1500)      # ここから後だけ面を替える（フレーム）
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--press", default="3,3,8,8,8,8,0,2,4,5,6,7,7")      # START と A を多め。番号の意味は regress.py の PRESS の所
    a = p.parse_args()
    try:
        code = main(a)
    except Exception:                             # 思わぬ失敗は 2（Python の決まりでは 1 になり、「見直す物あり」と混ざる）
        traceback.print_exc()
        code = 2
    sys.exit(code)
