; ============================================================================
; screen.asm ： 起動の画面の処理（$F100〜$F7FF、1,792 バイト）　［部分：screen］
;
; 役割：起動の間の絵を作り、動かす。ふだんは絵だけ。字は、ディスクが無い時とエラーの時だけ出す。
; 呼ぶのは部分 boot だけ。入口は 3 バイトおきに並べた JMP で、本体は後ろに置く。
; 見た目と動きの決まりは art/動き.md、使ってよい VRAM と RAM・長さの上限は 設計.md 8 章。
; 絵・四角の並べ方・色・仮名・言葉のデータは screen_art.asm、文字の絵は screen_font.asm にある。ここには処理だけを置く。
;
; 守る事：
;   ・許諾画面の 3 つ（License〜）は $0200〜$07FF に触らない（読み込んだゲームのデータが入っている事がある）。
;   ・VINTWait を呼ばない（フレームの数は部分 boot が数える）。割り込みの設定（$0100・$0101）も変えない。
;     例外は ErrorInit の最後の 1 回だけ（色を帰線の間に書くため。エラーの画面のフレームは、ErrorInit が戻ってから数え始める。
;     VINTWait は $0100 を元に戻して返る）と、ディスクが無い時の画面（screen_wait.asm。過ぎたフレームは自分で数える）。
;   ・色（$3F00〜）は、帰線の間にだけ書く。画面を消している間に PPU の番地が色を指していると、地の色の代わりにその色が出る
;     （本物の PPU の癖。Mesen はこれをまねるので、見える線の間に色を書くと、書いている間だけ短い線が 1 フレーム見える）。
;       ScreenInit   … 最後に書く。リセットの帰線待ちから数えた時刻がいつも同じなので、待ちの長さで帰線の中に合わせてある。
;       LicenseInit  … 書かない。LicenseVblank が毎周、16 個とも書く（1 周目は、画面を出す前に呼ばれる）。
;       ErrorInit    … 最後に、次の帰線を待ってから書く（ErrorColors）。
;   ・使う RAM は $20〜$2F と、起動の画面だけ $0200〜$02FF（許諾画面の時間は $20・$21 と作業用の $27〜$2F だけ）。VRAM の書き込みの列（$0302〜）は使わず、$2007 へ直に書く。
;     $60〜$7F の乱数は使わない（ディスクが無い時の画面だけは読み、過ぎたフレームの分だけ Random も呼ぶ）。LicenseInit と ErrorInit は、使う変数を全部入れ直す（前の画面の値は残っていない）。
;   ・どの処理も、戻る時に $FF のビット 2 は 0、$2000 の番地の進みは 1（VramFill と VramStructWrite がそうして戻る）。
;     $FF のほかのビット・$FC・$FD・$FE は書かない（スクロールと画面の入切は部分 boot がする）。
;     例外は、ディスクが無い時の画面（screen_wait.asm）だけ。自分のループの中で全部を扱い、起動の画面を作り直し、画面を消した状態で返る。RAM も $10〜$1E・$30〜$5F と、毎フレームの数えを足して使う。
;   ・$F73F を $FF にしない（208 番のゲームが、この番地の値で音を変える）。アセンブラーが自由な区画を置く所なので、組み立てるたびに値を見る。
;
; 時間：注釈の数は CPU のサイクル。「長さ」は JSR と RTS を入れた数で、シミュレーター（tools/fds_sim.py）で測った。
;   読み込みを始める時刻と、ゲームへ渡す時刻を本物と 1 サイクルも違えないために、長さに決まりがある
;   （VINTWait は 3 サイクルの繰り返しで NMI を待ち、SpriteDMA は始まる時刻の偶奇で長さが変わるため。boot.asm の BOOT_PAD_* の説明）：
;     ScreenVblank  カードが入り切った後の周は、入ってから SpriteDMA までの長さをいつも同じにする。
;     ScreenFrame   カードが入り切った後の周は、長さを 3 で割った余りをいつも同じにする。
;     LicenseVblank・LicenseFrame  いつも同じ長さにする。
;   長さを変えたら、boot.asm の BOOT_PAD_* を選び直す。
; ============================================================================

; ---- 作業用の RAM ------------------------------------------------------------
POS             = $20           ; カードを上へ送った点の数。72・74…102、120（入り切った）
LICT            = $20           ; 許諾画面のフレームの数え（POS と同じ番地。同時には使わない）
LED_COLOR       = $21           ; 次の帰線で $3F03 に書く LED の色
CARD_HIDDEN     = $22           ; 1＝カードの色を地の色にして隠す（入り切った後）
LED_TIME        = $23           ; 入り切ってからのフレームの数え（点滅の時計）
SPLIT_FROM      = $25           ; 切り替えた線から下に出す、$2000 の画面の線の番号
SPLIT_ADDR      = $26           ; 同じ物を PPU の番地（下位 8 ビット）にした値
SRC             = $27           ; $27/$28：読むデータのページ。$27 はいつも 0 で、下位は Y が持つ（SetSrc）
DST             = $29           ; $29/$2A：書く先の PPU の番地
TILE_BASE       = $2B           ; 絵の番号の始まり（ART_BASE_… のどれか）
COUNT           = $2C           ; 数え（四角の残りの段・残りの字）
TILE_STEP       = $2D           ; 1 升ごとに足す数（四角）
RECT_WIDTH      = $2E           ; 四角の横の升−1
RECT_TILE       = $2F           ; 四角の左端の絵の番号
WORD_LINE       = $2B           ; 言葉の行の、画面の縦の位置（点）。言葉を置く間は四角を使わないので、番地を使い回す
WORD_COL        = $2C           ; 次の字の桁
CHAR_LINE       = $2D           ; 今の字の縦の位置（印は 8 点上）
CHAR_COL        = $2E           ; 今の字の桁
CHAR_CODE       = $2F           ; 今の字（ビット 7＝この行の最後）
GLYPH_BACK      = $5F           ; SendKana が色のビット 0 の面に書く値。ふだんは 0（部分 boot が 0 にする）。看板の画面だけ $FF
ERR_CODE        = $25           ; エラーの番号（エラーの画面では線の切り替えをしないので、番地を使い回す）

