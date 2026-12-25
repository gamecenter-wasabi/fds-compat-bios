r"""決めた操作（replay_keys.json。人が画面を見て作った物と、自動の探索で見つけた物）を流し、本物の BIOS と自作の BIOS を比べる道具（FCEUmm）。

何のためか
    乱数の操作（regress.py・long_test.py）では、決まった順番の操作が要る画面（名前の登録など）を抜けられないゲームがある。
    そういうゲームの操作を残しておき、BIOS を直した時に、同じ所まで進むかを毎回確かめる。

使い方（tools/ の中で。PYTHONUTF8=1 と PYTHONDONTWRITEBYTECODE=1 を付ける）
    python replay.py 本物のフォルダ 自作のフォルダ --core fceumm_libretro.dll --disks ゲームのフォルダ --out 出力 [--only 145]
    フォルダの決まり（字だけ本物にした版・リポジトリの外に置く）は regress.py と同じ。
    終わりの番号：0＝全部よし、1＝見直す物がある、2＝流せなかった物がある。
    「見直す物」は、ディスクが違う・ディスクが変わるはずなのに変わらない・目印の画面まで進んでいない・画面の違いが 20 フレームより多い、のどれか。

replay_keys.json の形（番号は regress/20261224.tsv の番号）
    about      どこまで進む操作か
    keys       [[ボタンの番号, 押し始めるフレーム, 押す長さ], …]　番号の意味は regress.py の PRESS の所。フレームは本物の BIOS に合わせてある
    end        流すフレームの数
    see        [[フレーム, 画面の CRC32], …]　目当ての所まで進んだ事の目印。人が画面を見て確かめた、本物の BIOS での値（hash.txt の値）
               FCEUmm の版を替えると値も変わる事がある。その時は last.png を見て確かめてから直す
    write      true なら、本物の BIOS でディスクの中身が変わる操作
    again      書き込んだディスクから起動し直した後の操作（無ければ、起動し直しは試さない）
    again_end  その時に流すフレームの数
    again_see  その時の目印
"""
import argparse
import json
import shutil
import sys
import traceback
import zipfile
from pathlib import Path

from regress import HERE, LIST, PLAY_FROM, check_out, die, run_one

LIMIT = 20            # 画面の違いを「少し」と見る上限（フレーム）。long_test.py の一覧と同じ値


def pair(a, n, kind, disks, keys, end, see):
    """同じ操作を本物と自作で流す。disks は（本物に渡すディスク, 自作に渡すディスク）、see は目印の画面。

    返す物：（違うフレームの数, 目印と違ったフレームの一覧, 終わりのディスク：本物, 同：自作）。one が呼ぶ。
    """
    if end <= PLAY_FROM or not keys or not see or any(not PLAY_FROM < f <= end for f, _ in see):
        raise RuntimeError(f"replay_keys.json の {kind} の操作・目印・フレームの数がおかしい")      # 何も比べずに「よし」にしない
    (hr, sr), (hm, sm) = [run_one(a, n, kind, w, d, keys, end) for w, d in zip(("real", "mine"), disks)]
    diff = sum(hr[i] != hm[i] for i in range(PLAY_FROM, end))      # 起動の画面は自作の絵なので、その後だけを比べる
    return diff, [f for f, crc in see if hr[f - 1] != crc], sr, sm


