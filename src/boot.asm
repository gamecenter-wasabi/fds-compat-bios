; ============================================================================
; boot.asm ： リセットからゲームへ渡すまで（$EE24〜$F0FF、732 バイト）　［部分：boot］
;
; 役割：機器を決まった状態にし、ディスクを待ち、起動ファイルを読み、本物と同じ時刻・同じ状態でゲームへ渡す。
; 絵を出すのは部分 screen の仕事。ここからは、$F100 から並べた画面の入口だけを呼ぶ（逆に、待機画面からは BootAudio・BootTick・BootDiskCheck が呼ばれる）。
; 流れと時刻の表は、設計.md 7 章。続きとデータは boot_data.asm（$ED37〜）。
;
; 時間：リセットの再開（$0102＝$35）と、読み込みの前後・渡す瞬間は時間 A。ほかは時間 C（設計.md 5 章・7 章）。
; LoadFiles から戻って 92,505 サイクル後の VINTWait の前、最後の 2,300 サイクルは $2002 を読まない（設計.md 7.3）。
;
; 全体の流れ（この順に並べてある）：
;   Reset → BootCold（用意）→ BootFrame（起動の画面の周）→ BootLoad（片付けと読み込み）
;   → BootLicense（読み込みの後）→ BootLicFrame（許諾画面の周）→ BootFinal（渡す前の最後の周）→ BootHandoff（渡す）
;   エラーの時は BootError（音は ErrorSound）。絵 41 枚の写しは BootCopyTiles。
; ============================================================================

; ---- 時間を合わせる数（画面の処理を書き替えた時に直すのは、ここだけ） ----------------------
; 測り方：自分のラベルと公開の入口（VINTWait・NMI の入口・LoadFiles）を通った時刻を fds_sim.py で止めて読み、
; 本物の節目（読み込みの始まり・終わり・渡す時刻）は boot_compare.py の結果の JSON と比べた。

; SCREEN_INIT_TIME（ScreenInit の長さ）と LICENSE_INIT_TIME（LicenseInit の長さ）は、画面の処理と一緒に直すので screen.asm にある。
; 最初の VINTWait に入る時刻の狙い（冷たい起動の始まり BootCold から数える）。
; 本物は 6 回目の帰線が 1 周目になる。5 回目の帰線の印が消えるのが約 151,100、6 回目の帰線の NMI が約 178,585 サイクル後
; （11 番のディスクで測った）なので、その真ん中を狙う（設計.md 7.2 は 155,000〜172,000）。
; この真ん中あたりで、FCEUmm でも、測った条件で渡す時刻が本物に合う数を選んだ（3 で割った余りが効く。下の BOOT_PAD_* の説明）。
BOOT_PREP_TARGET = 163646
; 用意の段のうち、ScreenInit と最後の待ちのほかにかかるサイクル（BootCold の頭から、最初の VINTWait に入るまで。ディスクが有る時の測った値）
BOOT_PREP_FIXED = 42174

; 読み込みの前：最後の NMI の入口（$E18B）から JSR LoadFiles の始まりまで 1,156 サイクル（設計.md 7.1 の段 5）。
; 内訳：VINTWait の戻り 56 ＋ SetScroll 37 ＋ 待ち 1,063。
BOOT_LOAD_WAIT  = 1156 - 56 - 37

; $2800 の画面を埋める絵の番号（部分 screen の「何も無い絵」と組。art/動き.md 2.1）。読み込みの後に、許諾の文の有無も、この値で見分ける。
BOOT_BLANK_TILE = $6D
; 許諾の文が無い時のエラーの番号（本物と同じ番号）
ERR_NO_LICENSE  = $20

; 読み込みの後：LoadFiles から戻って 92,505 サイクル後に VINTWait に入る（設計.md 7.3）。
; BOOT_LIC_FIXED＝その間の、LicenseInit と待ちのほかのサイクル（戻った所の分岐 2 ＋ DisPFObj 24 ＋ 許諾の文の有無 30 ＋ 絵の写し ＋ JSR VINTWait の 6。測った値）
BOOT_LIC_FIXED  = 23699
; 渡す前：最後の NMI の入口から JMP ($DFFC) の頭まで 49,839 サイクル（設計.md 7.1 の段 7）。
; BOOT_GAME_FIXED＝その間の、待ちのほかのサイクル（BOOT_SLOW1・BOOT_SLOW2 が 0 でない時。測った値）
BOOT_GAME_FIXED = 38400

