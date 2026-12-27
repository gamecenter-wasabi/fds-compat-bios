; ============================================================================
; screen_wait.asm ： ディスクが無い時の画面　［部分：screen］
;
; する事：看板が上から降りる（168 フレーム）。同時に曲が 1 回流れる（238 フレーム）→ 猫と犬が走り、猫がスイッチを押すと看板が点灯し、
;   犬が押すと消灯する。看板の色と点滅（WaitLamp）、言葉の出入りの間隔（WaitText）、猫と犬の動き（WaitPets）は、本物の仕組みを調べて同じにした。
;   乱数の列も本物と同じなので、猫と犬は、本物の 2 人と同じフレームに同じ位置へ来る。
;   ディスクが入ったら、曲を止めて起動の画面（screen.asm）を作り直し、元の流れへ戻る。
; 来る所：NextBootFrame（screen.asm）が、ディスクが無いと分かった周に JMP で来る（WaitScene）。戻る先は ScreenFrame を呼んだ所。
; 絵と曲のデータ：screen_wait_art.asm（art/gen_wait.py が書く）。どれも自作。
; 置く場所：決めない（.segment。空いている所へアセンブラーが置く）。この画面の長さは、ゲームへ渡す時刻に出ないため。過ぎたフレームは
;   割り込みが数えるので、絵を作る時間が変わっても、乱数の数えはずれない（看板が降り始める時刻だけが変わる）。
;
; 時刻の決まり：
;   ・BootTick と Random は、画面を消して絵を作っている間の分も、過ぎたフレームの数だけ呼ぶ。
;     ゲームへ渡す時に残る数え（$80・$A1・$B1）と乱数（$60〜$7F）を、本物と同じにするため。
;   ・ディスクが入った後の作り直しの 4 フレームも、BOOT_LEFT の 52 から引く（W_HAVE で）。読み込みの始まりは遅れない。
;   ・色は垂直帰線の間に書く（screen.asm の頭の「守る事」）。
; RAM：ゼロページの $10〜$5F（$27〜$2F は四角と言葉を書く処理の作業用、$5F は絵を送る処理の値）と、BootTick が減らす数え（$82・$83・$93・$81・$91・$A1・$B1・$A4・$A5）を使う。
;   後片付けは要らない（部分 boot が、読み込みの前に $10〜$5F と $81〜$F8 を片付ける。ただし $A1・$B1 は片付けない。本物でも猫と犬の役の数えに使われ、
;   残った値がゲームへ渡る）。
; ============================================================================

; ---- 作業用の RAM ------------------------------------------------------------
; 絵を作る間だけ使う物
W_PLANE         = $10           ; $10〜$13：4 枚の面の今の 8 ドット
W_SYM           = $14           ; 今の記号の、4 枚の面のビット
W_RUN           = $15           ; 今の記号の残りのドット数
W_PTR           = $16           ; $16/$17：読んでいる絵のデータの番地
W_OFF           = $18           ; その中の位置
W_PART          = $19           ; 読んでいる部分の番号（0〜7＝猫、8〜15＝犬）
W_BIT           = $1A           ; 左右に反転している 1 バイト（WaitCorners）
W_LEFT          = $1B           ; 読んでいる部分の、残りのドット数（1 つの部分は 192）
W_BUF           = $1C           ; 読みかけの 1 バイト。使っていないビットの後ろに、終わりの印の 1 がある
W_ABOVE         = $40           ; $40〜$4F：すぐ上の段の 16 ドット（4 枚の面のビットの形）。後で猫と犬の値になる
; 画面を出している間に使う物
W_PAL           = $20           ; $20〜$26：看板と支えの色 7 つ。後ろから順に $3F01〜$3F07 へ書く（$20＝ランプ … $25＝枠、$26＝板）
W_TIME          = $30           ; $30〜$32：曲の 3 つの音の、今の音符の残りのフレーム
W_POS           = $33           ; $33〜$35：次に読む音符の位置
W_AGE           = $36           ; $36〜$38：音符が鳴り始めてからのフレーム。ビット 7＝休み
W_REG           = $39           ; 音のレジスターの $4000 からの離れ
W_TMP           = $3A
W_COLOR         = $3C           ; 看板の色の数え。点滅の間だけ 1 フレームに 1 増える。ビット 1・2 が色の番号（2 フレームごとに次の色）
W_FLOOR         = $3D           ; 横線を書き終わるまでの残りのフレーム
W_CLOCK         = $3E           ; 看板の言葉の点滅の数え
W_TURN          = $1D           ; 次にスイッチを押すのは、0＝猫（点灯させる）、$10＝犬（消灯させる）
W_STAR          = $1C           ; 次に色を替える星の、下書きの中の位置
W_HAVE          = $1F           ; ディスクが入ってからのフレーム（見つけたフレームが 1、無い間は 0）。WaitIrq が数える
W_DEBT          = $1D           ; 絵を作る間と作り直す間に過ぎて、まだ数えと乱数を進めていないフレーム（W_TURN と同じ番地。使う時が重ならない）
W_PET           = $1E           ; 今スプライトを並べている方（0＝猫、$10＝犬）
; 猫と犬：1 匹に 16 バイト。X＝0 が猫（$3F〜$4E）、X＝$10 が犬（$4F〜$5E）。
; P_GONE から P_OAM までは、スプライトを並べる処理 UploadObject（input_obj.asm）が読む表の形そのまま。
P_AIR           = $3F           ; 0＝地面、$FF＝今跳ぶと決めた、ほか＝跳んでいる
P_GONE          = $40           ; 0＝画面に出ている、$80＝画面の外で待っている
P_Y             = $41           ; 縦の位置（絵の上の端。スプライトは、この 1 つ下の線から出る）
P_YF            = $42           ; 縦の位置の端数（1/256 ドット）
P_X             = $43           ; 横の位置（絵の左の端）
P_XF            = $44           ; 横の位置の端数（1/4 ドット。0〜3）
P_FRAME         = $45           ; コマの番号×2（0＝足を開く、2＝立つ、4＝足が交わる、6＝跳ぶ）。1 を足すと重ねる方の絵
P_TILE          = $47           ; スプライトの絵の始まりの番号（$46 は 0。「絵の並びの表は使わず、番号が続いている」の印）
P_DIR           = $48           ; 向き。0＝右、$10＝左（左右反転の印）
P_COLOR         = $49           ; 色の組
P_SIZE          = $4A           ; 大きさ（縦 3 枚・横 2 枚）
P_OAM           = $4B           ; 下書きの中の位置
P_VY            = $4C           ; 縦の速さ（下が正）
P_VYF           = $4D           ; 縦の速さの端数（1/256 ドット）
P_SPEED         = $4E           ; 横の速さ（1/4 ドット単位。右が正）
CAT             = 0
DOG             = $10
; BootTick が減らす数え（番地は本物と同じ）
P_WAIT          = $81           ; $81＝猫、$91＝犬：次の行動を決めるまでのフレーム
T_LAMP          = $82           ; ランプの色を替えるまでのフレーム
T_FLASH         = $83           ; 看板が 4 色で点滅する、残りのフレーム
T_DARK          = $93           ; 消灯の残りのフレーム（T_FLASH＋DOG。押した方の番号で書き分ける）
P_AWAY          = $A1           ; $A1＝猫、$B1＝犬：画面へ出て来るまでの時間（10 フレーム単位。始めの値は部分 boot が入れる）
T_LONG          = $A4           ; 長い点滅の残り（10 フレーム単位）
T_CHASE         = $A5           ; 猫が犬を追いかけている残り（10 フレーム単位）

