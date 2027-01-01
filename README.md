# ファミコン ディスクシステムの互換 BIOS

[English](#english)

エミュレーターでディスクシステムのゲームを動かすための、独自に実装した互換 BIOS（8KB、6502 アセンブリ）。
本物の BIOS を解析して動きを仕様書にまとめ、その仕様書をもとにコードを新しく書きました。書いた後に、本物と動きや機械語を比べて確認しています。絵と字の形も自作です。本物のコード・ロゴ・字の形は写していません。
コード・絵・文書の作成には、生成 AI を使っています。
ゲームと本物の BIOS は入っていません。入手先の案内もしていません。ゲームは、自分で持っている物を使ってください。
ゲームとの互換のために処理の番地や時間などを本物に合わせてあるので、機械語の一部と、ディスクの形式で決まっているデータは、本物と同じになります。どこが、なぜ同じかは `似ている処理.md` にあります。

すぐに使う時は、「Releases」の `fds-compat-bios-v1.1.zip` をダウンロードしてください。同じ所に並ぶ「Source code」は、自分で組み立てる人向けで、組み立て済みの BIOS は入っていません。`互換性.md`・`設計.md` と、ソース・道具は、配布用の ZIP には入っていません。GitHub のリポジトリにあります。

## 使い方
1. すでに `disksys.rom` がある時は、上書きする前に、別の場所へコピーしておく。
2. ZIP を展開し、中の `disksys.rom`（自分で組み立てた物でも同じ）を、エミュレーターの BIOS のフォルダに置く。
   - RetroArch（FCEUmm・Mesen・Nestopia）：system フォルダに `disksys.rom` の名前で置く。
   - ほかのエミュレーターでは、BIOS のファイル名と置く場所が違う事がある。MAME での名前は `設計.md` の 10 章にある。
3. エミュレーターで、自分で用意したゲームのディスクイメージ（`.fds` など）を開く（`disksys.rom` を直接開くのではない）。
4. 「ディスクカードを いれてください」と出た時は、エミュレーターのディスクの操作で、1 枚目の A 面を入れる。ゲームの途中の面の入れ替えも、エミュレーターの操作で行う。

- 起動すると、黄色いディスクカードが装置へ入る絵が出て、そのままゲームへ進む。装置の LED は、カードが入ると緑で点滅する（読み込み中は点いたまま）。
- 起動の時に、短い音（自作）が 3 つ鳴る。
- ディスクが入っていない時は、看板が上から降りて来て、曲が流れ、猫と犬が走り回る（絵も曲も自作）。ディスクを入れると、ゲームが始まる。
- 字は、ディスクが無い時・エラーの時だけ出る。エラーの時は、低いブザーの音（自作）が 5 回鳴る。3 秒ほど待ってからディスクを出して入れ直すと、始めからやり直す。

## セーブ
- セーブの場所・ファイルの名前・書き込む時期は、エミュレーターとその設定で決まる（BIOS は決めない）。
- 確認した RetroArch 用のコアでは、セーブファイルのフォルダに、FCEUmm は `.srm`、Mesen は `.ips`、Nestopia は `.sav` が出来た。
- この 3 つのコアで試した 6 本のゲームでは、本物の BIOS を使った時と同じセーブファイルが出来て、元のディスクイメージは変わらなかった。RetroArch 本体で確認したのは、そのうち 1 本（リンクの冒険）。
- セーブした後は、エミュレーターを強制終了せずに、ふつうに終わる（終わる時にセーブファイルを書く物があるため）。

## 注意と制限
- エミュレーター用です（実機用ではありません）。
- 3 本のゲームで、メモリーの値を変えて一部の場面を飛ばしながら、エンディングまで確認しました。ふつうに遊んで最後まで行けるかは、確認していません。大事なディスクイメージとセーブデータは、先にコピーを取ってください。
- ゲームのディスクイメージは入っていません。
- 任天堂の公式の製品ではありません。

### 既知の不具合
どれも、ふつうに遊ぶ時の影響はほとんどありません。
- 起動の途中（ゲームが始まる前）に、ディスクを 60 分の 1 秒より短い間に抜いて入れ直すと、読み込みの始まりが本物と最大 37 フレーム（約 0.6 秒）ずれる事がある。もっと長く抜いた時のずれは、あっても 1 フレーム（約 0.02 秒）だった。どちらの時も、読み込みは始まる。2 フレーム以上抜いた場合を 4 本のゲームで試し、全部正しく読み込めた。
- ディスクが無い時の画面で、看板が降り始めるのが本物より約 17 フレーム（約 0.3 秒）遅い。
- ゲームが始まる時刻が、本物と 1〜2 サイクル（100 万分の 1 秒ほど）ずれる事がある。乱数を使うゲームでは、敵や牌などの配置が本物の BIOS の時と変わる事がある。

## 作り方
Python 3.10 以上が必要（組み立てを確認したのは、Windows の Python 3.13）。追加のパッケージ・本物の BIOS・ゲームは要らない。
ソースを展開し、`build.py` のあるフォルダで次のコマンドを動かすと、`out` フォルダに `disksys.rom` が出来る。

Windows（PowerShell）：
```powershell
.\build.cmd
```
Linux・macOS（動作は未確認）：
```sh
python3 build.py --output out/disksys.rom
```

## 確かめ方
- 持っているゲームをまとめて流し、本物の BIOS・前の版と比べる：`tools/regress.py`（本物の BIOS とゲームは入っていない）
- ゲームも本物の BIOS も要らないテスト：`tools/test_asm6502.py`・`test_difftest.py`・`test_fds_sim.py`・`test_tools.py`
- 道具の使い方と、作る時の決まり：`設計.md` の 10 章
- 起動を確かめたゲームの一覧：`互換性.md`

## フォルダ
| 場所 | 中身 |
|---|---|
| `src/` | BIOS のソース |
| `art/` | 起動の画面の絵と字の元、データを作る道具、見本を描く道具 |
| `tools/` | アセンブラー・シミュレーター・比べる道具とテスト |
| `regress/` | 版ごとの、全部のゲームの結果 |
| `設計.md`・`似ている処理.md` | 設計と、本物と同じ並びが残る処理の理由 |

## ライセンス
このプロジェクトで作ったコード・絵・フォント・文書は、MIT ライセンスです（`LICENSE`）。本物の BIOS・ゲーム・各社の商標は、このライセンスの対象ではありません。

## 初版の後の変更
公開リリースを初版とし、それより後に足した物だけをここに書きます。

### v1.1
ディスクの出し入れと、起動の前半の不具合を直しました。ゲームが呼び出す処理は v1.0 と同じです。
- MAME で、ゲームの始まりが 10 フレーム（約 0.17 秒）遅れていたのを直した。
- ディスクが無い時の画面が出る直前にディスクを入れると、読み込みが最大 18 フレーム（約 0.3 秒）遅れていたのを直した。
- 起動の途中でディスクを抜くと、起動の画面が一瞬見える事があったのを直した。
- ディスクを見つけた時の音の途中でディスクを抜くと、音が約 0.8 秒残っていたのを直した。

## English
A compatible BIOS (8 KB, 6502 assembly) for running Famicom Disk System games in emulators. It is used in place of the original `disksys.rom`.

The original BIOS was analyzed to write a specification of its behavior, and new code was written from that specification. The result was then compared with the original. The graphics and font are also original work. No code, logo or font data was copied from the original BIOS. For compatibility with games, some routine addresses and timings match the original, so some of the machine code is identical. Data defined by the disk format is also identical. See `似ている処理.md` (in Japanese) for details. Generative AI was used to create the code, graphics and documents.

**How to use**
1. Download `fds-compat-bios-v1.1.zip` from Releases and extract it. ("Source code" does not contain the built BIOS.)
2. If you already have a `disksys.rom`, back it up first. Then put the new `disksys.rom` in your emulator's BIOS folder (for RetroArch, the `system` folder).
3. Open your own disk image (such as `.fds`) in the emulator. Do not open `disksys.rom` itself.

**Messages on screen**
- 「ディスクカードを いれてください」: Please insert a disk card. Use the emulator's disk controls to insert disk 1, side A.
- 「Aめんを いれてください ERROR 07」: Please insert side A. A low buzzer (an original sound) plays five times on any error. Wait about 3 seconds, then eject the disk and insert the correct side.

**Notes**
- For emulators only; not intended for real hardware.
- 245 games were run in FCEUmm and Mesen with scripted input for about 50 to 100 seconds each. Three games were taken to the ending by changing memory values to skip some sections. Normal play from start to finish has not been verified, so please back up your disk images and save data.
- No games or original BIOS files are included. This project does not tell you where to get them. Please use games you own.
- Known issue: if you eject and reinsert the disk within 1/60 second during startup, loading may begin up to 37 frames (about 0.6 second) earlier or later than with the original BIOS. Loading still starts. (Gaps of two frames or longer were tested with four games, and all of them loaded correctly.)
- This is not an official Nintendo product.

The other documents are in Japanese.

**License**: The code, graphics, font and documents created for this project are released under the MIT License (see `LICENSE`). The license does not cover the original BIOS, games or third-party trademarks.