; NMI を受ける時刻の合わせ（どれも「足すサイクル」。0 は何も足さない）。
; なぜ要るか：
;   ・VINTWait は 3 サイクルの繰り返しで NMI を待つ。入る時刻を 3 で割った余りが違うと、NMI の入口が 1〜2 サイクルずれる。
;   ・SpriteDMA（部分 screen が ScreenVblank の中で呼ぶ）は、始まる時刻が偶数か奇数かで、長さが 513 か 514 に変わる。
;   だから、読み込みを始める時刻を本物と 1 サイクルも違えないためには、起動の画面の最後の数周で、
;   「NMI の入口から SpriteDMA までの長さの偶奇」と「SpriteDMA の後、次の VINTWait までの長さを 3 で割った余り」が
;   本物と同じでなければならない（もっと前の周のずれは、SpriteDMA が偶奇をそろえるたびに消えていく）。
;   本物の長さは見ていないので、boot_compare.py の読み込みの始まりの時刻が 245 本とも合う組を、総当たりで探して決めた。
; 部分 screen の処理（ScreenVblank・ScreenFrame）の長さを変えたら、VBL・FRAME・LOAD の 18 通りから選び直す。
; 今の値は、今の screen.asm と組み、30 本で 18 通りを試して 1 つだけ差 0 だった組。245 本 × 2 種類のドライブでも差 0。
;   ・FCEUmm では、転送のたびに偶奇がそろう事が無いらしく、最初の周からのずれが、ゲームへ渡す時刻まで残る。
;     このため BOOT_PREP_TARGET も 1 サイクル単位で効く。163,646 では 245 本の画面が本物と合い、1 か 2 足すと、渡す時刻が
;     数サイクルずれ、試した 13 本のうち 9 本の画面が新しく変わった（49 番の樽の転がり方など）。シミュレーターの比べ（boot_compare.py）には出ない。
;     画面の処理を変えたら、boot_compare.py の 245 本と、FCEUmm の 245 本の両方で確かめる。
; ScreenVblank から SpriteDMA を外すと、どの組でも全部は合わない（時刻をそろえる物が無いため）。
; ScreenFrame の長さを 3 で割った余りが周ごとに変わると、決まった数では合わせられない（最後の数周だけでも同じにする）。
BOOT_PAD_VBL    = 3             ; 起動の画面の周：NMI の後、ScreenVblank の前（0 か 3。SpriteDMA の始まる時刻の偶奇を替える）
BOOT_PAD_FRAME  = 0             ; 起動の画面の周：ScreenFrame の後（0・2・4。3 で割った余りが 0・2・1）
BOOT_PAD_LOAD   = 4             ; 読み込みの前の VINTWait の前（0・2・4）
; 許諾画面の周には SpriteDMA が無い（本物にも無い。呼ぶと、渡す時刻がずれる。設計.md 8.3）。
; LicenseFrame の長さを 3 で割った余りは、始めからディスクが有る時（許諾画面は 319 周。VINTWait は 320 回）は打ち消し合って、渡す時刻に出ない。
; 後からディスクを入れた時（311〜320 周のうち、319 でない時）にだけ出る。本物の余りは測れていないので、0 のままにしてある。
BOOT_PAD_GAME   = 0             ; 許諾画面の最初の周の VINTWait の前（0・2・4）
BOOT_PAD_LIC    = 0             ; 許諾画面の周：LicenseFrame の後（0・2・4）

; ---- この部分だけで使う名前 ------------------------------------------------------------------
BOOT_FONT_BUF   = $0400         ; 文字の絵 41 枚を反転した物の置き場（$0400〜$0547。本物も同じ所を使う）
BOOT_FONT_TILES = 41            ; 文字の絵の枚数（1 枚 8 バイト。$E001〜$E148）
BOOT_TILE       = $10           ; 絵 1 枚（16 バイト）の一時の置き場（$10〜$1F）。渡す時は、戻した最後の 1 枚が残る

; BOOT_PAD c：c サイクルだけ何もしない（c＝0 か 2〜13。1 サイクルの命令は無いので 1 は作れない）。
; 奇数なら 3 サイクルの命令（BIT。フラグの N・V・Z だけが変わる）を 1 つ、残りを 2 サイクルの NOP で埋める。
.macro BOOT_PAD c
        .if (\c) & 1
        BIT TMP0
        .endif
        .if ((\c) - 3 * ((\c) & 1)) >= 2
        NOP
        .endif
        .if ((\c) - 3 * ((\c) & 1)) >= 4
        NOP
        .endif
        .if ((\c) - 3 * ((\c) & 1)) >= 6
        NOP
        .endif
        .if ((\c) - 3 * ((\c) & 1)) >= 8
        NOP
        .endif
        .if ((\c) - 3 * ((\c) & 1)) >= 10
        NOP
        .endif
        .if ((\c) - 3 * ((\c) & 1)) >= 12
        NOP
        .endif
.endm

; BOOT_WAIT c：ちょうど c サイクル待つ（c は 1,884 以上。A・X・Y を壊す。$2002 は読まない）。
; c ＝ 1790×Q ＋ 8×M ＋ 7×N ＋ 30 になる Q・M・N を、組み立ての時に計算する（BootWait の説明）。
;   残り R（64〜1,853）を 8 で割った余りが、7×N の余りと同じになるように N（1〜8）を選ぶ：7N≡−N なので N＝8−（R の下 3 ビット）。
.macro BOOT_WAIT c
BW_Q\@ = ((\c) - 94) / 1790
BW_R\@ = (\c) - 30 - 1790 * BW_Q\@
BW_N\@ = 8 - (BW_R\@ & 7)
BW_M\@ = (BW_R\@ - 7 * BW_N\@) / 8
        LDX #BW_M\@                     ; 2
        LDA #BW_N\@                     ; 2
        LDY #BW_Q\@                     ; 2
        JSR BootWait