; ---- 決まった値（art/動き.md） -----------------------------------------------
SLOT_LINE       = 40            ; 差し込み口のすぐ下の線。ここより上は動かさない
CARD_START      = 72            ; 始めの POS。カードの上の 8 段は装置の中にあり、画面の段 14（線 112）に置いた続きが差し込み口の線 40 に見える（112−40）
CARD_STEP       = 2             ; 差し込む速さ（1 フレームに 2 点）
CARD_LAST       = CARD_START+16*CARD_STEP       ; 104。ここまで来たら入り切った事にする。これより先はカードの下の端（線 160−POS）が装置の下の端（線 56）より
                                ;   上に来て、ふちの真ん中が欠けて見える。16 フレームで着くので、LED が付くのは 17 フレーム目
CARD_IN         = 120           ; 入り切った時の POS（カードの下の端まで差し込み口の中）
LED_BIT         = $10           ; 数えのこのビットで、明るい・暗いを 16 フレームずつ入れ替える
LED_LAST        = 4             ; 残りがこれより少ない周は、点滅を止めて明るくする（そのまま読み込みへ入るため）
OFF_SCREEN      = $F4           ; スプライトを画面の外へ出す縦の値
LINE_TOP        = 23*8          ; 言葉の上の行（段 23）の線
LINE_BOTTOM     = 25*8          ; 言葉の下の行（段 25）の線
LINE_ERROR      = 27*8          ; 「ERROR」と番号の行（段 27）の線
ERR_DIGITS      = $2000+27*32+18        ; エラーの番号 2 けたを書く画面の番地（段 27・桁 18）
HIT_FLAG_PAGES  = 3             ; 合図を待つ回数（256 回の組）。1 組 2,820 サイクル。いちばん遅い合図は約 5,600 なので、2 組では余りが無い

; ---------------------------------------------------------------- 入口の表
; 部分 boot が使う番地。3 バイトおきに動かさない。

; ScreenInit：起動の画面を作る。用意の段で 1 回（中身の MakeBootScreen は、ディスクが無い時の画面からも呼ぶ）、画面を消して呼ぶ。上限 60,000 サイクル
        .at $F100
ScreenInit:
        JMP MakeBootScreen
; ScreenVblank：帰線の間の書き込み（SpriteDMA を含む）。毎周、VINTWait のすぐ後。上限 1,900 サイクル
        .at $F103
ScreenVblank:
        JMP SendBootFrame
; ScreenFrame：線の切り替えと、次のフレームの計算。毎周、画面を出した後。上限 20,000 サイクル（ディスクが無い周は、入るまで戻らない）
        .at $F106
ScreenFrame:
        JMP NextBootFrame
; LicenseInit：読み込みの後の画面を作る。画面を消して呼ぶ。いつも LICENSE_INIT_TIME サイクル（上限 55,000）
        .at $F109
LicenseInit:
        JMP MakeLicenseScreen
; LicenseVblank：許諾画面の、帰線の間の書き込み。上限 1,900 サイクル
        .at $F10C
LicenseVblank:
        JMP BlinkLed
; LicenseFrame：許諾画面の、次のフレームの計算。上限 20,000 サイクル
        .at $F10F
LicenseFrame:
        INC LICT                ; 256 で 0 に戻るが、点滅の 1 往復 32 で割り切れるので乱れない
        RTS                     ; INC と RTS でちょうど 3 バイトなので、JMP は要らない
; ErrorInit：エラーの画面を作る。A＝番号。画面を消して呼ぶ。上限 120,000 サイクル
        .at $F112
ErrorInit:
        JMP MakeErrorScreen

; ---------------------------------------------------------------- 起動の画面

; MakeBootScreen：起動の画面の絵・並び・色・スプライトの下書きを作り、動きの変数を始めの値にする。
; 受け取る物・返す物：なし　壊す物：A・X・Y・$00〜$06・$20〜$2F・$0200〜$02FF　長さ：SCREEN_INIT_TIME
; 書く VRAM：$0000〜$012F、$15A0〜$16DF、$2000〜$23FF、$3F00〜$3F0F、$3F11〜$3F13
; 順番の決まり：色は最後に書く。ここが呼ばれる時刻は、リセットの帰線待ちから数えていつも同じなので（ディスクが無い時の画面から呼ぶ時は、WAIT_REMAKE_DELAY で合わせる）、
;   下の BOOT_COLOR_WAIT で、色を書く間（約 440 サイクル）が、1 周目の 3 つ前の帰線（BootCold から数えて 3 回目）の中に
;   入るようにしてある（頭の「守る事」）。測った位置：帰線の始まりから 638〜1,063 サイクル後（帰線と、その次の線 0 までは 2,387）。
MakeBootScreen:
        LDX #ART_BASE_BOOT+ART_BLANK
        JSR ClearScreen         ; 部分 boot が文字 36 で埋めた画面を、何も無い絵で埋め直す
        LDX #$00                ; スプライトの絵 0 番（PPU $0000）から
        TXA
        JSR SetPpu
        JSR FirstTiles          ; 合図と、装置の下のふち（3 個）
        LDA #KANA_INSERT        ; 続けて仮名 16 個（スプライトの絵 3〜18 番）。今はどの画面でも使わないが、消すと長さが
                                ;   変わり、下で色を書く時刻が帰線から外れるので、そのまま送る
        JSR SendKana
        LDX #>($1000+16*ART_BASE_BOOT)
        LDA #<($1000+16*ART_BASE_BOOT)
        JSR SetPpu
        LDX #ART_BASE_BOOT
        JSR DrawDriveAndCard
        JSR VramStructWrite     ; 属性だけ（ArtPalette の 16 バイトのすぐ後ろ）。色は下で、帰線の間に書く
        .dw ArtPalette+16
        LDA #CARD_START
        STA POS
        LDA #0
        STA CARD_HIDDEN
        STA LED_TIME
        LDA #ART_LED_OFF
        STA LED_COLOR
        JSR HideSprites
        JSR PutFixedSprites