; ---- 決まった値 ---------------------------------------------------------------
WAIT_FALL       = 168           ; 看板が降りるフレーム数＝縦のスクロールの始まりの値（1 フレームに 1 ドット）
WAIT_TILE       = KANA_FIRST+KANA_INSERT        ; 看板の部品を置く、背景の絵の番号（仮名 16 個のすぐ後ろ。64）
WAIT_LINE1      = 10*8          ; 看板の言葉の上の行（段 10）
WAIT_LINE2      = 12*8          ; 下の行（段 12）
; 絵を作る間に、1 フレームに 1 回ディスクを調べるタイマー（WaitBlank・WaitIrq）
WAIT_CHECK_AT   = 4393          ; タイマーを動かしてから、1 回目に調べるまでのサイクル。本物が調べる時刻（NMI から約 4,535 サイクル。2026-12-27 に測った）に合わせた値
WAIT_CHECK_EVERY = 29779        ; 2 回目からの間隔−1。1 フレームは 29,780.67 サイクル
WAIT_REMAKE_DELAY = 12          ; 起動の画面を作り直す前の待ち（Delayms の数。1 が 1,790 サイクル）。色を書く間を帰線に合わせる
WAIT_FLASH_FIRST = 228          ; 始めの点滅の長さ（看板が降りる 168 フレームと、止まってからの 60 フレーム）。色を替えるのは、これより 1 回少ない
; 猫と犬の値（どれも、本物の仕組みを調べた数）
PET_GROUND      = 184           ; 床に立った時の縦の位置（床の線は 208＝184＋24）
PET_CENTER      = 120           ; 真ん中。スイッチの下
PET_OUT         = 248           ; 横の位置がここから先なら、画面の外
PET_PUSH        = 164           ; 跳んでいる間、縦の位置がこれより小さい（高い）と、スイッチを押している
PET_WALK        = 4             ; 歩く速さ（1 フレームに 1 ドット）
PET_BACK        = 1             ; 左を向いたまま、右へ後ずさりする速さ（4 フレームに 1 ドット）
PET_RUN         = 7             ; 犬が、下りた後に走り去る速さ（1.75 ドット）
PET_CHASE       = 8             ; 追いかける・逃げる速さ（2 ドット）
PET_REACH       = 25            ; 猫と犬の間がこれより縮まったら、追いかけが始まる（ドット）
PET_CHASE_TIME  = 48            ; 追いかけの長さ（10 フレーム単位）
PET_CHASE_ROUND = 32            ; 追いかけの残りがこれ以上の間は、画面の端で消えずに、反対側から出て来る
WAIT_TEXT_OFF   = 45             ; 看板の言葉を消す時の、W_CLOCK の下 6 ビット。本物を動かして測った消える時刻（電源から 265＋64 の倍数のフレーム）に合わせた値
WAIT_FLOOR_WAIT = 14            ; 看板が止まってから、横線を書き始めるまでのフレーム
WAIT_FLOOR_STEPS = 4            ; 横線は 2 段ずつ、4 回に分けて書く
STAR_OAM        = $70           ; 星のスプライトの始まり（下書きの中の位置）。猫と犬の 24 個（$00〜$2F・$40〜$6F）の後ろの 36 個。本物は 52 個だが、猫と犬に色を重ねて倍の数を使うので、続けて置けるのはここまで
STAR_TILE       = 96            ; 星の絵の番号（猫と犬の 96 枚のすぐ後ろ。PPU の $0600）
STAR_Y_SEED     = $E653         ; 星の始めの縦と横の位置に使う、この BIOS の中のバイト。36 個が画面にかたよらずに散る所を、道具で探した。
STAR_X_SEED     = $E67A         ;   どちらも disk_low.asm の処理が置いてある所（中身が変わると、星の始めの位置と色が変わるだけで、ほかに影響は無い）

; ---------------------------------------------------------------- 画面の流れ

; WaitScene：ディスクが入るまで、ここで回り続ける。壊す物：A・X・Y・$00〜$0C・$10〜$5F・$0200〜$02FF・
;   $FC（0 に戻す）・BootTick が進める数え（$80〜$B1）・乱数の列（$60〜$7F）
        .segment WaitSceneSeg
WaitScene:
        JSR BootDiskCheck       ; 1 つ前に調べた後で入れられていたら、この画面は作らない（電源のすぐ後に入れた時に、読み込みが遅れないように）
        BNE .build
        RTS

.abort: JMP .remake             ; 絵を作る途中でディスクが入った（分岐では届かないので、ここを通る）

.build:
        LDA GAME_IRQ            ; タイマーの割り込みの行き先に使う $DFFE・$DFFF の、元の値を取っておく（最後に戻す。ゲームへ残さない）
        PHA
        LDA GAME_IRQ+1
        PHA
        LDA #0
        STA W_HAVE
        STA W_DEBT
        JSR WaitBlank           ; 帰線を待ってから消す。カードが動いている途中で抜かれた時に、画面が途中で切れて見えないように
        JSR BootAudio           ; ディスクを見つけた時の音の途中で抜かれたら、ここで止める
        JSR WaitDraw            ; 看板を $2000 の画面に（横線は、看板が止まってから書く）、猫と犬と星をスプライトの絵に置く
        TAY                     ; 0＝絵を全部置いた、0 以外＝途中でやめた。W_HAVE を見直すと、その間に抜かれた時に、描きかけの絵のまま進んでしまう
        LDX #$40                ; $20〜$5F を 0 にする（絵を置く処理が作業用に使った後なので、ここでする）
        LDA #0
.zero:  STA $1F,X
        DEX
        BNE .zero
        TYA                     ; 絵を作っている途中で入れられていたら、残りは作らず、起動の画面の作り直しへ進む
        BNE .abort
        JSR HideSprites
        LDX #STAR_OAM           ; 星 36 個を散らばらせる。背景の後ろ側なので、看板には隠れる
        STX W_STAR              ; 色を替えるのも、最初の星から。0 から始めると、作り直した時に、画面に残っている猫と犬の色を書き換えてしまう
.star:  LDA STAR_Y_SEED-STAR_OAM,X
        STA OAM_BUF,X
        LDA #STAR_TILE
        STA OAM_BUF+1,X
        LDA STAR_X_SEED-STAR_OAM,X
        STA OAM_BUF+3,X
        AND #$03                ; 始めの色の組は、横の位置の下 2 ビットで決める
        ORA #$20                ; 背景の後ろ側
        STA OAM_BUF+2,X
        INX
        INX
        INX
        INX
        BNE .star
        JSR WaitCatchUp         ; ここまでに過ぎたフレームの分だけ、数えと乱数を進める
        BIT PPUSTATUS           ; 絵を作る間に立った帰線の印を消す（残っていると、次の VINTWait がすぐ戻る）
        JSR VINTWait
        JSR VramStructWrite     ; 色（帰線の間に書き終わる）と、続けて看板の辺・属性。まだ画面は消えている。看板と支えの色は、下で毎フレーム書く
        .dw WaitPalette
        JSR WaitSync            ; このフレームの分を調べ終わるまで待ち、タイマーを止めて、残りの数えと乱数を進める
        LDA W_HAVE              ; 終わりの数フレームの間に入れられていたら、この画面は見せない
        BNE .abort
        LDX #WaitInitEnd-WaitInit-2     ; 始めの値（0 でない物だけ）を、表の「番地・値」の組で入れる