.endm

; BOOT_WAIT_SHORT c：ちょうど c サイクル待つ（c は 78〜2,000。A・X を壊す。Y は変えない）。c ＝ 8×M ＋ 7×N ＋ 14。
.macro BOOT_WAIT_SHORT c
BS_R\@ = (\c) - 14
BS_N\@ = 8 - (BS_R\@ & 7)
BS_M\@ = (BS_R\@ - 7 * BS_N\@) / 8
        LDX #BS_M\@                     ; 2
        LDA #BS_N\@                     ; 2
        JSR BootWaitFine
.endm

; Reset：電源・リセットボタン・ゲームからの JMP ($FFFC)／JMP $EE24 で始まる。戻らない。
; する事：
;   1. 画面と割り込みを止め、垂直帰線を 2 回待ち、機器とスタックを決まった値にする（89 サイクル、順番も合わせる）
;   2. $0102＝$35 で $0103＝$53 か $AC なら、ディスクを読まずにゲームへ渡す（$AC は $53 に書き替える）。
;      帰線を待つ繰り返しの最後の LDA $2002 の頭から、JMP ($DFFC) の頭まで、$53 で 155、$AC で 164 サイクル
;   3. それ以外は冷たい起動：起動の画面 → LoadFiles → 許諾画面の時間 → 渡す
; RAM は、ゼロページ（$00〜$FF）・$0100〜$0103・スタック（$01F0 くらいまで）・$0200〜$032E・$0400〜$0547 のほかに書かない
;   （電源を入れた時の値を種に使うゲームのため）。
;
; 書き方が決まる理由（本物と同じ並びになる。設計.md 5.2.1）：
;   ・書く順番と値は仕様（boot.md 5.1）。リセットの再開は時間 A なので、機器へ書く時刻も合わせる。
;   ・帰線の後の 17 か所（$4023 は 2 回書く）を、合わせて 89 サイクルで書く。0 を書く 7 か所は 1 命令（4 か 3 サイクル）、ほかは「値を入れる 2 ＋書く 4」が
;     いちばん短く、それを全部足すとちょうど 89 になる。余りが 0 なので、表を回す形（1 か所に 13 サイクル以上）は入らない。
;   ・リセットの再開では Y を変えずに渡す決まりなので、使えるのは A と X だけ。帰線を 2 回数えた X が 0 で残るので、0 は X で書く。
;     スタックを $FF にする TXS のために X を $FF にし、そのまま X＝$FF で渡す（仕様の値）。
;   ・印を調べる所も、155／164 から、帰線の待ちの最後の 10 と、89 と、SetScroll の 37 と、CLI の 2 を引いた残り（17／26）が、読む・比べる・分かれるの
;     いちばん短い並びとちょうど同じ。渡す時に C＝1 になるのは、最後の比べが「等しい」で終わるため。
;   ・組んで測った別の書き方（boot_compare.py のリセットの場面、20 本 × 2 種類のドライブ × 2 場面＝80 回）：
;       0 を A で書く（LDA #0 を 3 回足す）：6 バイト長く、80 回とも渡す時刻が 6 サイクル遅れる。
;       帰線の待ちを、数えずに BIT の待ち 2 つにする（X を 0 にする命令を足す）：2 バイト長く、76 回が 2 サイクル早まり、
;       4 回は 2 回目の帰線を取り逃がして 1 フレームずれる（1 回目と 2 回目の読む間隔が 11 から 6 サイクルに変わるため）。
;     表を回す形は、書く先の番地が続いていないので Y で番地を引く事になり、Y を変えない決まりに反する。
;   ・帰線を待つ前の 2 か所（$2000・$2001）は、書く時刻が本物と 2〜3 サイクル違う（difftest.py の参考の項目）。
;     仕様書の順（割り込みと 10 進を止めてから書く）に従った。帰線を 2 回待つ前なので、後ろの時刻には出ない。
        .at $EE24
Reset:
        SEI                             ; 割り込みを止める
        CLD                             ; 10 進の計算を止める
        LDA #$10                        ; 背景の絵は $1000、NMI は止める、番地の進みは 1
        STA PPUCTRL
        STA CTRL_COPY
        LDA #$06                        ; 画面を消す（左端の 8 点を隠さない設定だけ残す）
        STA PPUMASK
        STA MASK_COPY
        LDX #2                          ; 垂直帰線の印を 2 回待つ（電源を入れた直後は PPU がまだ書き込みを受けないため）
