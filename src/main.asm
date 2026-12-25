; ============================================================================
; main.asm ： ファミコン ディスクシステムの互換 BIOS（8KB、$E000〜$FFFF）
;
; 役割：各部分のファイルを、番地の小さい順に読み込む。ここには処理を書かない。
; 組み立て：python build.py --output 出力.rom（build.cmd も同じ）。
;
; 番地の決まりは 設計.md、機械が読む表は layout.py にある。
; ゲームは決まった番地を直接呼ぶので、各部分は .at で番地を固定する。前の処理が伸びて次の番地に
; 食い込むと、組み立てがエラーで止まる。入りきらない分は、部分ごとの「続きの窓」（*_ext.asm）へ置く。
; ファイルの名前の頭（disk_・file・vram_・input_・boot・screen）が、受け持つ部分を表す。
; ============================================================================

; 空きは 0 で埋める。$FF だと、$F73F が $FF かどうかで音を変えるゲーム（208 番）の動きが変わるため。
; ROM の前半を絵として丸ごと写すゲームでも、空きが何も無い絵になる。
        .gapfill $00

        .include "equates.inc"
        .include "screen_font.asm"      ; $E000〜$E148  文字の絵
        .include "disk_irq.asm"         ; $E149〜$E1F7  待ち時間・画面の入切・NMI・IRQ
        .include "file.asm"             ; $E1F8〜$E4F8  ファイルの処理
        .include "disk_low.asm"         ; $E4F9〜$E7BA  ディスクの低い段
        .include "vram_buf.asm"         ; $E7BB〜$E9B0  VRAM への書き込みと列
        .include "input_pad.asm"        ; $E9B1〜$EA83  乱数・スプライトの転送・コントローラー
        .include "vram_fill.asm"        ; $EA84〜$EB12  塗りつぶし・スクロール・表の飛び先
        .include "input_obj.asm"        ; $EB13〜$ED36  キーボード・タイル・スプライトの物
        .include "boot_data.asm"        ; $ED37〜$EE16  起動の処理の続きとデータ
        .include "disk_motor.asm"       ; $EE17〜$EE23  モーターを回す
        .include "boot.asm"             ; $EE24〜$F0FF  リセットからゲームへ渡すまで
        .include "screen.asm"           ; $F100〜$F7FF  起動の画面の処理
        .include "disk_ext.asm"         ; $F800〜$F8FF  ディスクの低い段の続きの窓
        .include "file_ext.asm"         ; $F900〜$F9FF  ファイルの処理の続きの窓
        .include "vram_ext.asm"         ; $FA00〜$FAFF  VRAM の処理の続きの窓
        .include "input_ext.asm"        ; $FB00〜$FBFF  コントローラー・タイルの続きの窓
        .include "screen_art.asm"       ; $FC00〜$FFF5  起動の画面の絵と言葉
        .include "screen_wait.asm"      ; （空いている所）  ディスクが無い時の画面
        .include "screen_wait_art.asm"  ; （空いている所）  その絵と曲のデータ
        .include "end.asm"              ; $FFF6〜$FFFF  版の印と CPU のベクター