.init:  LDY WaitInit,X
        LDA WaitInit+1,X
        STA $0000,Y
        DEX
        DEX
        BPL .init
        JSR WaitLamp            ; 1 フレーム目の色を決めておく
.frame: JSR VINTWait
        JSR SpriteDMA
        LDX #$3F                ; 看板・支え・ランプの色（$3F01〜$3F07）
        LDA #$01
        JSR SetPpu
        LDX #6
.color: LDA W_PAL,X
        STA PPUDATA
        DEX
        BPL .color
        JSR WaitText            ; 看板の言葉
        LDA SCROLL_Y            ; 看板が止まったら、上下の横線を 1 フレームに 2 段ずつ、下から書く（本物は 3 フレームで書く）
        BNE .floor_done         ;   降りている間に書くと、画面全体のスクロールで横線も一緒に動いてしまう
        LDY W_FLOOR
        BEQ .floor_done
        DEY
        STY W_FLOOR
        CPY #WAIT_FLOOR_STEPS   ; 始めの 14 フレームは待つだけ
        BCS .floor_done
        LDX WaitFloorHigh,Y
        LDA WaitFloorLow,Y
        JSR SetPpu
        LDA #WAIT_TILE+WAIT_FLOOR
        LDX #64
.floor: STA PPUDATA
        DEX
        BNE .floor
.floor_done:
        JSR SetScroll
        JSR EnPFObj
        JSR WaitTick
        JSR WaitMusic
        JSR WaitPets
        JSR WaitStars
        JSR WaitLamp
        LDA SCROLL_Y
        BEQ .check
        DEC SCROLL_Y            ; 看板を 1 ドット降ろす
.check: JSR BootDiskCheck       ; 無い間は、BOOT_LEFT を 52 に戻し続ける。W_HAVE は 0 のまま
        BNE .frame              ; 無い（Z＝0）

; ---- ディスクが入った：音を止め、起動の画面を作り直す
        STA W_DEBT              ; A＝0
        INC W_HAVE              ; 0 → 1
.remake:
        JSR WaitCatchUp         ; 途中でやめた時に、たまっている分（最大 17 フレーム）を進める。ほかの道では 0 なので何もしない
        LDA #0
        STA SCROLL_Y
        JSR BootAudio           ; 音のレジスターを、起動の用意の段と同じ値に戻す（boot.asm）
        JSR WaitBlank
; この画面だけで使った VRAM の絵を 0 に戻す（$0100〜$06FF と $1300〜$15FF）。
; 理由：本物はこの範囲に書かないので、電源を入れた時の値（エミュレーターではふつう 0）がゲームへ渡る。VRAM の絵を全部は書かない
;   ゲームで、猫と犬や看板の部品が出ないように、0 にしておく。
;   $0000〜$012F と $15A0〜 は、下の MakeBootScreen が書き直す。$1000〜$128F（読み込みの間に見える文字の絵）には触らない。
        LDA #>$0100
        LDX #0
        LDY #6                  ; 256 バイト×6
        JSR VramFill
        LDA #>$1300             ; X は 0 のまま
        LDY #3                  ; 256 バイト×3
        JSR VramFill
        LDY #WAIT_REMAKE_DELAY  ; MakeBootScreen は、終わりの約 440 サイクルで色を書く。それが 3 つ後の帰線に入るように待つ
        JSR Delayms
        JSR MakeBootScreen
        JSR WaitSync            ; 作り直しは帰線の中で終わる。このフレームの分を調べるまで待ち、過ぎた 4 フレームの数えと乱数を進める
        PLA                     ; $DFFE・$DFFF を元に戻す
        STA GAME_IRQ+1
        PLA
        STA GAME_IRQ
        LDA #BOOT_FRAMES        ; 残りの周を、入ってから過ぎたフレームの分だけ減らす
        SEC
        SBC W_HAVE
        STA BOOT_LEFT
        JMP WaitScene           ; 作り直しの間に抜かれていたら、起動の画面を見せずに、この画面を作る所へ戻る。入っていれば、そこで RTS する
        .endsegment

; WaitBlank：垂直帰線を待って画面を消し、1 フレームに 1 回ディスクを調べるタイマーを動かす。壊す物：A
; 本物は、ディスクが無い間も 1 フレームに 1 回、同じ時刻に $4032 を読む。絵を作る処理は何フレームもかかるので、割り込みで同じ事をする。
; 理由は 2 つ：
;   ・いつ入れても、読み込みが本物と同じフレームに始まるように（入れたフレームが分かるので、作り直しにかかった分を後で引ける）。
;   ・MAME は、電源を入れてから 51 回目に $4032 を読んだ時に「ディスクが有る」に変わる（2026-12-27 に測った）。回数が本物より少ないと、
;     ゲームの始まりが遅れる。
        .segment WaitBlankSeg
WaitBlank:
        BIT PPUSTATUS           ; 古い帰線の印を消す（残っていると、次の VINTWait がすぐ戻る）
        JSR VINTWait
        LDA #<WaitIrq
        STA GAME_IRQ
        LDA #>WaitIrq
        STA GAME_IRQ+1
        LDA #$C0                ; IRQ の行き先＝($DFFE)
        STA IRQ_MODE
        LDA #<WAIT_CHECK_AT
        STA TIMER_LOW
        LDA #>WAIT_CHECK_AT
        STA TIMER_HIGH
        LDA #$03                ; 動かす＋繰り返す
        STA TIMER_CTRL
        LDA #<WAIT_CHECK_EVERY  ; 動かした後に書くと、2 回目から効く
        STA TIMER_LOW
        LDA #>WAIT_CHECK_EVERY
        STA TIMER_HIGH
        CLI                     ; VINTWait は、割り込みを禁じた形で戻る
        JMP DisPFObj
        .endsegment

; WaitIrq：タイマーの割り込み。ディスクを調べて、W_HAVE と W_DEBT を数える。壊す物：無し
; 時間：CPU の受け付け（7）と IrqEntry（14）を入れて、有る時 57、無い時 63。3 の倍数にするのは、VINTWait の待ち（1 周 3 サイクル）の途中で
;   呼ばれても、待ちを抜ける時刻が変わらないように
        .segment WaitIrqSeg
WaitIrq:
        .onepage WaitIrq, .in
        PHA
        LDA FDS_STATUS          ; タイマーの割り込みを消す
        INC W_DEBT
        INC W_HAVE
        LDA FDS_DRIVE           ; ビット 0 が 1 なら、ディスクが無い
        LSR A
        BCC .in
        LDA #0
        STA W_HAVE
        NOP
.in:    PLA
        RTI
        .endsegment

; WaitSync：このフレームの分をディスクが調べられるまで待ち、タイマーを止めて、WaitCatchUp へ続く。壊す物：A・X・Y・$00
; 呼ぶ時：垂直帰線から、調べる時刻（約 4,535 サイクル後）までの間。$4020・$4021 は、本物が書かないので 0 に戻しておく。
        .segment WaitSyncSeg