.vbl:   LDA PPUSTATUS                   ; 4。ビット 7＝帰線の印。読むと消える
        BPL .vbl                        ; 2（待つ間は 3）
        DEX                             ; 2
        BNE .vbl                        ; 2。ここから 89 サイクルで下の 17 か所を書く
        STX TIMER_CTRL                  ; 4。タイマーの割り込みを止める
        STX FDS_ENABLE                  ; 4。ディスクと音の回路をいったん切る
        LDA #$83                        ; 2
        STA FDS_ENABLE                  ; 4。入れ直す
        STX SCROLL_X                    ; 3
        STX SCROLL_Y                    ; 3
        STX JOY_COPY                    ; 3
        STX JOY1                        ; 4
        LDA #$2E                        ; 2。モーターを止める・読む向き・画面の並びは水平
        STA FDSCTRL_COPY                ; 3
        STA FDS_CTRL                    ; 4
        LDA #$FF                        ; 2
        STA EXTOUT_COPY                 ; 3
        STA FDS_EXTOUT                  ; 4
        STX DMC_FREQ                    ; 4
        LDA #$C0                        ; 2。音のフレームの割り込みを出さない
        STA APU_FRAME                   ; 4
        LDA #$0F                        ; 2。音の 4 つの回路を入れる
        STA APU_STATUS                  ; 4
        LDA #$80                        ; 2。ディスクシステムの音：音量 0
        STA FDS_VOLUME                  ; 4
        LDA #$E8                        ; 2。ディスクシステムの音：音量の変わる速さ
        STA FDS_ENVSPEED                ; 4
        LDX #$FF                        ; 2
        TXS                             ; 2。スタックを $01FF から使う
        LDA #$C0                        ; 2。NMI の行き先＝ゲームの 3 つ目（$DFFA）
        STA NMI_MODE                    ; 4
        LDA #$80                        ; 2。IRQ の行き先＝消して待つ
        STA IRQ_MODE                    ; 4。ここまでで 89
        LDA RESET_FLAG                  ; 4。$35 なら、前に起動が済んでいる
        CMP #$35                        ; 2
        BNE BootCold                    ; 2。違えば、ディスクから読み直す
        LDA RESET_KIND                  ; 4
        CMP #$53                        ; 2。リセットボタンでの再開
        BEQ BootHandoff                 ; 3（$53 の時）
        CMP #$AC                        ; 2。電源を入れて最初の起動の後の、1 回目のリセット
        BNE BootCold                    ; 2。どちらでもなければ、ディスクから読み直す
        LDA #$53                        ; 2。次からは「再開」として扱う
        STA RESET_KIND                  ; 4

; BootHandoff：ゲームへ渡す。来る所：上のリセットの再開（X＝$FF、C＝1）と、BootFinal（X＝0、Y＝$FF、C＝0）。
; スクロールと $2000 を控えの値に合わせ（A＝$10 になる）、割り込みを許して、ゲームの始まりへ飛ぶ。
BootHandoff:
        JSR SetScroll                   ; 37。$2002 を読む → $2005 に 2 回 → $2000
        CLI                             ; 2
        JMP (GAME_RESET)

; BootCold：冷たい起動の用意（設計.md 7.2）。来る所：Reset（印が無い時）。X＝$FF で来る。
; 終わりに時刻を合わせ、6 回目の垂直帰線が、起動の画面の 1 周目になるようにする。
BootCold:
        LDA #0
        LDX #$F8                        ; $F8 から $01 まで。$00 と $F9〜$FF（機器の値の控え）は残す
.zero:  STA $00,X
        DEX
        BNE .zero
        JSR BootVbufReset               ; VRAM の書き込みの列を空にする（X は 0 のまま）
        LDA #$9F                        ; 乱数の列の始めの 2 バイト（$9F・$E6）と、10 フレームに 1 減る数 2 つ（$4A・$30）。
        STA BOOT_RANDOM                 ; どれも本物と同じ値で始め、同じ回数だけ進めるので、渡す時に本物と同じ値が残る（設計.md 7.5）
        LDA #$E6
        STA BOOT_RANDOM + 1
        LDA #$4A
        STA BOOT_SLOW1
        LDA #$30
        STA BOOT_SLOW2
        LDA #BOOT_FRAMES                ; 残りの周の数＝52
        STA BOOT_LEFT
        ; 文字の絵 41 枚（328 バイト）を、白黒を反転して RAM に作る。X は 0 から 255 まで。
        ; 1 回に 2 か所（頭からと、72 バイト後ろから）を作るので、256 回で 0〜327 の全部が埋まる（72〜255 は 2 度書く）。