; ---- 帰線の間まで待ってから、色を書く
        LDY #BOOT_COLOR_DELAY   ; 帰線の前半まで待つ：先に大まかに（1 回 1,790 サイクル）
        JSR Delayms
        LDX #BOOT_COLOR_WAIT    ; 続けて細かく（1 回 5 サイクル）
.wait:
        DEX
        BNE .wait
        LDX #$3F                ; ここから RTS まで、帰線の間
        LDA #$11                ; $3F11〜$3F13：スプライトの色の組 0（ArtPalSpr の、番地と数の 3 バイトの後ろ）
        JSR SetPpu
        LDX #0
.spr:
        LDA ArtPalSpr+3,X
        STA PPUDATA
        INX
        CPX #3
        BNE .spr
        JSR SendPalette         ; 背景の色 16 個。LED は、上で入れた LED_COLOR（消えている色）
        LDX #$3F                ; 色の組 3 の 3 番（$3F0F）だけ、見える色にして残す。この画面では組 3 を使わないので、絵は変わらない。
        LDA #$0F                ; 読み込みの途中で始まるゲーム（道 B）が、色を書かずにこの色で字を出す事がある
        JSR SetPpu              ; （202 番の「WAIT !」。黒のままだと 220 フレームの間、字が見えない。本物では赤く見える）
        LDA #ART_LED_ERR        ; 赤（$16）
        STA PPUDATA             ; PPU の番地は $3F10（地の色と同じ物）で止まる。止まっていても線は出ない
        RTS

; 色を書き始めるまでの待ち（1,790 サイクルの繰り返しの回数と、5 サイクルの繰り返しの回数）。
; 決め方：シミュレーターで本当の起動を動かし、色を書く間が「帰線の始まりから何サイクル後か」を測って、
;   始まりから線 0 まで（約 2,387 サイクル）の中に来る数にした。前に 638、後ろに 1,324 サイクルの余りがある。
;   エラーの後のやり直し（リセットから入り直す）でも、同じ位置になる（4 サイクル遅いだけ）。
;   部分 boot の用意の段（ScreenInit を呼ぶ前）か、ここより前の処理の長さを 600 サイクルより大きく変えたら、測り直す。
BOOT_COLOR_DELAY = 7
BOOT_COLOR_WAIT = 245

; ScreenInit の長さ（JSR と RTS を含む。シミュレーターで測った値）。部分 boot が、用意の段の最後の待ちを、この分だけ短くする。
; 長さを測る物（時計）が機器に無いので、数で持つ。ScreenInit かその中で呼ぶ処理を変えたら、測り直す。
; 数が違うと、FCEUmm でゲームへ渡す時刻が数サイクルずれる（boot.asm の BOOT_PREP_TARGET・BOOT_PAD_* の説明）。
; 12,000 サイクルより大きく違うと、起動の画面の始まるフレームが変わる。
SCREEN_INIT_TIME = 48150

; PutFixedSprites：いつも置くスプライト 13 個（合図と、装置の下のふち）を下書きの頭に写す。
; 呼ばれる所：MakeBootScreen、NextBootFrame　壊す物：A・X
PutFixedSprites:
        LDX #4*ART_FIXED_SPR-1
.copy:
        LDA ArtSprites,X
        STA OAM_BUF,X
        DEX
        BPL .copy
        RTS

; HideSprites：スプライト 64 個の下書きを、全部画面の外にする。
; 呼ばれる所：MakeBootScreen、NextBootFrame（最後の周の前）、WaitScene　壊す物：A・X
HideSprites:
        LDA #OFF_SCREEN
        LDX #0
.fill:
        STA OAM_BUF,X           ; 絵の番号・属性・横も同じ値になるが、縦が画面の外なので見えない
        INX
        BNE .fill
        RTS

; SendBootFrame：LED とカードの色を PPU に書き、スプライトの表を送る。帰線の間に呼ばれる。
; カードは背景の絵なので、入り切った後は、カードの色 7 つを地の色にして見えなくする（並びを書き直すより速い）。
; 壊す物：A・X　長さ：708〜737（帰線の終わりまでは約 2,270）
SendBootFrame:
        LDX #$3F
        LDA #$03                ; $3F03＝背景の組 0 の色 3（LED）
        JSR SetPpu
        LDA LED_COLOR
        STA PPUDATA
        LDA #ART_COLOR_BACK
        STA PPUDATA             ; $3F04 は画面に出ない所。番地を進めるために書く
        LDX #5                  ; $3F05〜$3F0B（カードの組 1 と、ラベルの組 2）
.color:
        LDA CARD_HIDDEN
        BNE .hide
        LDA ArtPalette,X
        BNE .put                ; カードとラベルの色に $00 は無いので、必ず飛ぶ（$3F08 は地の色 $0F）
.hide:
        LDA #ART_COLOR_BACK
.put:
        STA PPUDATA
        INX
        CPX #12
        BNE .color
        JMP SpriteDMA           ; 戻る先は、ScreenVblank を呼んだ所

; ここから SplitCard の終わりまで（256 バイトより短い）は、$F200 のページに置く。番地を動かさない。
; 理由：分岐がページの境目をまたぐと 1 サイクル延び、線を切り替える時刻と、周の長さが変わるため。
;   実際に、上の処理が 14 バイト伸びて下の「BNE .sprites」が境目をまたいだ時、FCEUmm でゲームへ渡す時刻が数サイクルずれ、
;   約 40 本のゲームの画面が変わった（樽の転がり方・途中で色を替える線の位置など）。
        .at $F200