WaitSync:
        CLI                     ; 前の VINTWait が禁じたままなので
        LDA W_DEBT
.same:  CMP W_DEBT
        BEQ .same
        SEI
        LDA #0
        STA TIMER_CTRL
        STA TIMER_LOW
        STA TIMER_HIGH
        LDA #$80                ; IRQ の行き先を、起動の時の値に戻す
        STA IRQ_MODE
; WaitCatchUp：W_DEBT の分だけ、数えと乱数を進める。進めている間に割り込みが増やした分も進める。壊す物：A・X・Y・$00
WaitCatchUp:
        LDA W_DEBT
        BEQ .end
        JSR WaitTick
        DEC W_DEBT
        BPL WaitCatchUp         ; いつも飛ぶ（多くて 21）
.end:   RTS
        .endsegment

; WaitTick：フレームの数えと乱数の列を 1 つ進める（boot.asm の BootFrame の 1 周と同じ）。壊す物：A・X・Y・$00。進める物：$60〜$7F・$80〜$B1
        .segment WaitTickSeg
WaitTick:
        JSR BootTick
        LDX #BOOT_RANDOM
        LDY #$20
        JMP Random
        .endsegment

; ---------------------------------------------------------------- 絵を置く

; WaitDraw：看板の画面と、猫と犬のスプライトの絵を PPU に置く。画面を消して呼ぶ。
; 書く VRAM：$0000〜$060F（猫と犬 8 コマ×12 枚と、星 1 枚）、$1300〜$166F（仮名 16 個と看板の部品 39 個）、$2000〜$23FF。
;   $1000〜$128F（ゲームの読み込みの間に見える文字の絵）と $16D0（何も無い絵）と $2800 の画面には触らない。
;   $15A0 から後ろは起動の画面の部品と重なるが、ディスクが入った時に MakeBootScreen が全部書き直す。
        .segment WaitDrawSeg
WaitDraw:
        LDX #ART_BASE_BOOT+ART_BLANK
        JSR ClearScreen
        LDX #>($1000+16*KANA_FIRST)
        LDA #<($1000+16*KANA_FIRST)
        JSR SetPpu
        LDA #$FF                ; 仮名を、看板の板の色（1）の上に白（3）で出す形で送る。戻ってから WaitScene が 0 に戻す
        STA GLYPH_BACK
        LDA #KANA_INSERT        ; 言葉に要る 16 個
        JSR SendKana
        LDX #>WaitTiles         ; 看板・床・支えの部品
        LDY #<WaitTiles
        JSR SetSrc
        JSR MoreTiles
        JSR WaitCorners         ; 看板の角の残り 3 つと、右と下の辺
        LDX #>WaitRects         ; 看板・支えを並べる。看板の言葉は、WaitText が後から書く
        LDY #<WaitRects
        JSR DrawWaitRects
        LDX #0                  ; 続けて、猫と犬をスプライトの絵 0 番から置く（DrawPetTiles は、X＝0 で始まる事を使う）
        TXA
        JSR SetPpu
        ; 続けて DrawPetTiles へ流れ込む

; DrawPetTiles：縮めた猫と犬の絵を戻して、8 コマ（96 枚）を今の PPU の番地から置く。続けて、星の絵 1 枚も置く。
; データの形：「記号の番号 3 ビット＋続く長さ」か「1 段上の写しの長さ」（art/gen_wait.py の runs）。左上から右へ、16 ドットで次の段。
;   192 ドットで次の部分へ移る。
; 1 つの記号が 4 枚の面のビットになる：ビット 0・1＝下のスプライト（オレンジ・白・黒。色の番号は猫と犬で違う。WaitPalette）、ビット 2・3＝重ねるスプライト。
; 1 コマ（12 枚）を $0200 からの 256 バイトに組み、まとめて送る。並び：下のスプライト 6 枚、重ねるスプライト 6 枚。6 枚の中は、
;   左の列の上から 3 枚、右の列の上から 3 枚（UploadObject が並べる順）。組む所の位置の意味：ビット 7＝重ねる方、6＝右の列、
;   4・5＝縦の段（0〜2）、3＝色の面、0〜2＝升の中の段。縦の段が 3 の所（16 バイトずつ）は使わないので、送らずに飛ばす。
; 受け取る物：X＝0　壊す物：A・X・Y・$10〜$1C・$40〜$4F・$0200〜$02FF
DrawPetTiles:
        .onepage .byte, .again  ; ページをまたぐと、1 コマが約 730 サイクル延びて、絵を作るフレームの数が変わる（看板が降り始める時刻が本物とずれる）
        LDA #$FF                ; 部分の番号は、次へ移る時に 1 足して 0 から始まる
        STA W_PART              ; X＝組む所の位置。0 で呼ばれ、コマを送り終わると、また 0 になる
        STX W_RUN               ; この 2 つが 0 なので、すぐ「次の部分へ移る」に入る
        STX W_LEFT
.byte:  LDA #1                  ; 8 ドット目に、4 枚目の面からこの 1 が C へ出る（ドットを数える代わり）
        STA W_PLANE+3
.dot:   LDA W_RUN
        BNE .same               ; 同じ並びの続き
        LDA W_LEFT
        BNE .token
        INC W_PART              ; 次の部分（上半分・下半分）へ
        LDY W_PART
        LDA PetLow,Y
        STA W_PTR
        LDA PetHigh,Y
        STA W_PTR+1
        LDA #192
        STA W_LEFT
        STA W_SYM               ; ビット 7 が 1＝「写しのすぐ後」と同じ扱い。部分の頭は、必ず記号から始まる
        ASL A                   ; $80＝印だけで、ビットは残っていない
        STA W_BUF
        ASL A                   ; 0
        STA W_OFF
.token: BIT W_SYM
        BMI .symbol             ; 写しの後は必ず記号なので、見分けるビットは無い
        JSR PetBit
        LDA #$80                ; 1＝すぐ上の段の写し
        BCS .set
.symbol:
        LDA #$20                ; 記号の 3 ビットを読む。この 1 が 3 回目に C へ出たら終わり
.code:  JSR PetBit
        ROL A
        BCC .code
        EOR W_PART              ; 下 3 ビット＝記号、ビット 3＝犬かどうか（部分の番号のビット 3）
        AND #7
        EOR W_PART
        TAY
        LDA PetBits,Y
.set:   STA W_SYM
        LDA #1                  ; 長さ：「続く」印の 1 が来る間、次の 1 ビットを下に足していく
.length:
        JSR PetBit
        BCC .got
        JSR PetBit
        ROL A
        BNE .length             ; いつも 0 でない
.got:   STA W_RUN
.same:  DEC W_RUN
        DEC W_LEFT
        LDA W_LEFT              ; 残りのドット数の下 4 ビット＝桁（右から数えた番号）
        AND #15
        TAY
        LDA W_SYM
        BPL .new
        LDA W_ABOVE,Y           ; 写し：同じ桁の、1 つ上の段のドット