.font:  LDA Font,X
        EOR #$FF
        STA BOOT_FONT_BUF,X
        LDA Font + 72,X
        EOR #$FF
        STA BOOT_FONT_BUF + 72,X
        INX
        BNE .font
        ; PPU の $1000〜$128F へ送る。A＝$09：下位の上 4 ビット 0、種類 2（面 0 は決まった値、面 1 がデータ）、埋めるビット 1。
        ; つまり面 0 は全部 1、面 1 は反転した字：下地が色 3、字が色 1 になる。
        LDA #$09
        LDY #$10
        LDX #BOOT_FONT_TILES
        JSR LoadTileset
        .dw BOOT_FONT_BUF
        LDA #$28                        ; $2800 の画面を $6D（起動の画面の「何も無い絵」の番号）で埋める
        LDX #BOOT_BLANK_TILE                        ; この値は部分 screen の絵の番号と組になっている（art/動き.md 2.1）。変えない
        LDY #$AA                        ; 属性は $AA。本物が読み込みの間に残している値（boot_compare.py の 4 本で測った）。
        JSR VramFill                    ; 読み込みの途中で始まるゲーム（道 B）には、この画面がそのまま見える
        LDA #$20                        ; $2000 の画面を $24（文字の絵の空白）で埋める。属性は 0
        LDX #$24
        LDY #0
        JSR VramFill
        JSR BootAudio                   ; 音のレジスターを、始めの値にする
        JSR ScreenInit                  ; 起動の画面の絵を作る（部分 screen）
        ; 時刻を合わせる待ち。自作の用意は本物より速いので、待たないと 1 周目が早く来る。
        ; ScreenInit の長さが変わっても（SCREEN_INIT_TIME を直せば）、最初の VINTWait に入る時刻はいつも同じになる
        BOOT_WAIT BOOT_PREP_TARGET - BOOT_PREP_FIXED - SCREEN_INIT_TIME
        JSR BootDiskCheck               ; 24。ディスクが有るか（1 周目の ScreenFrame も、この結果を見る）。用意の段の終わりで調べるのは、
                                        ;   用意の途中で抜かれた時に、起動の画面を 1 フレーム見せてしまわないため
        BEQ BootFrame                   ; 3
        JSR VINTWait                    ; ディスクが無い：起動の画面を 1 度も見せずに、すぐ待機画面へ移る。下の周の、画面を出す所を
        JMP BootFrame.tick              ;   飛ばして入り、数えと乱数だけを同じように進める（飛ばさないと、起動の画面が 1 フレーム見える）

; BootAudio：音のレジスターを、表の後ろから順に書く（順番の理由は、表のある boot_data.asm）。
; 呼ばれる所：BootCold（用意の段）と、WaitScene（screen_wait.asm。曲を止める時）　壊す物：A・X・Y　時間：JSR を入れて 258（表がページをまたぐ分を含む。用意の段の長さに入っているので、変わったら測り直す）
        .segment BootAudioSeg
BootAudio:
        LDX #BOOT_AUDIO_LAST
.next:  LDY BootAudioReg,X
        LDA BootAudioVal,X
        STA SQ1_VOL,Y
        DEX
        BPL .next
        RTS
        .endsegment

; BootFrame：起動の画面の 1 周（1 フレーム）。ディスクが有る周が 52 回続いたら終わる（設計.md 7.2。待機画面から戻った時は、作り直しに使った 4 周も数に入る）。
; BOOT_LEFT は BootTick が毎周 1 減らし、ディスクが無い周は BootDiskCheck が 52 に戻す。
BootFrame:
        JSR VINTWait                    ; 次の垂直帰線まで待つ
        BOOT_PAD BOOT_PAD_VBL           ; 時刻の合わせ：SpriteDMA の始まる時刻の偶奇（頭の BOOT_PAD_* の説明）
        JSR ScreenVblank                ; 帰線の間の書き込み（部分 screen。SpriteDMA を含む）
        JSR SetScroll                   ; スクロールと $2000 を元に戻す
        JSR EnPFObj                     ; 背景とスプライトを出す
.tick:  JSR BootTick                    ; フレームの数えを進める
        LDX #BOOT_RANDOM                ; 乱数の列（$60〜$7F の 32 バイト）を 1 回進める
        LDY #$20
        JSR Random
        JSR ScreenFrame                 ; 次のフレームの絵の計算（部分 screen。1 つ前の周の DISK_ABSENT を見る）
        BOOT_PAD BOOT_PAD_FRAME         ; 時刻の合わせ：次の VINTWait に入る時刻を 3 で割った余り
        JSR BootDiskCheck
        LDA BOOT_LEFT
        BNE BootFrame                   ; 残りが 0 になるまで繰り返す

; BootLoad：起動の画面を片付けて、起動ファイルを読む（設計.md 7.2 の終わり）。
; 片付けは VINTWait の前にする（MemFill だけで 2,860 サイクルかかり、NMI から 1,156 の中に入らないため）。
BootLoad:
        JSR DisObj                      ; スプライトだけ消す。背景は出したまま（$FE＝$0E）
        LDA #$F4                        ; スプライトの表の下書き（$0200〜$02FF）を、全部「画面の外」にする
        LDX #>OAM_BUF                   ; 最初のページ
        LDY #>OAM_BUF                   ; 最後のページ（1 ページだけ）
        JSR MemFill
        JSR BootVbufReset               ; VRAM の書き込みの列を空にする
        LDA #0                          ; $10〜$1F を 0 にする（設計.md 7.5。部分 screen が計算に使っていても、ここで消える）
        LDX #16
