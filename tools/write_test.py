r"""ディスクへ書き込むゲームを、書き込みが起きる操作で流し、本物の BIOS と自作の BIOS を比べる道具（FCEUmm）。

何のためか
    regress.py と long_test.py の操作では書き込みの起きないゲームのうち、ボタンの割合と面を替える時を変えると書き込みが起きた物を集めた。
    BIOS を直した時に、書いた中身と、書いたディスクからの起動し直しが、本物と同じままかを確かめる。

使い方（tools/ の中で。PYTHONUTF8=1 と PYTHONDONTWRITEBYTECODE=1 を付ける）
    python write_test.py 本物のフォルダ 自作のフォルダ --core fceumm_libretro.dll --disks ゲームのフォルダ --out 出力 [--only 144,183] [--jobs 12]
    結果の表は 出力/write.tsv。フォルダの決まり（字だけ本物にした版・リポジトリの外に置く）は regress.py と同じ。
    終わりの番号：0＝見直す物が無い、1＝見直す物がある、2＝流せなかった物がある。

流し方（1 本につき）
    1. 本物の BIOS で、乱数で決めたボタンを押しながら約 13 分流す。画面が 10 秒ほど変わらない時だけ面を替え、した操作を記録する
    2. 記録した操作を自作の BIOS で流し、ディスクの中身を比べる
    3. それぞれが書いたディスクから起動し直して比べる（操作は regress.py の起動し直しと同じ）

結果の見方
    「見直す物」は、ディスクが変わらない・書いた中身が違う・起動し直した後のディスクが違う・片方だけ終わりの画面が止まった、のどれか。
    バイトの数は、終わりのディスクを比べた物。元と同じ値を書いた時や、書いた後に元へ戻った時は数えない。
    時刻の乱数を保存するゲーム（RANDOM_SAVE）は、決めた場所だけ違ってよい。
    両方が同じ所で止まった物は「よし」になる。保存した中身がゲームに出る所まで見るのは、replay.py（人が画面を見て作った操作）の役目。
    画面の違うフレームの数は、表に出すだけ。時刻で乱数を作るゲームは、長く流すほど離れる。中身が違った時の見分け方は 設計.md の 10 章。
"""
import argparse
import json
import random
import sys
import traceback
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from regress import LIST, PLAY_FROM, check_out, die, restart_pair, run_one

