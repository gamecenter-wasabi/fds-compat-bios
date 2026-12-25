"""パソコンごとに違う場所（ゲームのフォルダなど）を読み、ファイルを書いてよい場所かを調べる共通の部品。

役割：hybrid.py・mix_rom.py・boot_compare.py・regress.py・test_*.py・art/render.py から呼ばれる。
設定の書き方：このフォルダに local_settings.json を作り、要る項目だけを書く（無くてもよい。その時は引数で場所を渡す）。
場所は絶対パスで書く（相対パスは、道具を動かした時のフォルダから数えるので、動かす所によって変わる）。
    Windows の例：       {"bios_dir": "C:/fds/bios", "games_dir": "C:/fds/games"}
    Linux・macOS の例：  {"bios_dir": "/home/me/fds/bios", "games_dir": "/home/me/fds/games"}
項目：
    bios_dir          本物の BIOS（real/disksys.rom）と、混ぜた ROM（hybrid/disksys.rom）のフォルダ
    games_dir         ゲームのディスクイメージのフォルダ（読むだけ）
    games_list        ゲームのファイル名の一覧（JSON の配列。順番がゲームの番号になる）
    cache_dir         boot_compare.py が、本物の BIOS での結果を保存しておくフォルダ
    temp_dir          テストの一時ファイルのフォルダ（無ければ OS の決めた所）
    disassembler      test_asm6502.py が照合に使う、別に書かれた逆アセンブラー（Python のファイル）
    ffmpeg            render.py が動画を作る時に使う ffmpeg（無ければ PATH から探す）
    reference_art     render.py が、出来た絵と並べて比べる元の絵
    forbidden_drives  書き込みを断るドライブの配列。例：["D:"]。Windows だけ。書かなければ、どのドライブにも書ける
注意：local_settings.json は Git に入れない（.gitignore に書いてある）。
"""
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILE = HERE / "local_settings.json"


class PlaceError(Exception):
    """書いてはいけない場所だった時の知らせ。"""


def load():
    """設定ファイルを読んで辞書で返す。ファイルが無ければ空の辞書。書き間違いは、黙って進まずに例外で止める。"""
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}


SETTINGS = load()


def setting(name, *below):
    """設定の場所を文字で返す。below はその下のファイルの名前。設定が無ければ None。"""
    base = SETTINGS.get(name)
    return str(Path(base, *below)) if base else None


def check_place(path, *keep):
    """書いてよい場所かを調べ、よければ絶対パスを返す。だめなら PlaceError。

    断る所：Git のリポジトリの中、この BIOS のフォルダの中、設定で断ると決めたドライブ、読むだけのファイル（keep）と同じ所。
    本物の BIOS やゲームの中身を含むファイルを、間違ってコミットしたり、元の ROM を上書きしたりしないため。
    """
    real = Path(os.path.realpath(path))
    for folder in real.parents:                       # どのリポジトリの中でも断る（.git はフォルダの時もファイルの時もある）
        if (folder / ".git").exists():
            raise PlaceError(f"{path} は Git のリポジトリの中。本物の BIOS やゲームの中身を含むので、リポジトリの外に書く")
    if HERE.parent in real.parents:                   # ZIP で受け取った時は .git が無いので、フォルダでも調べる
        raise PlaceError(f"{path} はこの BIOS のフォルダの中。外のフォルダに書く")
    if real.drive.upper() in [d.upper() for d in SETTINGS.get("forbidden_drives", [])]:
        raise PlaceError(f"{path} は、設定（local_settings.json）で書き込みを断ると決めたドライブの中")
    for original in keep:
        # 場所の文字だけでなく、ファイルの実体も比べる（ハードリンクや、大文字と小文字だけが違う名前は、文字では見分けられない）
        same_name = os.path.normcase(real) == os.path.normcase(os.path.realpath(original))
        if same_name or (real.exists() and os.path.exists(original) and os.path.samefile(real, original)):
            raise PlaceError(f"{path} は読むだけのファイルと同じ場所")
    return real