.tile:  STA BOOT_TILE - 1,X             ; X＝16〜1 で $1F〜$10
        DEX
        BNE .tile
        LDY #BOOT_ZP_LOAD               ; ゼロページを、本物が LoadFiles を呼ぶ時の値にする
        JSR BootZpFill                  ; （読み込みの途中で始まるゲームには、この値がそのまま見える。設計.md 7.5・7.7）
        BOOT_PAD BOOT_PAD_LOAD          ; 時刻の合わせ：読み込みの前の NMI を受ける時刻
        JSR VINTWait                    ; 52 周の次の NMI。ここから 1,156 サイクル後に読み込みを始める
        JSR SetScroll                   ; 37。読み込みの間に出ている背景の位置を、元（0, 0）に合わせる
        BOOT_WAIT_SHORT BOOT_LOAD_WAIT
        ; この瞬間：$2000＝$FF＝$10、$2001＝$FE＝$0E、$FC＝$FD＝0、$0100＝$C0（設計.md 7.2）
        JSR LoadFiles                   ; 起動ファイルを全部読む。引数は 2 つとも BootDiskId（ディスク ID と、番号の表）
        .dw BootDiskId
        .dw BootDiskId
        BNE BootError                   ; 2。A が 0 でなければエラー

; BootLicense：読み込みの後（設計.md 7.3）。LoadFiles から戻った時を 0 として、92,505 サイクル後に VINTWait に入る。
; 本物はこの間に許諾の文を比べる。自作は文を持たないので、「文が読み込まれたか」だけを見る（下の 30 サイクル）。
; 見る理由：B 面の見出しが「面 0」になっているディスク（手持ちの 10 本）は、B 面を入れて起動しても LoadFiles が成功で戻る。
;   プログラムは読み込まれていないので、そのまま渡すと暴走する。本物はここでエラー $20 を出し、A 面に入れ替えれば起動できる。
; 見分け方：起動の画面が $2800 に置いた $6D が、頭にそのまま残っていれば、ディスクは文を書いていない。
; その後は、ゲームの絵を残して、自作の絵（部分 screen）を出す用意をする。
BootLicense:
        JSR DisPFObj                    ; 24。画面を消す（VRAM へ読むファイルが無かった時は、背景が出たままで戻る）
        BIT PPUSTATUS                   ; 4。$2006 の「1 回目・2 回目」を 1 回目に戻す（92,505 の待ちよりずっと前なので、読んでよい）
        LDX #$28                        ; 2。番地 $2800（許諾の文の頭）
        STX PPUADDR                     ; 4
        LDX #0                          ; 2
        STX PPUADDR                     ; 4
        LDA PPUDATA                     ; 4。番地を入れた後の最初の読みは、前の値が出るので捨てる
        LDA PPUDATA                     ; 4
        LDX #ERR_NO_LICENSE             ; 2。BootError に渡す番号（X で渡す。下で文が有れば使わない）
        CMP #BOOT_BLANK_TILE            ; 2
        BEQ BootError                   ; 2。文が無い（埋めた値のまま）
        LDY #BOOT_COPY_SAVE             ; 2。ゲームが読み込んだ絵 41 枚（$1000〜$128F）を、$2930〜$2BBF へ写して残す
        JSR BootCopyTiles
        JSR LicenseInit                 ; 許諾画面の時間に出す絵を作る（部分 screen。長さは LICENSE_INIT_TIME）
        ; 残りを待つ。待ちは必ず LicenseInit の後ろ：VINTWait の前の 2,300 サイクルに $2002 を読むと、
        ; 帰線の中で入るディスク（37 本）で印が消え、渡すのが 1 フレーム遅れる。BootWait は $2002 を読まない。
        BOOT_WAIT 92505 - BOOT_LIC_FIXED - LICENSE_INIT_TIME
        JSR VINTWait                    ; 6。ここで入る（差 0）
        JSR VramStructWrite             ; $2800 の画面の属性と、許諾の文の次の 1 段を書く（本物と同じ値が残るように）
        .dw BootLicAttr
        LDA #$20                        ; 許諾画面の残り。10 フレームに 1 減り、0 になる周で渡す
        STA LICENSE_LEFT
        BOOT_PAD BOOT_PAD_GAME          ; 時刻の合わせ：許諾画面の周の NMI を受ける時刻

; BootLicFrame：許諾画面の 1 周（1 フレーム）。周の数は、起動の画面の周の数で決まる 311〜320（設計.md 7.3）。
BootLicFrame:
        JSR VINTWait
        LDA BOOT_TICK                   ; 3。最後の周かどうかを、数える前に調べる：
        BNE .show                       ; 2。10 回の数えが 0 で、残りが 1 なら、この周の数えで残りが 0 になる
        LDX LICENSE_LEFT                ; 3
        DEX                             ; 2
        BNE .show                       ; 2
        JMP BootFinal                   ; 3。最後の周（BEQ でも届くが、2 サイクル短くなり、BOOT_GAME_FIXED を測り直す事になる）
.show:  JSR LicenseVblank               ; 帰線の間の書き込み（部分 screen）
        JSR SetScroll
        JSR EnPF                        ; 背景だけを出す（スプライトは出さない）
        JSR BootTick
        JSR LicenseFrame                ; 次のフレームの絵の計算（部分 screen）
        BOOT_PAD BOOT_PAD_LIC           ; 時刻の合わせ：許諾画面の 1 周の長さを 3 で割った余り
        JMP BootLicFrame