; NextBootFrame：今のフレームの線を切り替えてから、次のフレームの絵を決める。
; 読む物：DISK_ABSENT（1 つ前の周で調べた値）、BOOT_LEFT（残りの周）　書く物：$0200〜$02FF と変数
; 壊す物：A・X・Y　長さ（呼ぶ側の JSR の 6 を除いた値）：カードが入り切った後の周は 850〜898、スプライトを全部隠す最後の周は 3,418。線を切り替える周は、合図を待つので、周の始まる時刻で変わる（計算では約 5,300〜5,800）。合図が来ない時は、待ちを打ち切って約 12,000 まで（シミュレーターは合図を出さないので、測ると 9,375 まで）。ディスクが無い周は、入るまで戻らない
NextBootFrame:
        JSR SplitCard           ; 時刻が決まっているので、いちばん先
        JSR PutFixedSprites     ; 毎周写し直す：最後の周の前に隠した後でディスクを抜かれても、合図がまた出るように
        LDA DISK_ABSENT
        BNE .nodisk

; ---- ディスクが有る：カードを差し込み、入り切ったら LED を点滅させる
        JSR InsertSound         ; ディスクを見つけた時の音（長さはいつも 3 の倍数）
        NOP                     ; 2。周の長さを 3 で割った余りの合わせ（頭の「時間」の説明）
        LDA POS
        CMP #CARD_IN
        BCS .inside
        ADC #CARD_STEP          ; 上の CMP で C＝0
        CMP #CARD_LAST
        BNE .moved
        LDA #CARD_IN            ; 残りは一度に進める（CARD_LAST の説明）
.moved:
        STA POS
        CMP #CARD_IN
        BNE .sprites            ; まだ途中。LED は消えたまま、カードは見えたまま（MakeBootScreen で入れた値）
        LDA #$FF                ; 今入った。下の INC で 0 になり、点滅は明るい方から始まる
        STA LED_TIME
.inside:
        INC LED_TIME
        LDA #1
        STA CARD_HIDDEN
        LDA LED_TIME
        LDX BOOT_LEFT
        CPX #LED_LAST
        BCS .blink              ; 3（終わりの 3 周は 2）
        LDA #0                  ; 2。終わりの 3 周：明るいままで読み込みに入る
        NOP                     ; 2。飛ぶ時より 3 長くする（周の長さを 3 で割った余りをそろえる。頭の「時間」の説明）
.blink:
        AND #LED_BIT            ; $10 か 0。明るい $2A と暗い $0A の違いは $20 のビットだけなので、分かれずに計算で選ぶ
                                ;   （色を変える時も、違いが $20 のビットだけの組にする）
        ASL A
        EOR #ART_LED_ON
        STA LED_COLOR
        JMP .sprites

; ---- ディスクが無い：看板と猫と犬の画面へ。ディスクが入ったら、起動の画面を作り直して、ScreenFrame を呼んだ所へ戻る
;      （1 つ前の周に抜かれて、もう入れ直されている時だけは、何も作らずにすぐ戻る。カードの位置と LED は、抜かれる前の続きになる）
.nodisk:
        JMP WaitScene           ; screen_wait.asm

; ---- 次のフレームのスプライト
.sprites:
        LDA BOOT_LEFT
        CMP #1
        BNE .done
        JMP HideSprites         ; 次が最後の周：その SpriteDMA で、PPU の中の表も全部隠れる（設計.md 8.3）
.done:
        RTS

; SplitCard：画面の途中で縦の位置を変えて、カードだけを POS 点上へ動かす。
; 仕組み：差し込み口の線（SLOT_LINE）より上（装置）はそのまま、その線から下は $2000 の画面の「線＋POS」本目から先を出す。
;         スプライト 0 と背景の点が重なると、$2002 のビット 6 が立つ。これを、切り替える線の 8 本上（線 32）で起こして時計の代わりにする。
; 呼ばれる所：NextBootFrame（帰線の終わりより前）。POS が CARD_IN（カードは隠してある）の時は、すぐ戻る。
; 壊す物：A・X・Y・$25・$26　PPU：$2002 を読み、$2006・$2005・$2005・$2006 に 1 回ずつ書く。$2000・$2001・$2007 には触らない
; 待ちの長さ：合図を見つけた BIT の読みから、最後の $2006 の書きまで 825 サイクル。書きが、切り替える線の 1 本前の線の右端
;   （点 257〜320、21 サイクル）に入るように決めた。Mesen で 1 サイクルずつ動かすと、切り替えるフレームが 1 点も崩れないのは
;   819〜831。その真ん中（前後 6 サイクルの余り）。短すぎると絵が 1 本ずれ、長すぎるとその線が横に 8 点ずれる。
;   ここの命令か番地（.delay がページをまたぐ所）を変えたら、測り直す。
; 呼ぶ時刻：NMI から約 6,000 サイクル（合図の線 32）より前に入る事。設計.md 7.2 の周の順なら約 2,300 までに入る。
; 合図が来ない時：前の印が 2,800 サイクル消えないか、次の印が 8,500 サイクル立たなければ、切り替えずに戻る（止まらない）
SplitCard:
        LDA POS
        CMP #CARD_IN
        BCS .none
        ADC #SLOT_LINE          ; C＝0
        STA SPLIT_FROM          ; 112〜142
        AND #$F8                ; 線の番号の上 5 ビット＝段。段×32 の下 8 ビットが、番地の下位になる
        ASL A
        ASL A
        STA SPLIT_ADDR
        LDX #0