.new:   STA W_ABOVE,Y
        LSR A
        ROL W_PLANE
        LSR A
        ROL W_PLANE+1
        LSR A
        ROL W_PLANE+2
        LSR A
        ROL W_PLANE+3
        BCC .dot
        LDA W_PLANE             ; 8 ドットそろった。下のスプライトの 2 面と、重ねるスプライトの 2 面へ
        STA OAM_BUF,X
        LDA W_PLANE+1
        STA OAM_BUF+8,X
        LDA W_PLANE+2
        STA OAM_BUF+128,X
        LDA W_PLANE+3
        STA OAM_BUF+136,X
        TXA                     ; 左の列と右の列を入れ替える
        EOR #64
        TAX
        AND #64
        BNE .again              ; .byte には分岐が届かないので、下の JMP を通る
        INX                     ; 次の段
        TXA
        AND #8
        EOR #8
        BNE .again
        TXA                     ; 8 段そろったら、色の面 1 の 8 バイトを飛ばして、次の升へ。C＝1 なので 8 足す
        ADC #7
        TAX
        CPX #48
        BNE .again
        LDX #0
.send:  TXA
        AND #$30
        CMP #$30
        BEQ .skip
        LDA OAM_BUF,X
        STA PPUDATA
.skip:  INX
        BNE .send
        LDA W_HAVE              ; 1 コマ（約 1.7 フレーム）ごとに見る。ディスクが入っていれば打ち切る（WaitScene の .abort）。X は 0 のまま
        BNE .quit
        LDA W_PART              ; 0〜15 の 16 個（8 コマ）で終わり
        CMP #15
        BEQ .end
.again: JMP .byte
.end:   LDX #16                 ; 続けて星の絵を 1 枚：上から 4 段目の、左から 4 ドット目だけが色 2
.star:  LDA #0
        CPX #5                  ; X が 8〜1 の間が色の面 1。その 4 段目
        BNE .plain
        LDA #$10
.plain: STA PPUDATA
        DEX
        BNE .star
.quit:  RTS                     ; 返す物：A＝0（全部置いた。Z＝1）、0 以外（途中でやめた）
        .endsegment

; DrawWaitRects：この画面の部品で、四角を並べる。受け取る物：X・Y＝並べ方の番地　壊す物：A・X・Y・$27〜$2F
; TILE_BASE は、言葉を書く処理（WriteWord）の作業用と同じ番地なので、毎回入れ直す。
        .segment DrawWaitRectsSeg
DrawWaitRects:
        LDA #WAIT_TILE-WAIT_FIRST_PART
        STA TILE_BASE
        JMP DrawRects
        .endsegment

; WaitStars：星を動かす。本物と同じで、4 フレームごとに全部が 1 ドット上がり（上の端を越えると下から出る）、
;   色の組は、1 フレームに 3 個ずつ順に替える（1 個は 12 フレームごと。白・赤・黒・茶の順。本物は 13 フレームごと）。
; 毎フレーム 1 回、WaitPets の後に呼ぶ。壊す物：A・X・Y・W_STAR・$0270〜$02FF
        .segment WaitStarsSeg
WaitStars:
        LDX W_STAR
        LDY #3
.color: INC OAM_BUF+2,X         ; 色の組は下 2 ビット。上へあふれた分は消す（ビット 5＝背景の後ろ側は残す）
        LDA OAM_BUF+2,X
        AND #$23
        STA OAM_BUF+2,X
        INX
        INX
        INX
        INX
        BNE .next
        LDX #STAR_OAM           ; 最後まで行ったら、最初の星へ戻る
.next:  DEY
        BNE .color
        STX W_STAR
        LDA W_CLOCK             ; 毎フレーム 1 増える数えの下 2 ビットが 0 の時だけ動かす
        AND #3
        BNE .end
        LDX #STAR_OAM
.move:  DEC OAM_BUF,X
        INX
        INX
        INX
        INX
        BNE .move
.end:   RTS
        .endsegment

; WaitLamp：スイッチが押されたかを見て、次のフレームに書く看板の色（W_PAL）を決める。毎フレーム 1 回、WaitPets の後に呼ぶ（始めの 1 回だけは、画面を出す前に呼ぶ）。
; 流れ：
;   ・点滅の残りがある：2 フレームごとに次の色へ。次に押すのは犬（長い点滅の間だけは、猫のまま＝猫が跳び続ける）。
;   ・消灯の残りがある：板は黒、枠と字は青、支えは暗い灰色と暗い青。次に押すのは猫。
;   ・どちらも無い：色はそのまま残る。跳んでいる方がスイッチの高さにいれば、猫なら点滅、犬なら消灯を 8 フレーム始める
;     （まだ高い所にいれば、終わった時にまた 8 フレーム）。乱数が 24／256 なら、長い点滅になる。
;     点灯している間は、ランプを 8 フレームごとに赤と黒に替える。
; 壊す物：A・X・Y
WAIT_PUSH       = 8             ; 1 回押した時の、点滅か消灯の残りの始めの値。押したフレームは色を替えないので、点滅の色が替わるのは 1 回少ない。長い方も同じ
WAIT_PUSH_LONG  = 32            ; 長い点滅の間に押した時
WAIT_LONG       = 8             ; 長い点滅の長さ（10 フレーム単位）
WAIT_LONG_ODDS  = 24            ; 長い点滅になる割合（256 のうち）
        .segment WaitLampSeg
WaitLamp:
        LDA T_FLASH
        BNE .flash
        LDA T_DARK
        BNE .dark
        TAX                     ; 0＝猫から
.pet:   LDY P_Y,X
        CPY #PET_PUSH
        BCS .low
        LDA #WAIT_PUSH_LONG
        LDY T_LONG
        BNE .push
        LDA #WAIT_PUSH
        LDY BOOT_RANDOM+5
        CPY #WAIT_LONG_ODDS
        BCS .push
        STA T_LONG              ; A＝8＝WAIT_LONG
        LDA #WAIT_PUSH_LONG
.push:  STA T_FLASH,X           ; 犬なら T_DARK
.low:   TXA
        EOR #DOG
        TAX
        BNE .pet
        LDA W_TURN              ; 0＝消灯中か、長い点滅の途中
        BEQ .end
        LDA T_LAMP
        BNE .end
        LDA #8
        STA T_LAMP
        LDA W_PAL
        EOR #$16^$0F            ; 赤と黒を入れ替える
        STA W_PAL
.end:   RTS
.flash: LDA W_COLOR             ; 足す前の値を使う（始まりの色のずれを本物に合わせてある。点滅が終わった時に残る色が決まる）
        INC W_COLOR
        AND #6
        TAX
        LDA WaitSignColors,X
        STA W_PAL+6             ; 板
        LDA WaitSignColors+1,X
        STA W_PAL+5             ; 枠
        LDX #4                  ; 点灯の、残りの 5 つ
        LDY #11
        LDA T_LONG              ; 0 なら次は犬
        BNE .cat
        LDA #DOG
        BNE .turn
        .nofall
.dark:  LDX #6                  ; 消灯の色は 7 つとも表にある
        LDY #6
.cat:   LDA #CAT
.turn:  STA W_TURN
.copy:  LDA WaitSignRest,Y
        STA W_PAL,X
        DEY
        DEX
        BPL .copy
        RTS
        .endsegment
        .segment WaitSignRestSeg