; BootError：読み込みのエラー（設計.md 7.6）。来る所：BootLoad、BootLicense（$20）。受け取る物：X＝エラーの番号。
; エラーの画面を決まったフレームだけ動かし、その後はディスクが抜かれるまで待って、始めからやり直す。ボタンでは抜けない。
BootError:
        JSR DisPFObj                    ; 画面を消す（ErrorInit は、消えた画面に絵を置く。X は変わらない）
        TXA                             ; エラーの番号
        JSR ErrorInit                   ; エラーの絵・言葉・番号を置く（部分 screen）
        LDA #0                          ; 音の数えを始めに戻す
        STA ERROR_BEAT
        NOP                             ; 時間の合わせ（ErrorSound の説明）
        LDA #$10                        ; エラーの画面の残り。10 フレームに 1 減る
        STA ERROR_LEFT
.frame: JSR VINTWait
        JSR SetScroll
        JSR EnPF
        JSR ErrorSound                  ; エラーの音（ブザーを 5 回）
        JSR BootTick
        LDA ERROR_LEFT
        BNE .frame
.eject: LDA FDS_DRIVE                   ; ビット 0 が 1 になる（ディスクを抜く）まで、フレームを待たずに見張る
        LSR A
        BCC .eject
        JMP Reset

; BootDiskId：起動の読み込みで LoadFiles に渡す 10 バイト。ディスク ID と、ファイルの番号の表の両方に使う。
; $FF＝何でもよい。7 番目＝面 0（A 面）、8 番目＝ディスクの番号 0。番号の表としては、先頭が $FF なので「起動ファイルを全部」になる。
        .at $EFF5
BootDiskId:
        .db $FF, $FF, $FF, $FF, $FF, $FF, 0, 0, $FF, $FF

; BootFinal：ゲームへ渡す前の最後の周（設計.md 7.3）。来る所：BootLicFrame（最後の周の NMI の後）。
; 画面を消し、VRAM と RAM を本物が残す状態にして、最後の NMI の入口から 49,839 サイクル後に JMP ($DFFC) に着く。
; この中の長さは、BOOT_SLOW1・BOOT_SLOW2 が 0 の時だけ 5 サイクルずつ短くなる（BootTick の中。本物も同じ）。
BootFinal:
        JSR DisPFObj                    ; 1. 背景を消す（$2001＝$06）
        JSR VramStructWrite             ; 2. 色の最初の 8 個
        .dw BootPalette
        LDA #$20                        ; 3. $2000 の画面を $24、属性を 0 で埋め直す
        LDX #$24
        LDY #0
        JSR VramFill
        LDY #BOOT_COPY_BACK             ; 4. 残しておいた絵 41 枚を $1000〜$128F へ戻す。PPU へ書くのは、これが最後
        JSR BootCopyTiles               ;    （PPU の番地が、本物と同じ $1290 で終わる）
        LDY #BOOT_ZP_GAME               ; 5. ゼロページを、本物が残す値にする
        JSR BootZpFill
        JSR BootTick                    ;    最後の数え（BOOT_TICK が 9 になる。LICENSE_LEFT は、すぐ上の BootZpFill で 0 になっている）
        LDX #13                         ; 6. $00〜$0D
.low:   LDA BootZpLow,X
        STA $00,X
        DEX
        BPL .low
        LDA #$35                        ;    次のリセットは、ディスクを読まずにゲームへ戻る
        STA RESET_FLAG
        LDA #$AC                        ;    「電源を入れて最初の起動」の印
        STA RESET_KIND
        BOOT_WAIT 49839 - BOOT_GAME_FIXED       ; 7. 時刻を合わせる（A＝X＝Y＝0 で戻る）
        DEY                             ; 2。Y＝$FF（渡す時の値。設計.md 7.4）
        CLC                             ; 2。C＝0
        JMP BootHandoff                 ; 3

; BootCopyTiles：PPU の中で、絵 41 枚（656 バイト）を写す。1 枚（16 バイト）ずつ、RAM の $10〜$1F を通す。
; 呼ばれる所：BootLicense（$1000 → $2930）と BootFinal（$2930 → $1000）。画面を消している間に呼ぶ。
; 受け取る物：Y＝BootCopyTab の、使う組の最後の位置（BOOT_COPY_SAVE か BOOT_COPY_BACK）。$2000 の番地の進みは 1 である事。
; 返す物：$10〜$1F＝最後の 1 枚。PPU の番地＝書いた最後の次。壊す物：A・X・Y、$00〜$04。
; 時間：いつも同じ（中身では変わらない）。JSR を入れた長さは BOOT_LIC_FIXED・BOOT_GAME_FIXED に入っている。
; RAM を 16 バイトしか使わないのは、読み込みの後は $0200〜$07FF に触れないため（ゲームのデータが入っている。設計.md 7.4）。
BootCopyTiles:
        LDX #3                          ; 番地 4 バイトを $00〜$03 へ（$00/$01＝読む側、$02/$03＝書く側）