.old:                           ; 前のフレームの印は、画面の始まる 1 本前の線で消える。それまで待つ
        BIT PPUSTATUS           ; ビット 6 が V に入る
        BVC .wait
        DEX
        BNE .old
.none:
        RTS
.wait:
        LDX #0
        LDY #HIT_FLAG_PAGES
.poll:                          ; 1 回り 11 サイクル。だから、見つけるのは合図の 0〜10 サイクル後（256 回ごとの DEY を通る所だけは 14 まで）
        BIT PPUSTATUS
        BVS .hit
        DEX
        BNE .poll
        DEY
        BNE .poll
        RTS
.hit:                           ; 合図から切り替えまで、いつも同じ長さだけ待つ
        LDX #159                ; 2
.delay:
        DEX                     ; 2
        BNE .delay              ; 3　　5×159−1＝794
        NOP                     ; 2
        LDA #0                  ; 2
        LDX SPLIT_FROM          ; 3
        LDY SPLIT_ADDR          ; 3
        STA PPUADDR             ; 4　$2000 の画面を選ぶ（番地の上位。点の段はここで一度 0 になる）
        STX PPUSCROLL           ; 4　縦の位置（段と、段の中の線）
        STA PPUSCROLL           ; 4　横の位置 0
        STY PPUADDR             ; 4　番地の下位。書いた瞬間に、上で入れた位置へ切り替わる
        RTS

; ---------------------------------------------------------------- 許諾画面の時間

; MakeLicenseScreen：装置だけの絵を作る。絵も位置も、起動の画面でカードが入り切った後と同じ。
; 受け取る物・返す物：なし　壊す物：A・X・Y・$00〜$06・$20・$27〜$2F
; 書く VRAM：$1000〜$113F、$2000〜$23FF だけ。色は書かない（呼ばれる時刻が帰線の中とは限らないため。BlinkLed が毎周書く）
; 長さ：いつも同じ（データが決まっていて、RAM や $2002 の値では分かれない）。LICENSE_INIT_TIME
MakeLicenseScreen:
        LDX #ART_BASE_LIC+ART_BLANK
        JSR ClearScreen
        LDX #>($1000+16*ART_BASE_LIC)
        LDA #<($1000+16*ART_BASE_LIC)
        STA LICT                ; $00。点滅の数えを始めに戻す
        JSR SetPpu
        LDX #ART_BASE_LIC
        JSR DrawDrive           ; カードは置かない。カードの絵の部品も送るが、並びに無いので見えない
        JSR VramStructWrite     ; 属性だけ（ArtPalette の 16 バイトのすぐ後ろ）
        .dw ArtPalette+16
        RTS

; この処理の長さ（JSR と RTS を含む）。部分 boot が、後ろの待ちの長さを決めるのに使う。
; シミュレーターで測った値。ここか、呼んでいる処理・データ・番地（ページのまたぎ）を変えたら測り直す。
LICENSE_INIT_TIME = 20484

; BlinkLed：背景の色 16 個を書く。帰線の間に呼ばれる。LED は 16 フレームごとに明るい・暗い（始めは、読み込みの直前と同じ明るい方）。
; 毎周 16 個とも書くのは、LicenseInit が色を書かないため（1 周目は画面を出す前に呼ばれるので、古い色は見えない）と、
; 「初めの周だけ」のように分けると、長さが周によって変わるため。
; 壊す物：A・X・$21　長さ：いつも LICENSE_VBLANK_TIME（明るい時と暗い時で変わると、渡す時刻が 1〜2 サイクルずれる。頭の「時間」の説明）
BlinkLed:
        LDA LICT
        AND #LED_BIT            ; $10 か 0
        ASL A                   ; 明るい色と暗い色の違い（$20 のビット）
        EOR #ART_LED_ON
        STA LED_COLOR
        NOP                     ; 2。長さを 3 で割った余りを、元と同じ 1 にする（下の LICENSE_VBLANK_TIME の説明）
        JMP SendPalette         ; 戻る先は、LicenseVblank を呼んだ所

; LicenseVblank の長さ（JSR と RTS を含む。シミュレーターで測った値）。数は使っていないが、3 で割った余りに決まりがある：
; 元の書き方（LED の色 1 つだけを書く。52 サイクル）と同じ余り 1 にしてある。余りが変わると、後からディスクを入れた時に
; NMI を受ける時刻が 1〜2 サイクルずれる（boot.asm の BOOT_PAD_LIC の説明）。SendPalette を変えたら測り直し、余りを保つ。
LICENSE_VBLANK_TIME = 379

; ---------------------------------------------------------------- エラーの画面

; MakeErrorScreen：装置と、その下のカード、赤い LED、言葉 2 行、「ERROR」と番号（16 進 2 けた）を置く。動かない。
; 受け取る物：A＝エラーの番号　壊す物：A・X・Y・$00〜$06・$21・$25・$27〜$2F
; 長さ：絵を作るまでが ERROR_DRAW_MIN〜ERROR_DRAW_MAX、その後に次の帰線を待つので、長くて 1 フレーム（29,781）足される
; 書く VRAM：$1000〜$162F、$2000〜$23FF、$3F00〜$3F0F（色は最後に、帰線の間に書く）
; 読み込みで絵が消えている事があるので、文字の絵から全部置き直す。字の番号が、そのまま絵の番号になる。
MakeErrorScreen:
        STA ERR_CODE
        LDX #ART_BASE_ERR+ART_BLANK
        JSR ClearScreen
        LDA #$08                ; 文字の絵を PPU の $1000 から：面 0 は 0、面 1 が字（白）
        LDY #$10
        LDX #KANA_FIRST         ; 文字 41 個 → 絵の番号 0〜40。続く 7 個は文字の絵の後ろのデータが入るが、使わない
        JSR LoadTileset
        .dw Font
        LDA #KANA_COUNT         ; 仮名 31 個 → 48〜78。PPU の番地は続いている
        JSR SendKana
        LDX #ART_BASE_ERR       ; 絵の部品はそのすぐ後ろ（79〜）。PPU の番地は続いている
        JSR DrawDrive
        LDX #>ArtRectsErr       ; カードは 8 段上に置く。この画面は線の切り替えをしないので、装置の下の端から出た形で止めて見せる
        LDY #<ArtRectsErr
        JSR DrawRects
        JSR VramStructWrite     ; 属性（色は最後に書く）
        .dw ArtErrAttr