def one(a, n, title, case):
    """1 本を流し、見直す理由の一覧を返す（空なら、よし）。結果は 1 行ずつ画面に出す。main が呼ぶ。"""
    with zipfile.ZipFile(a.disks / f"{title}.zip") as z:
        names = [x for x in z.namelist() if x.lower().endswith(".fds")]
        if len(names) != 1:
            raise RuntimeError(f"zip の中の .fds が {len(names)} 個")
        disk = z.read(names[0])
    body = disk[16:] if disk[:4] == b"FDS\x1a" else disk           # 先頭に 16 バイトの見出しが付く形もある
    bad = []
    for kind in ("replay", "again"):                               # 前の回の記録を、今の回の物と取り違えないように消す
        for who in ("real", "mine"):
            shutil.rmtree(a.out / kind / f"{n}_{who}", ignore_errors=True)
    diff, off, sr, sm = pair(a, n, "replay", (disk, disk), case["keys"], case["end"], case["see"])
    wrote = sum(x != y for x, y in zip(sr, body))                  # 大きさが同じ事は run_one が見ている
    print(f"{n} {title}\n  {case['about']}\n  操作：違うフレーム {diff}、元のディスクから変わったバイト {wrote}、ディスク {'同じ' if sr == sm else '違う'}")
    if case["write"] and not wrote:                                # 操作が途中でずれると、書き込みの所まで進まない。同じでも、よしにしない
        bad.append("本物でもディスクが変わらない（操作が合っていない）")
    if off:                                                        # 両方が同じ所で止まると、画面もディスクも同じになる
        bad.append(f"本物で、目当ての画面まで進んでいない（フレーム {off}）")
    if sr != sm:
        bad.append("ディスクが違う")
    if diff > LIMIT:
        bad.append(f"画面の違いが {diff} フレーム")
    if "again" in case:                                            # それぞれが自分で書いたディスクから起動し直す
        diff, off, sr, sm = pair(a, n, "again", (sr, sm), case["again"], case["again_end"], case["again_see"])
        print(f"  起動し直し：違うフレーム {diff}、ディスク {'同じ' if sr == sm else '違う'}")
        if sr != sm:
            bad.append("起動し直した後のディスクが違う")
        if off:
            bad.append(f"起動し直した後、本物で目当ての画面まで進んでいない（フレーム {off}）")
        if diff > LIMIT:
            bad.append(f"起動し直した後の画面の違いが {diff} フレーム")
    for b in bad:
        print("  見直す：" + b)
    return bad


def main(a):
    """操作のあるゲームを順に流し、終わりの番号を返す。"""
    a.real, a.mine, a.core, a.disks, a.out = (Path(x).resolve() for x in (a.real, a.mine, a.core, a.disks, a.out))
    check_out(a.out)
    for p in (a.real / "disksys.rom", a.mine / "disksys.rom", a.core, a.disks):
        if not p.exists():
            die(f"見つかりません：{p}")
    if (a.real / "disksys.rom").read_bytes() == (a.mine / "disksys.rom").read_bytes():
        die("本物と自作の disksys.rom が同じ物です")
    cases = json.loads((HERE / "replay_keys.json").read_text(encoding="utf-8"))
    titles = {l.split("\t")[0]: l.split("\t")[1] for l in LIST.read_text(encoding="utf-8").splitlines()[1:]}
    want = a.only.split(",") if a.only else list(cases)
    if not want or [n for n in want if n not in cases or n not in titles]:
        die("流す物が無いか、操作か題の無い番号があります：" + a.only)
    bad = fail = 0
    for n in want:
        try:
            bad += bool(one(a, int(n), titles[n], cases[n]))
        except Exception as e:                                     # 1 本の失敗で全部を止めない。終わりの番号は 2 にする
            fail += 1
            print(f"{n} 失敗：{e}")
    print(f"{len(want)} 本：流せた {len(want) - fail}、見直す物 {bad}")
    return 2 if fail else 1 if bad else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="決めた操作を流して、本物の BIOS と自作の BIOS を比べる")
    p.add_argument("real")
    p.add_argument("mine")
    p.add_argument("--core", required=True)
    p.add_argument("--disks", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--only", default="")          # 流す番号（, で区切る）。無ければ全部
    try:
        code = main(p.parse_args())
    except Exception:                             # 思わぬ失敗は 2（Python の決まりでは 1 になり、「見直す物あり」と混ざる）
        traceback.print_exc()
        code = 2
    sys.exit(code)