END = 48000                                       # 約 13 分（1 秒に 60 フレーム）。書き込みの起きた時の長さ
# 操作の種類：(乱数の種, 押すボタンの割合, ここから後だけ面を替えるフレーム, 押す間隔のフレーム)。番号の意味は regress.py の PRESS の所
WAYS = {
    "標準": (91000, [3, 3, 8, 8, 8, 8, 0, 2, 4, 5, 6, 7, 7], 1500, 40),
    "右へ進む": (91001, [7, 7, 7, 7, 8, 8, 0, 3, 5], 1500, 40),
    "選ぶ": (91002, [8, 8, 8, 5, 5, 7, 4, 6, 2, 3], 1500, 50),
    "ゆっくり": (91003, [3, 8, 8, 5, 7, 2], 1500, 110),
    "面替えを遅く": (91004, [3, 3, 8, 8, 8, 0, 2, 4, 5, 6, 7], 4000, 40),
    "SELECT 多め": (91005, [2, 2, 2, 3, 8, 8, 5, 7], 1500, 60),
    "START 少なめ": (91007, [8, 8, 8, 0, 4, 5, 6, 7, 8, 8, 0, 4, 5, 6, 7, 3], 1500, 30),
    "標準・面替えを遅く": (95000, [3, 3, 8, 8, 8, 8, 0, 2, 4, 5, 6, 7, 7], 4000, 40),
    "右へ進む・面替えを遅く": (95001, [7, 7, 7, 7, 8, 8, 0, 3, 5], 4000, 40),
    "選ぶ・面替えを遅く": (95002, [8, 8, 8, 5, 5, 7, 4, 6, 2, 3], 4000, 50),
    "左右と A": (95006, [6, 7, 8, 8, 8, 5, 3], 2500, 30),
}
# 種類ごとの、書き込みが起きるゲームの番号（2026-12-24 に、16 種類を順に試して見つけた）
GAMES = {
    "標準": [34, 56, 69, 76, 81, 96, 116, 136, 144, 215, 216, 217, 225],
    "右へ進む": [36, 75, 154, 209],
    "選ぶ": [13, 53, 63, 183, 188],
    "ゆっくり": [10, 31, 128],
    "面替えを遅く": [43],
    "SELECT 多め": [77, 172],
    "START 少なめ": [117],
    "標準・面替えを遅く": [180],
    "右へ進む・面替えを遅く": [118],
    "選ぶ・面替えを遅く": [51],
    "左右と A": [73, 78],
}
# 正しく書いても、時刻の乱数で中身が違うゲームと、違ってよい場所（ディスクの先頭からのバイトの範囲。終わりの数は含まない）。
# 144 番は、始めの能力値などを乱数で決めて保存する。書いた 4,277 バイトは、本物でも自作でも、その時のゲームの RAM と同じだった。
# 場所は、ゲームへ渡る前の待ちを 8 通りに変えて流し、本物と違ったバイトから決めた：保存ファイルの先頭の 20 バイト・能力値の 10 バイト・その後の 1 バイト
RANDOM_SAVE = {144: [(106892, 106912), (110485, 110495), (110529, 110530)]}
HEAD = ["番号", "題", "状態", "判定", "操作の種類", "元のディスクと違うバイト：本物", "同：自作", "本物と自作で違うバイト", "違うフレーム",
        "起動し直し：本物と自作で違うバイト", "起動し直し：違うフレーム", "終わりの 50 秒の画面の種類（操作：本物・自作、起動し直し：本物・自作）", "見直す理由"]


def wrong(n, x, y):
    """2 つのディスクの違うバイトを数え、（全部の数, 違ってよい場所を除いた数）を返す。one が呼ぶ。"""
    diff = [i for i, (p, q) in enumerate(zip(x, y)) if p != q]
    return len(diff), sum(not any(lo <= i < hi for lo, hi in RANDOM_SAVE.get(n, [])) for i in diff)


def one(a, n, title, way):
    """1 本を流して比べ、表の 1 行（HEAD の順）を返す。main が呼ぶ。流せなかった時は、状態に理由を書き、そこまでに分かった事は残す。"""
    v, bad, state = [""] * 6, [], "ok"            # v＝表の 6〜11 番目の数
    kinds = []                                    # 終わりの約 50 秒に出た画面の種類の数。3 以下は止まっていると見る（字の点滅だけの画面があるため）

    def check(what, hr, hm):                      # 片方だけ止まった物を見つける。エラーの画面などで止まっても、ディスクは同じになる事があるため
        k = [len(set(h[-3000:])) for h in (hr, hm)]
        kinds.extend(k)
        if (k[0] <= 3) != (k[1] <= 3):
            bad.append(f"{what}、片方だけ画面が止まった（種類：本物 {k[0]}、自作 {k[1]}）")
        return sum(x != y for x, y in zip(hr[PLAY_FROM:], hm[PLAY_FROM:]))

    try:
        with zipfile.ZipFile(a.disks / f"{title}.zip") as z:
            names = [x for x in z.namelist() if x.lower().endswith(".fds")]
            if len(names) != 1:                   # 2 つ以上あると、どれを流したか分からなくなる
                raise RuntimeError(f"zip の中の .fds が {len(names)} 個")
            disk = z.read(names[0])
        body = disk[16:] if disk[:4] == b"FDS\x1a" else disk      # 先頭に 16 バイトの見出しが付く形もある
        seed, buttons, still, gap = WAYS[way]
        r = random.Random(seed + n * 10)          # 種を変えると操作が変わり、書き込みが起きなくなる
        keys = [[r.choice(buttons), f + r.randrange(12), r.choice([4, 8, 25])] for f in range(800, END, gap)]
        hr, sr = run_one(a, n, "play", "real", disk, keys, END, still)
        keys = json.loads((a.out / "play" / f"{n}_real" / "keys.json").read_text())[0]      # 面替えの入った、実際の操作
        hm, sm = run_one(a, n, "play", "mine", disk, keys, END)
        for i, (who, s) in enumerate((("本物", sr), ("自作", sm))):
            v[i] = sum(x != y for x, y in zip(s, body))
            if not v[i]:
                bad.append(f"{who}でディスクが変わらない")
        v[2], off = wrong(n, sr, sm)
        if off:
            bad.append(f"書いた中身が {off} バイト違う")
        v[3] = check("操作の終わりで", hr, hm)
        hr, sr, hm, sm = restart_pair(a, n, "back", (sr, sm))      # それぞれが自分で書いたディスクから起動し直す
        v[4], off = wrong(n, sr, sm)
        if off:
            bad.append(f"起動し直した後のディスクが {off} バイト違う")
        v[5] = check("起動し直した後", hr, hm)
    except Exception as e:                        # 1 本の失敗で全部を止めない。終わりの番号は 2 にする
        state = "失敗：" + str(e).replace("\t", " ").replace("\n", " ")
    return [n, title, state, "見直す" if bad else "よし" if state == "ok" else "未完了", way, *v, "・".join(map(str, kinds)), "／".join(bad)]