; 番号から言葉の種類を選ぶ。表のどれでもなければ、最後の種類（読めない）
        LDX #0
.find:
        LDA WordCodes,X
        CMP ERR_CODE
        BEQ .found
        INX
        CPX #WordTop-WordCodes  ; 番号の数（表の大きさ）
        BNE .find
.found:
        LDA WordTop,X
        LDY #LINE_TOP
        JSR WriteWord           ; X は変わらない
        LDA WordBottom,X
        LDY #LINE_BOTTOM
        JSR WriteWord
        LDA #WError-Words
        LDY #LINE_ERROR
        JSR WriteWord
        LDX #>ERR_DIGITS
        LDA #<ERR_DIGITS
        JSR SetPpu
        LDA ERR_CODE            ; 字の番号 0〜15 が 0〜9・A〜F の絵なので、4 ビットずつそのまま書ける
        LSR A
        LSR A
        LSR A
        LSR A
        STA PPUDATA
        LDA ERR_CODE
        AND #$0F
        STA PPUDATA
        JMP ErrorColors         ; 次の帰線を待って、色を書く。戻る先は、ErrorInit を呼んだ所

; 絵を作るまでの長さ（JSR ErrorInit から、ErrorColors に入るまで。シミュレーターで 256 通りの番号を測った幅）
ERROR_DRAW_MIN = 51841
ERROR_DRAW_MAX = 53552

; ここから下の部品は、番地を動かさない（上の処理の大きさが変わっても、同じ所に置く）。
; 理由：起動の画面と許諾画面を作る処理が呼ぶ。番地がずれて、分岐がページの境目をまたぐと、
;   測って決めた長さ（SCREEN_INIT_TIME・LICENSE_INIT_TIME）が変わり、時刻がずれる。
        .at $F376

; ---------------------------------------------------------------- 絵を作る部品（画面を消している時だけ使う）

; ClearScreen：$2000 の画面を X 番の絵で埋め、属性を全部 0 にする。
; 呼ばれる所：MakeBootScreen・MakeLicenseScreen・MakeErrorScreen・WaitDraw
; $2000 の番地の進みを 1 に、$2006 を 1 回目に戻すのも、ここで呼ぶ VramFill がする。
; 受け取る物：X＝絵の番号　壊す物：A・Y・$00〜$02
ClearScreen:
        LDA #$20
        LDY #0
        JMP VramFill

; SetPpu：$2006 に番地を書く。受け取る物：X＝上位、A＝下位　壊す物：なし
; 呼ばれる所：絵を作る 3 つ（Make〜Screen）・SendBootFrame・DrawRects・SendPalette・待機画面（screen_wait.asm）
SetPpu:
        STX PPUADDR
        STA PPUADDR
        RTS

; SetSrc：データの読み始めを決める。NextByte は（$27/$28）＋Y の番地を読む。
; 呼ばれる所：DrawRects・FirstTiles・SendKana・WaitDraw
; $27 を 0 にして、番地の下位を Y に持つので、1 バイト進めるのが INY だけで済む。
; 受け取る物：X＝番地の上位、Y＝下位　壊す物：フラグ。A・X・Y は保つ
SetSrc:
        STX SRC+1
        LDX #0
        STX SRC
        LDX SRC+1
        RTS

; NextByte：次の 1 バイトを読んで進める。返す物：A＝読んだ値（フラグは A と関係ない）　X は保つ
; 呼ばれる所：DrawRects・MoreTiles・SendKana・OpenWord・NextChar
NextByte:
        LDA (SRC),Y
        INY
        BNE .same
        INC SRC+1               ; 番地の下位が一回りしたら、次のページへ
.same:
        RTS

; DrawDriveAndCard：絵の部品 20 個を今の PPU の番地へ送り、装置とカードを並べる。
; DrawDrive：同じで、装置だけを並べる。
; 呼ばれる所：DrawDriveAndCard は MakeBootScreen、DrawDrive は MakeLicenseScreen・MakeErrorScreen と DrawDriveAndCard
; 受け取る物：X＝絵の番号の始まり、PPU の番地＝その絵の置き場　壊す物：A・X・Y・$27〜$2F
DrawDriveAndCard:
        JSR DrawDrive
        LDX #>ArtRectsCard
        LDY #<ArtRectsCard
        JMP DrawRects
DrawDrive:
        STX TILE_BASE
        JSR FirstTiles          ; 前半の 3 個
        JSR MoreTiles           ; 後半の 17 個
        LDX #>ArtRectsDrive
        LDY #<ArtRectsDrive
        ; 続けて DrawRects へ流れ込む

; DrawRects：四角の並べ方を $FF まで読み、$2000 の画面へ書く。後の四角が、前の四角の上に重なる。
; 呼ばれる所：DrawDrive の続きと、DrawDriveAndCard（JMP）、MakeErrorScreen、DrawWaitRects
; 1 つ 3 バイト：部品の番号×4＋番地の上位 2 ビット、番地の下位、（縦の升−1）×16＋（横の升−1）
; 受け取る物：X・Y＝並べ方の番地、TILE_BASE　壊す物：A・X・Y・$27〜$2A・$2C〜$2F
DrawRects:
        JSR SetSrc