WaitSignRest:
        .db $01, $02, $00, $0F, $21, $01, $0F   ; 消灯：ランプ、支えの 2 色、（使わない）、線と字、枠、板
        .db $16, $10, $00, $0F, $30             ; 点灯：ランプ、支えの 2 色、（使わない）、白い線と字
        .endsegment

; WaitText：看板の言葉を点滅させる。64 フレームのうち、上の行は 18 フレーム、下の行は 19 フレーム消えている（1 行ずつ書くため。始めの 1 回だけは、看板がまだ画面の外にある間に書く）。帰線の間に、毎フレーム 1 回呼ぶ。
; 壊す物：A・X・Y・$27〜$2F
        .segment WaitTextSeg
WaitText:
        LDA W_CLOCK
        INC W_CLOCK
        AND #$3F
        BEQ .line2              ; 1 フレームに 1 行ずつ書く（2 行続けて書くと、帰線の間に終わらず、画面が乱れて字も抜ける）
        CMP #WAIT_TEXT_OFF
        BEQ .hide
        CMP #WAIT_TEXT_OFF+18   ; 63。上の行はここ、下の行は次のフレーム（0）
        BNE .end
        LDA #WCard-Words        ; 「ディスクカードを」
        LDY #WAIT_LINE1
        BNE .write              ; いつも 0 でない
        .nofall
.line2: LDA #WInsert-Words      ; 「いれてください」
        LDY #WAIT_LINE2
.write: JMP WriteWord
.hide:  LDX #>(WaitRects+WAIT_TEXT_RECT)
        LDY #<(WaitRects+WAIT_TEXT_RECT)
        JMP DrawWaitRects
.end:   RTS
        .endsegment

; WaitCorners：看板の辺（4 枚）と左上の角（4 枚）の 128 バイト（最後の 1 バイトは読まずに複製）を PPU から読み戻し、反転して、残りの辺と角を作る。
;   角は 3 通りの反転で、右上・左下・右下になる。辺は、両方を反転した物が右の辺と下の辺になる（ほかの 2 通りは使わない）。
; 位置（0〜127）の意味：ビット 6＝角の方、5＝下の升、4＝右の升、3＝色の面、0〜2＝升の中の段。だから、左右の反転はビット 4、上下の反転は
;   ビット 5 と 0〜2 を逆にするだけで済む（左右の時は、1 バイトの中のビットの順番も逆にする）。
; 書く先は、データで持つ部品のすぐ後ろ。壊す物：A・X・Y・$1A・$3A・$0200〜$027F
WAIT_EDGE_AT    = $1000+16*(WAIT_TILE+WAIT_EDGE)
        .segment WaitCornersSeg
WaitCorners:
        LDX #>WAIT_EDGE_AT
        LDA #<WAIT_EDGE_AT
        JSR SetPpu
        LDX #0
        LDA PPUDATA             ; 番地を入れた後の最初の読みは、前の値が出るので捨てる
.read:  LDA PPUDATA
        STA OAM_BUF,X
        INX
        CPX #127
        BNE .read
        STA OAM_BUF+127         ; 最後の 1 バイトは、1 つ前と同じ値（gen_wait.py が確かめる）。読まないので、PPU の番地がちょうど書く先になる
        LDY #2                  ; 2＝右上、1＝左下、0＝右下
.corner:
        LDX #0
.byte:  STX W_TMP
        TXA
        EOR WaitFlip,Y
        TAX
        LDA OAM_BUF,X
        CPY #1
        BEQ .put                ; 左下は、左右の反転が要らない
        STA W_BIT
        LDX #8
.mirror:
        LSR W_BIT               ; 右の端のビットから出して、
        ROL A                   ; 左へ詰めていく
        DEX
        BNE .mirror
.put:   STA PPUDATA
        LDX W_TMP
        INX
        BPL .byte
        DEY
        BPL .corner
        RTS
        .endsegment
        .segment WaitFlipSeg
WaitFlip:
        .db 16+39, 39, 16       ; 逆にするビット：右下・左下・右上
        .endsegment

; PetBit：絵のデータから 1 ビット読む。返す物：C＝読んだビット　保つ物：A・X　壊す物：Y
; W_BUF を左へ 1 つ動かして 0 になったら、出て来た 1 は終わりの印なので、次のバイトを読む（印の 1 を下から入れ直す）。
        .segment PetBitSeg
PetBit: ASL W_BUF
        BNE .end
        PHA
        LDY W_OFF
        INC W_OFF
        LDA (W_PTR),Y
        ROL A
        STA W_BUF
        PLA
.end:   RTS
        .endsegment

; ---------------------------------------------------------------- 曲

; WaitMusic：曲を 1 フレーム進める。矩形波 2 つと三角波。毎フレーム 1 回呼ぶ。終わったら何も鳴らさない（くり返さない）。
; データの形：1 バイト＝音の高さの番号×16＋長さ（1 が 7 フレーム）。0＝終わり。壊す物：A・X・Y・$30〜$3A（曲の進み）
; 音量：矩形波は、鳴り始めから少したつと 1 だけ下がる。どの音も、最後の 1 フレームは音を切って、次の音との境目を出す。
        .segment WaitMusicSeg
WaitMusic:
        LDX #2                  ; 2＝三角波、1＝矩形波 2、0＝矩形波 1
.voice: TXA
        ASL A
        ASL A
        STA W_REG               ; レジスターは 4 つおき（$4000・$4004・$4008）
        LDA W_TIME,X
        BNE .play
        STA W_AGE,X             ; A＝0
        LDY W_POS,X             ; 次の音符
        LDA WaitSong,Y
        BEQ .next               ; 終わり。前の音は最後のフレームで切ってあるので、何もしなくてよい
        INC W_POS,X
        PHA
        AND #$0F
        STA W_TMP
        ASL A
        ASL A
        ASL A
        SEC
        SBC W_TMP               ; 長さ×7
        STA W_TIME,X
        PLA
        LSR A
        LSR A
        LSR A
        LSR A
        CMP #WAIT_NOTE_REST
        BNE .pitch
        ROR W_AGE,X             ; 休み：CMP が等しいので C＝1。0 だった W_AGE が $80 になる
        BMI .play
        .nofall
.pitch: CMP #WAIT_NOTE_HIGH     ; C＝1 なら、高さの値の上位は 1（表は高い音から順）
        TAY
        LDA #$04                ; ビット 3 になる 1 は、長さの数えの番号（音量を自分で決めるので、数えは止めてあり、どれでもよい）
        ROL A                   ; $08 か $09
        STA W_TMP
        LDA WaitPitch,Y
        LDY W_REG
        STA SQ1_VOL+2,Y
        LDA W_TMP
        STA SQ1_VOL+3,Y
.play:  LDY W_REG
        DEC W_TIME,X
        BEQ .mute               ; 最後の 1 フレーム
        LDA W_AGE,X
        BMI .mute               ; 休み
        INC W_AGE,X
        LDA WaitVolTime,X       ; 決まったフレームを過ぎたら（C＝0）、始めの音量から 1 下げる
        CMP W_AGE,X
        LDA WaitVolume,X
        SBC #0
        BNE .put                ; いつも 0 でない
.mute:  LDA WaitVolume,X        ; 音を切る値＝音量（三角波は鳴る長さ）の 4 ビットを 0 にした物
        AND #$F0
.put:   STA SQ1_VOL,Y
.next:  DEX
        BPL .voice
        RTS
        .endsegment