def main(a):
    """表のゲームを流して結果を書き、終わりの番号を返す。"""
    a.real, a.mine, a.core, a.disks, a.out = (Path(x).resolve() for x in (a.real, a.mine, a.core, a.disks, a.out))
    check_out(a.out)
    (a.out / "write.tsv").unlink(missing_ok=True)      # 始められなかった時に、前の回の表を今の回の物と取り違えないように消す
    for p in (a.real / "disksys.rom", a.mine / "disksys.rom", a.core, a.disks):
        if not p.exists():
            die(f"見つかりません：{p}")
    if (a.real / "disksys.rom").read_bytes() == (a.mine / "disksys.rom").read_bytes():
        die("本物と自作の disksys.rom が同じ物です")
    titles = {int(l.split("\t")[0]): l.split("\t")[1] for l in LIST.read_text(encoding="utf-8").splitlines()[1:]}
    ways = {n: w for w, ns in GAMES.items() for n in ns}
    if len(ways) != sum(map(len, GAMES.values())):
        die("GAMES に同じ番号が 2 つあります")
    want = [int(x) for x in a.only.split(",")] if a.only else sorted(ways)
    if len(set(want)) != len(want) or [n for n in want if n not in ways or n not in titles]:      # 同じ番号を同時に流すと、出力のフォルダがぶつかる
        die("同じ番号が 2 つあるか、操作か題の無い番号があります：" + a.only)
    a.out.mkdir(parents=True, exist_ok=True)
    bad = fail = 0
    with ThreadPoolExecutor(a.jobs) as ex, open(a.out / "write.tsv", "w", encoding="utf-8", newline="\n") as f:
        f.write("\t".join(HEAD) + "\n")
        for row in ex.map(lambda n: one(a, n, titles[n], ways[n]), want):
            f.write("\t".join(map(str, row)) + "\n")
            f.flush()
            fail += row[2] != "ok"
            bad += row[3] == "見直す"
            if row[3] != "よし":
                print(row[0], row[1], row[2], row[-1])
    print(f"{len(want)} 本：流せた {len(want) - fail}、失敗 {fail}、見直す物 {bad}" + ("（全部は比べていない）" if fail else ""))
    return 2 if fail else 1 if bad else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="書き込みが起きる操作を流して、本物の BIOS と自作の BIOS を比べる")
    p.add_argument("real")
    p.add_argument("mine")
    p.add_argument("--core", required=True)
    p.add_argument("--disks", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--only", default="")          # 流す番号（, で区切る）。無ければ全部
    p.add_argument("--jobs", type=int, default=12)
    try:
        code = main(p.parse_args())
    except Exception:                             # 思わぬ失敗は 2（Python の決まりでは 1 になり、「見直す物あり」と混ざる）
        traceback.print_exc()
        code = 2
    sys.exit(code)