.rect:
        JSR NextByte
        CMP #$FF
        BEQ .end
        TAX
        AND #3
        ORA #$20                ; $2000 の画面
        STA DST+1
        TXA
        LSR A
        LSR A                   ; 部品の番号（0〜19。待機画面は 52 まで）
        CMP #ART_SEQ            ; 26 から上（待機画面の部品だけ）は、1 升書くごとに番号を 1 つ増やす。C がそのまま「増やす数」になる
        TAX
        LDA #0
        STA TILE_STEP
        ROL TILE_STEP
        TXA
        ADC TILE_BASE           ; ROL の後なので C＝0
        STA RECT_TILE
        JSR NextByte
        STA DST
        JSR NextByte
        TAX
        AND #$0F
        STA RECT_WIDTH
        TXA
        LSR A
        LSR A
        LSR A
        LSR A
        STA COUNT
.row:
        LDX DST+1
        LDA DST
        JSR SetPpu
        CLC
        ADC #32                 ; 次の段の番地
        STA DST
        BCC .page
        INC DST+1
        CLC
.page:
        LDX RECT_WIDTH
        LDA RECT_TILE           ; 番号の増える四角は縦が 1 升だけなので、段ごとに左端の番号へ戻してよい
.cell:
        STA PPUDATA
        ADC TILE_STEP           ; 番号は $75 までなので、C は 0 のまま
        DEX
        BPL .cell
        DEC COUNT
        BPL .row
        BMI .rect
.end:
        RTS

; FirstTiles：短くした絵の部品を頭から 1 区切り（3 個）、今の PPU の番地へ戻す。
; MoreTiles：続きの 1 区切り（起動の画面の部品は 17 個）を戻す。FirstTiles のすぐ後に呼ぶ（$28 と Y が続きを指している）。
;   待機画面は、自分の絵の番地を入れてから MoreTiles だけを呼ぶ（15 個）。
; 呼ばれる所：FirstTiles は MakeBootScreen と DrawDrive、MoreTiles は DrawDrive と WaitDraw
; 形：数のビット 7 が 1＝次の 1 バイトを（数−$80）回、0＝次の（数）バイトをそのまま、$00＝区切りの終わり
; 壊す物：A・X・Y・$27・$28
FirstTiles:
        LDX #>ArtTiles
        LDY #<ArtTiles
        JSR SetSrc
MoreTiles:
        JSR NextByte
        TAX
        BEQ .end
        BMI .same
.copy:
        JSR NextByte
        STA PPUDATA
        DEX
        BNE .copy
        BEQ MoreTiles
.same:
        JSR NextByte
        DEX                     ; 先に 1 引くと、$80 を下回った所（ビット 7 が 0）で、ちょうど（数−$80）回になる
.fill:
        STA PPUDATA
        DEX
        BMI .fill
        BPL MoreTiles
.end:
        RTS

; SendKana：仮名の絵（1 個 7 バイト。8 段目は 0 を足す）を頭から A 個、今の PPU の番地へ送る。色のビット 0 の面を GLYPH_BACK、ビット 1 の面を字にする。
;   GLYPH_BACK が 0 なら、字が色 2（白）で下地は透明。$FF なら、字が色 3 で下地が色 1（看板の上の字。screen_wait.asm）。
; 呼ばれる所：MakeBootScreen・MakeErrorScreen・WaitDraw（screen_wait.asm）
; 受け取る物：A＝個数　壊す物：A・X・Y・$27・$28・$2C
SendKana:
        LDX #>Kana
        LDY #<Kana
        STA COUNT
        JSR SetSrc
.glyph:
        LDA GLYPH_BACK
        LDX #8
.zero:
        STA PPUDATA
        DEX
        BNE .zero
        LDX #7
.shape:
        JSR NextByte
        STA PPUDATA
        DEX
        BNE .shape
        STX PPUDATA             ; 8 段目は 0
        DEC COUNT
        BNE .glyph
        RTS

; ---------------------------------------------------------------- 言葉

; OpenWord：言葉 1 行の読み始め。始まりの桁を読む。
; 呼ばれる所：WriteWord
; 受け取る物：A＝Words からの離れ、Y＝行の縦の位置（点）　返す物：なし　壊す物：A・Y・$27・$28・$2B・$2C。X は保つ
OpenWord:
        STY WORD_LINE
        CLC
        ADC #<Words
        TAY
        LDA #0
        STA SRC
        ADC #>Words
        STA SRC+1
        JSR NextByte
        STA WORD_COL
        RTS

; NextChar：言葉の次の 1 字を読み、置く所を決める。印（゛゜）は、次の字の真上（8 点上）に置き、桁を進めない。
; 呼ばれる所：WriteWord
; 返す物：A＝字の番号、CHAR_LINE・CHAR_COL＝置く所、CHAR_CODE のビット 7＝この行の最後　壊す物：Y。X は保つ
NextChar:
        LDA WORD_COL
        STA CHAR_COL
        LDA WORD_LINE
        STA CHAR_LINE
        JSR NextByte
        STA CHAR_CODE
        AND #$7F
        CMP #KANA_FIRST+KANA_MARKS
        BCS .letter             ; 印より後ろの仮名
        CMP #KANA_FIRST
        BCC .letter             ; 数字・英字・空白
        PHA
        LDA CHAR_LINE
        SBC #8                  ; C＝1
        STA CHAR_LINE
        PLA
        RTS
.letter:
        INC WORD_COL
        RTS

; WriteWord：言葉 1 行を $2000 の画面へ書く。エラーの画面は画面を消している間に、ディスクが無い時の画面（WaitText）は帰線の間に使う。
; 受け取る物：A＝Words からの離れ、Y＝行の縦の位置（点）　壊す物：A・Y・$27〜$2F。X は保つ
; 呼ばれる所：MakeErrorScreen、WaitText（screen_wait.asm）
WriteWord:
        JSR OpenWord