; ---------------------------------------------------------------- 猫と犬

; WaitPets：猫（X＝0）と犬（X＝$10）を 1 フレーム動かし、スプライトの下書きを作る。毎フレーム 1 回、WaitTick の後に呼ぶ。
; 動き（本物の 2 人と同じ条件・同じ乱数で決める。だから、同じフレームに同じ所へ来る）：
;   ・画面の外で P_AWAY を待ち、猫は左の端から右へ、犬は右の端から左へ、1 フレームに 1 ドットで歩いて来る。
;   ・P_WAIT が 0 になるたびに、相手がいるか・点灯か消灯か・乱数で、右へ歩く／左へ歩く／止まる／後ずさりする、を選ぶ。
;   ・真ん中に来た時、スイッチを押す番（W_TURN）なら、止まって跳ぶ（追いかけの前半と、もう跳んでいる時は別）。猫は下りた所に残り、犬は右へ走り去る。
;   ・猫が犬に追いつくと、犬は逃げて、猫が追いかける。始めの約 160 フレームと、残りが PET_CHASE_ROUND-1 の間は、画面の端で消えずに反対側から出て来る。
; 乱数は、部分 boot の乱数の列（$60〜$7F）を読むだけで、書き替えない。
; 壊す物：A・X・Y・$00〜$0C・$1E と、猫と犬の変数（$40〜$5E）・T_CHASE・P_WAIT・P_AWAY・$0200〜$02FF
        .segment WaitPetsSeg
WaitPets:
        LDX #CAT
        LDA T_CHASE             ; ---- 追いかけの始まり：2 匹とも画面にいて、間が 25 ドットまで縮まった
        ORA P_GONE+CAT
        ORA P_GONE+DOG
        BNE .pet
        LDA P_X+CAT
        CLC
        ADC #PET_REACH
        CMP P_X+DOG
        BCC .pet
        STA P_X+DOG             ; 間を、ちょうど 25 ドットにする
        LDA #PET_CHASE
        STA P_SPEED+CAT
        STA P_SPEED+DOG
        LDA #PET_CHASE_TIME
        STA T_CHASE
.pet:   LDA P_GONE,X
        BEQ .here
        LDA T_CHASE             ; ---- 画面の外：待ち終わったら出て来る（追いかけの間は出ない）
        ORA P_AWAY,X
        BNE .draw
        STA P_GONE,X            ; A＝0
        STA P_XF,X
        STA P_FRAME,X
        LDA BOOT_RANDOM+2,X
        ORA #$10
        AND #$3C
        STA P_WAIT,X            ; 16〜60 フレームは、そのまま歩く
        LDY #PET_WALK
        TXA
        BEQ .enter              ; 猫：横 0 から右へ
        LDY #<-PET_WALK         ; 犬：横 240 から左へ
        LDA #240
.enter: STA P_X,X
        STY P_SPEED,X
.draw:                          ; ---- スプライト 12 個（下の 6 個と、色を重ねる 6 個）を下書きに書く。画面の外なら、隠す
                                ; 向き：右へ動いていれば右、左へ動いていれば左。止まっている時は前のまま。後ずさり（速さ 1）は左を向いたまま
        LDA P_SPEED,X
        BEQ .same
        SEC                     ; 速さ 1 と負の数は負、4・7・8 は正になる
        SBC #2
        AND #$80
        LSR A
        LSR A
        LSR A
        STA P_DIR,X
.same:  STX W_PET               ; UploadObject が X を壊すので、覚えておく
        TXA
        ORA #P_GONE             ; 表の番地：$40 か $50
        STA $00
        LDA #0
        STA $01
.layer: LDA P_FRAME,X           ; 1 回目は重ねる方（コマも色の組も奇数）、2 回目は元に戻って下の方
        EOR #1
        STA P_FRAME,X
        LDA P_COLOR,X
        EOR #1
        STA P_COLOR,X
        LDA P_OAM,X
        EOR #$18
        STA P_OAM,X
        JSR UploadObject
        LDX W_PET
        LDA P_COLOR,X
        LSR A
        BCS .layer
        TXA
        EOR #DOG
        TAX
        BNE .pet
        RTS

.here:                          ; ---- 画面の中。まず、次にどう動くかを決める（地面にいて、待ち時間が無く、追いかけの途中でもない時だけ）
        LDA P_AIR,X
        ORA T_CHASE
        ORA P_WAIT,X
        BNE .chosen
        LDA BOOT_RANDOM+2,X     ; 次に決めるまで 0〜60 フレーム
        AND #$3C
        STA P_WAIT,X
        TXA
        BNE .dog
; ---- 猫
        LDA T_LONG              ; 長い点滅の間は、その場で跳び続ける
        BNE .stop
        LDA P_GONE+DOG
        BEQ .both
        LDA W_TURN              ; 犬がいない：点灯中は左へ、消灯中は真ん中へ
        BNE .left
        LDA P_X+CAT
        CMP #PET_CENTER
        BCC .right
        BCS .left
        .nofall
; ---- 犬
.dog:   LDA P_GONE+CAT
        BEQ .near
        LDA W_TURN              ; 猫がいない：点灯中は左（スイッチの方）へ、消灯中は半分ずつで右へ歩くか止まる
        BNE .left
        LDA BOOT_RANDOM+DOG+3
        JMP .half
.near:  LDA BOOT_RANDOM+DOG+4   ; 猫がいる：4 回に 1 回は後ずさり。猫が右を向いている時は、4 回に 1 回は右へ歩く。ほかは止まる
        CMP #$C0
        BCS .back
        LDY P_DIR+CAT
        BNE .stop
        CMP #$40
        BCC .right
        BCS .stop
        .nofall
; ---- 猫の続き
.both:  LDA P_DIR+CAT           ; 犬がいる：左向きなら、4 回に 3 回はそのまま左へ
        BEQ .turn
        LDA BOOT_RANDOM+3
        CMP #$C0
        BCC .left
.turn:  LDA BOOT_RANDOM+4       ; ほかは、半分ずつで右へ歩くか止まる
.half:  BMI .right
; 速さを選ぶ。$2C は BIT 命令の頭で、次の LDA（2 バイト）を番地として読み飛ばす（A は変わらない）
.stop:  LDA #0
        .db $2C
.left:  LDA #<-PET_WALK
        .db $2C
.back:  LDA #PET_BACK
        .db $2C
.right: LDA #PET_WALK
        STA P_SPEED,X
.chosen:
        LDA P_XF,X              ; 横へ動かす：端数に速さを足し、下 2 ビットを端数に残して、上を位置に足す
        CLC
        ADC P_SPEED,X
        PHA
        AND #3
        STA P_XF,X
        PLA
        CMP #$80                ; 符号を残して 4 で割る
        ROR A
        CMP #$80
        ROR A
        CLC
        ADC P_X,X
        STA P_X,X
        LDY T_CHASE
        CPY #PET_CHASE_ROUND
        BCS .walk               ; 追いかけの始めは、端も真ん中も見ない
        CMP #PET_CENTER
        BNE .edge
        CPX W_TURN              ; 真ん中に来た。押す番か
        BNE .walk
        LDY P_AIR,X
        BNE .walk               ; もう跳んでいる
        STY P_SPEED,X           ; 止まって（Y＝0）、跳ぶ
        DEC P_AIR,X