.ptr:   LDA BootCopyTab,Y
        STA TMP0,X
        DEY
        DEX
        BPL .ptr
        LDA #BOOT_FONT_TILES            ; 残りの枚数
        STA TMP4
        BIT PPUSTATUS                   ; $2006 の「1 回目・2 回目」を 1 回目に戻す（92,505 の待ちよりずっと前なので、読んでよい）
.tile:  LDX #0                          ; 読む側の番地を PPU に入れる
        JSR .addr
        LDA PPUDATA                     ; 番地を入れた後の最初の読みは、前の値が出るので捨てる
.read:  LDA PPUDATA
        STA BOOT_TILE,X
        INX
        CPX #16
        BNE .read
        LDX #2                          ; 書く側の番地を PPU に入れる
        JSR .addr
        LDX #0
.write: LDA BOOT_TILE,X
        STA PPUDATA
        INX
        CPX #16
        BNE .write
        DEC TMP4
        BNE .tile                       ; 41 枚写すまで
        RTS
; .addr：$00＋X（下位）・$01＋X（上位）の番地を PPU に入れ、番地を 16（絵 1 枚）進める。X は変えない。
.addr:  LDA TMP1,X
        STA PPUADDR
        LDA TMP0,X
        STA PPUADDR
        CLC
        ADC #16
        STA TMP0,X
        BCC .done
        INC TMP1,X                      ; 下位があふれた時だけ、上位を進める
.done:  RTS

; ErrorSound：エラーの音。低いブザー（約 0.3 秒）を 32 フレームおきに 5 回鳴らす。自作の音（設計.md 7.6）。
; 呼ばれる所：BootError の 1 周ごとに 1 回。受け取る物：ERROR_BEAT（この中で 1 進める）。壊す物：A・X・Y。
; 流れ：32 フレームの頭で、少しだけ高さの違う矩形波を 2 つ鳴らし始める（差の分だけ音が震えて、ブザーに聞こえる）。
;   17・18 フレーム目で音量を下げ、19 フレーム目で消す。ほかのフレームは何も書かない（音は鳴り続けるか、消えたまま）。
; 画面の周は 151〜160 回なので、6 回目は始まらない。5 回目は 147 周目に消えるので、周を抜けた後に音が残る事も無い。
; 時間：音を書かない周は、JSR を入れて 36 サイクル。.done の NOP と、BootError の NOP は、足した長さの合計を、
;   VINTWait の待ちの 1 周（3 サイクル）と .eject の見張りの 1 周（9 サイクル）で割り切れるようにする物。
;   合わせないと、ディスクを抜いたのに気付く時刻が数サイクルずれ、やり直した後にゲームへ渡るのが 1 フレーム前後する事がある（boot_compare.py で見つけた）。
ERR_BEEP_EVERY  = 32            ; 鳴らす間隔（フレーム）。2 の累乗にする（AND で余りを取るため）
ERR_BEEP_HOLD   = 16            ; 同じ音量で鳴らす長さ（フレーム）
ErrorSound:
        LDA ERROR_BEAT
        INC ERROR_BEAT
        AND #ERR_BEEP_EVERY-1           ; 今の 1 回の中で何フレーム目か（0 から）
        BNE .tail
        LDX #ErrBeepVal-ErrBeepReg-1    ; 頭のフレーム：表の 6 個を後ろから書いて、鳴らし始める
.reg:   LDY ErrBeepReg,X
        LDA ErrBeepVal,X
        STA SQ1_VOL,Y
        DEX
        BPL .reg
        RTS
.tail:  SEC
        SBC #ERR_BEEP_HOLD
        CMP #ErrBeepEnd2-ErrBeepEnd1    ; 0〜2（17〜19 フレーム目）だけ表を読む。2〜16 フレーム目は引いた結果が $F1〜$FF、20 フレーム目からは 3 以上なので外れる
        BCS .done
        TAX
        LDA ErrBeepEnd1,X
        STA SQ1_VOL
        LDA ErrBeepEnd2,X
        STA SQ2_VOL
.done:  NOP                             ; 時間の合わせ（上の説明）
        RTS

; 鳴らし始めに書くレジスター（$4000 からの番号）と値。後ろから書くので、$4000・$4004 → 音の高さの下位 → 上位の順になる。
; 高さ：1,789,773 ÷ 16 ÷（値＋1）Hz。矩形波 1 は $3BF＝116.5 Hz、矩形波 2 は $38D＝122.9 Hz（1.055 倍）。
; $4000＝幅 12.5%・音量 11、$4004＝幅 25%・音量 10。どちらも長さの数えを止めて、音量を決まった値にする（$30）。
; 高さを自動で変える機能（$4001・$4005）は、用意の段で書いた $7F のまま（切ってある）。
ErrBeepReg:
        .db 7, 3, 6, 2, 4, 0
ErrBeepVal:
        .db $0B, $0B, $8D, $BF, $7A, $3B
; 終わりの 3 フレームの $4000・$4004 の値（音量 7・3・0 と、6・2・0。急に切るとプツッと鳴るので、2 段で下げる）
ErrBeepEnd1:
        .db $37, $33, $30
ErrBeepEnd2:
        .db $76, $72, $70