.char:
        JSR NextChar
        PHA
        LDA #$20>>2             ; 下の 2 回の ROL で $20 になり、下 2 ビットに段の上位が入る
        STA DST+1
        LDA CHAR_LINE           ; 番地＝段×32＋桁＝縦の点×4＋桁
        ASL A
        ROL DST+1
        ASL A
        ROL DST+1               ; $08 から出る物は無いので C＝0
        ADC CHAR_COL
        STA DST
        LDA DST+1
        STA PPUADDR
        LDA DST
        STA PPUADDR
        PLA
        STA PPUDATA             ; 字の番号が、そのまま絵の番号
        LDA CHAR_CODE
        BPL .char
        RTS

; ---------------------------------------------------------------- 色を書く部品（帰線の間だけ使う）
; $F500 に置く。SendPalette の繰り返しの分岐がページの境目をまたぐと、長さが変わるため（LICENSE_VBLANK_TIME の説明）。
        .at $F500

; ErrorColors：エラーの画面の色を、次の帰線の間に書く。
; 呼ばれる所：MakeErrorScreen の最後（JMP。戻る先は ErrorInit を呼んだ所）　壊す物：A・X・$21
; 流れ：$2002 を読んで古い帰線の印を消す → VINTWait で次の NMI を待つ → LED を赤にして、色 16 個を書く。
;   先に印を消すのは、帰線の終わり近くで呼ばれた時に、残っていた印で VINTWait がすぐ戻り、色を書く途中で見える線に入るのを防ぐため。
;   こうすると、色を書くのはいつも帰線の始まりから約 100〜450 サイクルの間になる。
; 待つ長さ：0〜29,781 サイクル。VINTWait は $0100 を元に戻し、NMI を止めて返る（部分 boot がこの後で呼ぶ時と同じ）。
ErrorColors:
        BIT PPUSTATUS
        JSR VINTWait
        LDA #ART_LED_ERR        ; 赤
        STA LED_COLOR
        ; 続けて SendPalette へ流れ込む

; SendPalette：背景の色 16 個（$3F00〜$3F0F）を書く。$3F03（LED）だけは LED_COLOR の色、ほかは ArtPalette の色。
; 呼ばれる所：MakeBootScreen、BlinkLed、ErrorColors。必ず帰線の間に呼ぶ（頭の「守る事」）。
; 受け取る物：LED_COLOR　壊す物：A・X　PPU の番地は $3F10 で終わる（$3F00 と同じ物なので、画面を消していても線は出ない）
; 長さ：いつも同じ（X が 3 の周だけ 2 サイクル長い道を通るが、毎回 1 度なので、全体は変わらない）
SendPalette:
        LDX #$3F
        LDA #$00
        JSR SetPpu
        TAX                     ; 0 から
.color:
        LDA ArtPalette,X
        CPX #3                  ; LED の所だけ、表の色の代わりに LED_COLOR
        BNE .put
        LDA LED_COLOR
.put:
        STA PPUDATA
        INX
        CPX #16
        BNE .color
        RTS

; ---------------------------------------------------------------- ディスクを見つけた時の音

; InsertSound：ディスクを見つけた時の「ピロリ」（高い・低い・もっと高いの 3 音。自作）を、矩形波 1 で鳴らす。
; 呼ばれる所：NextBootFrame の、ディスクが有る周ごと。電源を入れた時から有る時も、後から入れた時も鳴る（本物も同じ）。
; 時：BOOT_LEFT（52 から毎周 1 減る）が 46・42・38 の周に 1 音ずつ鳴らし始め、30 の周に、用意の段と同じ値へ戻して止める。
;   途中で入れた時は、画面の作り直しから 46 の周に戻って来る（それより早い周にすると、最初の音が鳴らない）。
; 音量は、音の回路の自動で下がる機能（$4000 の下 4 ビット）に任せるので、途中の周は何も書かない。
; 時間：JSR を入れた長さは、どの道でも 3 で割り切れる（始まる前 30、書く周 72、書かない周 45、最後の音の続き 36、終わった後 24）。
;   VINTWait は 3 サイクルの繰り返しで NMI を待つので、3 の倍数を足しても、NMI を受ける時刻は変わらない（頭の「時間」の説明）。
;   この処理と表は、1 つのページの中に置く（またぐと、分岐と表の読みが 1 サイクル延びる）。命令を変えたら測り直す。
; 壊す物：A・X
INSERT_END      = 28            ; 音の時間の終わり（この周まで）。4 の倍数にする
InsertSound:
        LDA BOOT_LEFT
        SEC
        SBC #INSERT_END
        BCC .late               ; 音の時間が終わった後の周
        CMP #20                 ; 4 フレーム×5 区切り
        BCS .early              ; まだ始まらない周
        LSR A
        LSR A
        TAX                     ; 4・3・2＝3 つの音、1＝最後の音の続き、0＝止める
        CPX #1
        BEQ .none
        LDA BOOT_LEFT
        AND #3
        CMP #2
        BNE .none               ; 区切りの 2 周目だけ書く
        LDA InsertVol,X
        STA SQ1_VOL
        LDA InsertLow,X
        STA SQ1_VOL+2
        LDA InsertHigh,X
        STA SQ1_VOL+3
.early: NOP                     ; 2。長さの合わせ（書いた周と、始まる前の周は、2 つとも通る）
.late:  NOP                     ; 2
.none:  RTS
InsertVol:
        .db $10, 0, $82, $82, $82       ; 止める値、（使わない）、幅 50%・約 0.25 秒で消える音量 3 つ
InsertLow:
        .db $00, 0, $3F, $64, $54       ; 止める値、（使わない）、ラ（1,748 Hz）、ド♯（1,108 Hz）、ミ（1,316 Hz）
InsertHigh:
        .db $00, 0, $10, $10, $10       ; 高さの上位 0 と、長さの数えの番号 2（$4017 が $C0 の時、約 0.21 秒で止まる）