.walk:  LDA P_SPEED,X           ; コマを決める：歩く時は、4 ドットごとに 開く・立つ・交わる・立つ
        BEQ .stand
        LDA P_X,X
        LSR A                   ; 横の位置÷4 の下 2 ビットを、2 倍した形で取り出す（P_FRAME はコマの番号×2）
        AND #6
        CMP #6
        BNE .frame
.stand: LDA #2
.frame: STA P_FRAME,X
; ---- 縦の動き：始めの速さは上へ 3 ドット。動かす前に 3／16 ドットずつ遅くするので、始めに動くのは 2.8125 ドット。高さは 23 ドット、31 フレームで、ちょうど元の高さに戻る
        LDA P_AIR,X
        BEQ .done
        BPL .fly
        LSR P_AIR,X             ; 跳ぶと決めたフレームは、速さを入れるだけ。$FF → $7F
        LDA #<-3
        STA P_VY,X
        LDA #0
        STA P_VYF,X
        BEQ .done               ; A＝0
        .nofall
.fly:   LDA #6                  ; 跳ぶコマ
        STA P_FRAME,X
        LDA P_VYF,X
        CLC
        ADC #48                 ; 48／256＝3／16
        STA P_VYF,X
        BCC .slow
        INC P_VY,X
        CLC
.slow:  ADC P_YF,X
        STA P_YF,X
        LDA P_VY,X
        ADC P_Y,X
        STA P_Y,X
        CMP #PET_GROUND
        BNE .done
        LDA #0                  ; 下りた
        STA P_AIR,X
        TXA
        BNE .dog_down
        LDA BOOT_RANDOM         ; 猫：0〜48 フレーム休む
        AND #$30
        BPL .rest
        .nofall
.dog_down:   LDA #PET_RUN            ; 犬：右へ走り去る。255 フレームは、何も決め直さない
        STA P_SPEED,X
        LDA #255
.rest:  STA P_WAIT,X
.done:  JMP .draw
.edge:  CMP #PET_OUT
        BCC .walk
        CPY #PET_CHASE_ROUND-1
        BEQ .walk
        LDA BOOT_RANDOM,X       ; ---- 画面の外へ出た：10 フレーム単位の数で 60〜470 フレームほど待ってから、また出て来る
        AND #$2F
        ORA #$06
        STA P_AWAY,X
        LDA #$80
        STA P_GONE,X
        BNE .done
        .nofall
        .endsegment

; ---------------------------------------------------------------- 表

; 小さな空きに入るように、表を 1 つずつ別の区画にしてある。
; 曲：矩形波 1・矩形波 2・三角波の順
        .segment WaitVolTimeSeg
WaitVolTime:
        .db 13, 20, 127         ; 音量が 1 下がるまでのフレーム（矩形波 1・矩形波 2・三角波。三角波は下がらない）
        .endsegment
        .segment WaitVolumeSeg
WaitVolume:
        .db $BC, $BA, $8F       ; 幅 50%・音量 12、幅 50%・音量 10、三角波は鳴らし続ける（ビット 7 が 1 なら、下の数は 0 でなければよい）
        .endsegment
; 点灯している看板の色：板と枠。点滅の時は、この順に 2 フレームずつ出る：桃・青・橙・緑
        .segment WaitSignColorsSeg
WaitSignColors:
        .db $05, $25
        .db $01, $21
        .db $16, $27
        .db $0A, $2A
        .endsegment

; WaitScene の始めの値：ゼロページの番地と値の組。ここに無い $20〜$5F は 0 から始まる
        .segment WaitInitSeg
WaitInit:
        .db SCROLL_Y, WAIT_FALL         ; 看板は画面の上の外から始める
        .db W_FLOOR, WAIT_FLOOR_STEPS+WAIT_FLOOR_WAIT   ; 横線は、看板が止まってから書く
        .db T_FLASH, WAIT_FLASH_FIRST-1 ; 降りている間から、4 色で点滅させる
        .db T_CHASE, 0                  ; 前にこの画面を出した時の追いかけが残っていると、その間は猫も犬も出て来られない
        .db P_GONE+CAT, $80             ; 猫も犬も、画面の外にいる
        .db P_GONE+DOG, $80
        .db P_OAM+DOG, $40              ; 下書きの中の位置：猫は 0 から、犬は $40 から。24 バイトずつ、2 組使う
        .db P_SIZE+CAT, $32             ; 縦 3 枚・横 2 枚
        .db P_SIZE+DOG, $32
        .db P_TILE+DOG, 48              ; 犬の絵は、猫の 48 枚の後ろ
        .db P_COLOR+DOG, 2              ; 色の組：猫は 0 と 1、犬は 2 と 3
        .db P_Y+CAT, PET_GROUND
        .db P_Y+DOG, PET_GROUND
        .db W_POS+1, WAIT_SONG_2        ; 曲の読み始めの位置（矩形波 1 は 0）
        .db W_POS+2, WAIT_SONG_3
WaitInitEnd:
        .endsegment

; 横線を書く番地（後ろから順に使う）：段 28・29、段 26・27、段 1・2、段 0・1。1 回に 2 段（64 バイト）ずつ書くので、上の 3 段は段 1 が重なる
        .segment WaitFloorSeg
WaitFloorHigh:
        .db $20, $20, $23, $23
        .endsegment
        .segment WaitFloorLowSeg
WaitFloorLow:
        .db $00, $20, $40, $80
        .endsegment

; 色・看板の辺・属性（VramStructWrite の形。長さのバイトのビット 6＝同じ値で埋める、7＝縦に進む）
        .segment WaitColorSeg
WaitPalette:
        .db $3F, $10, 16        ; 背景 0（看板と床）と 1（支えとスイッチ）は、WaitScene が毎フレーム書く。背景 2・3 は使わない
        .db $0F, $27, $30, $0F  ; スプライト 0：オレンジ・白・黒（猫の顔）。どの組も、真ん中の色は星にも使う
        .db $0F, $12, $16, $17  ; スプライト 1：青・赤・茶（猫）
        .db $0F, $27, $0F, $30  ; スプライト 2：オレンジ・黒・白（犬の顔）
        .db $0F, $2A, $17, $16  ; スプライト 3：緑・茶・赤（犬）
        .db $20, $E6, $40+20, WAIT_TILE+WAIT_EDGE       ; 上の辺（段 7・8、桁 6〜25）
        .db $21, $06, $40+20, WAIT_TILE+WAIT_EDGE+2
        .db $21, $C6, $40+20, WAIT_TILE+WAIT_EDGE+25    ; 下の辺（段 14・15）。反転して作った絵は、元の辺の 24 個後ろから
        .db $21, $E6, $40+20, WAIT_TILE+WAIT_EDGE+27
        .db $21, $3A, $C0+5, WAIT_TILE+WAIT_EDGE+24     ; 右の辺（桁 26・27、段 9〜13）。左の辺は WaitRects にある
        .db $21, $3B, $C0+5, WAIT_TILE+WAIT_EDGE+26
        .db $23, $E3, 2, $44, $11       ; 段 16〜19：支え（桁 14〜17）
        .db $23, $EB, 2, $04, $01       ; 段 20〜23：スイッチ（段 20・21）
        .db $FF
        .endsegment
