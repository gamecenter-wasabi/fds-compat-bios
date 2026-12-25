; ============================================================================
; input_pad.asm ： 乱数・スプライトの転送・カウンター・コントローラー（$E9B1〜$EA83、211 バイト）　［部分：input］
;
; どれも時間 A（設計.md 5 章）。時間は、呼ぶ側の JSR（6）と終わりの RTS（6）を含めた数。右の注釈の数は、その命令のサイクル。
; コントローラーの読みは、押している物によらず同じ時間にする。
;
; 本物と同じバイトの並びになる所：番地・大きさ・時間・残る値を全部守ると、短い処理は命令の選び方がほとんど残らない
; （設計.md 5.2）。このファイルの処理は、どれも大きさと時間の両方がちょうどで、残る A・X・Y・C も決まっている。
; このため、OrPads（13 のうち 9。重ねる 2 つを読む順の違いと見られる）のほかは、全部のバイトが本物と同じになった（$EA17 から 132 バイトなど）。
; 全部、仕様書の数字から書いた（仕様書は、本物を読んで動きを調べた物）。
; ============================================================================

; Random：X から始まる Y バイトを 1 ビット右へずらして、乱数を進める。121 番のゲームは、起動の後に残る RAM の値を種に使う。
; 1 バイト目と 2 バイト目のビット 1 が違えば 1、同じなら 0 を、先頭のいちばん上へ入れる。
; 呼ばれる所：ゲーム（55 本ほど）と起動の画面　受け取る物：X＝並びの先頭（ゼロページ）、Y＝バイト数（1 以上）
; 返す物：X＝最初の X＋Y、Y＝0、Z＝1、A＝0 か 2、C＝最後に押し出されたビット　変える物：$00（1 バイト目のビット 1 だけ）
; 時間：34＋13×Y（入れるビットが 1 の時は＋1）　大きさ：23
        .at $E9B1
Random:
        LDA $00,X               ; 4
        AND #$02                ; 2
        STA TMP0                ; 3　1 バイト目のビット 1
        LDA $01,X               ; 4
        AND #$02                ; 2
        EOR TMP0                ; 3　2 バイト目のビット 1 と違えば 2、同じなら 0
        CLC                     ; 2
        BEQ .shift              ; 3／2
        SEC                     ; 2
.shift:
        ROR $00,X               ; 6　C が上から入り、下から出たビットが次のバイトの上へ入る
        INX                     ; 2
        DEY                     ; 2
        BNE .shift              ; 3
        RTS                     ; 6

; SpriteDMA：$0200〜$02FF を PPU のスプライトの表へ送る。ゲーム（114 本ほど）と起動の画面が、帰線の間に呼ぶ。
; 返す物：A＝2。X・Y・C は保つ　時間：24＋転送 513 か 514　大きさ：11
        .at $E9C8
SpriteDMA:
        LDA #0                  ; 2
        STA OAMADDR             ; 4　PPU の側の書き始めを 0 に
        LDA #>OAM_BUF           ; 2　送る元のページ（2）
        STA OAMDMA              ; 4　書くと CPU が止まり、256 バイトがまとめて送られる
        RTS                     ; 6

; CounterLogic：X＋1〜A 番地のカウンターを毎回、A＋1〜Y 番地を 10 回に 1 回、0 になるまで 1 ずつ減らす。X 番地が 10 回の数え。
; 呼ばれる所：ゲーム（4 本）と起動の処理（1 フレームに 1 回）　受け取る物：0 ＜ X ＜ A ≦ Y（どれもゼロページの番地。X＝0 は、$00 を作業に使うので正しく数えない）
; 返す物：X は元の値、Y は保つ、A＝最後に見たカウンターの減らす前の値、Z＝1、C＝1　変える物：$00
; 時間：25＋（10 回目は 7）＋1 つごとに 20（0 の物は 15）　大きさ：24
        .at $E9D3
CounterLogic:
        STX TMP0                ; 3　終わりを見分けるための控え
        DEC $00,X               ; 6　10 回の数え
        BPL .from               ; 3／2　まだ途中なら、対象は A 番地まで
        LDA #9                  ; 2　0 から減らして負になった＝10 回目。数え直しにして、
        STA $00,X               ; 4
        TYA                     ; 2　対象を Y 番地まで広げる
.from:
        TAX                     ; 2
.count:
        LDA $00,X               ; 4　番地の大きい方から見ていく
        BEQ .zero               ; 3／2　0 になった物は、そのまま
        DEC $00,X               ; 6
.zero:
        DEX                     ; 2
        CPX TMP0                ; 3　数えの番地まで下りたら終わり
        BNE .count              ; 3
        RTS                     ; 6

; ReadPads：コントローラーを 1 回読む。$F5・$F6＝本体の 1P・2P、$00・$01＝拡張端子の 1P・2P（$4016・$4017 のビット 1）
; ビットの並びは、上から A・B・SELECT・START・上・下・左・右。
; 呼ばれる所：下の 5 つ　受け取る物：$FB（$4016 の控え。ビット 0 は 0）
; 返す物：X＝0、Z＝1、Y は保つ、A＝最後の $4017÷4、C＝呼ぶ前の $01 のビット 0
; 時間：363（入力によらない。1 ビット 42）　大きさ：34
        .at $E9EB
ReadPads:
        LDX JOY_COPY            ; 3
        INX                     ; 2
        STX JOY1                ; 4　ビット 0 を 1 にすると、コントローラーが今の状態を取り込む
        DEX                     ; 2
        STX JOY1                ; 4　0 に戻すと、1 ビットずつ読めるようになる
        LDX #8                  ; 2　ボタンは 8 個
.bit:
        LDA JOY1                ; 4
        LSR A                   ; 2　ビット 0＝本体の 1P
        ROL PAD1_NEW            ; 5
        LSR A                   ; 2　ビット 1＝拡張の 1P
        ROL TMP0                ; 5
        LDA JOY2                ; 4　$4016 の 18 サイクル後
        LSR A                   ; 2
        ROL PAD2_NEW            ; 5
        LSR A                   ; 2
        ROL TMP1                ; 5
        DEX                     ; 2
        BNE .bit                ; 4　$EA0A から $E9 台へ戻るので、境目をまたいで 3 でなく 4。1 周 42 はこの 1 を含む
        RTS                     ; 6

; OrPads：$F5 に $00、$F6 に $01 を重ねる（拡張端子のコントローラーを、本体の物と同じに扱う）。
; 呼ばれる所：下の 2 つ　返す物：A＝$F6。X・Y・C は保つ　時間：30　大きさ：13
        .at $EA0D
OrPads:
        LDA PAD1_NEW            ; 3
        ORA TMP0                ; 3
        STA PAD1_NEW            ; 3
        LDA PAD2_NEW            ; 3
        ORA TMP1                ; 3
        STA PAD2_NEW            ; 3
        RTS                     ; 6

; ---- 新しく押された物を出す 4 つ。返す物：$F5・$F6＝新しく押された物、$F7・$F8＝今の状態、A＝$F5、Y＝$F7、X＝$FF、N＝1 ----

; ReadDownPads：1 回読む。拡張端子は混ぜない。ゲーム（6 本）が呼ぶ。時間：433　大きさ：5
        .at $EA1A
ReadDownPads:
        JSR ReadPads            ; 363
        BEQ PadDown             ; 3　ReadPads は Z＝1 で戻るので、いつも飛ぶ
        .nofall
; ReadOrDownPads：1 回読む。拡張端子を混ぜる。98 本ほどのゲームが呼ぶ。時間：460　大きさ：6
        .at $EA1F
ReadOrDownPads:
        JSR ReadPads            ; 363
        JSR OrPads              ; 30　そのまま下へ続く
; 4 つの共通の終わり：今の状態と前の状態から、新しく押された物を出す。番地は動かしてよい。大きさ：17
; 受け取る物：$F5・$F6＝今の状態、$F7・$F8＝前の状態
        .at $EA25
PadDown:
        LDX #1                  ; 2　2P（1）、1P（0）の順
.pad:
        LDA PAD1_NEW,X          ; 4
        TAY                     ; 2　今の状態を取っておく
        EOR PAD1_HELD,X         ; 4　前と違うボタンのうち、
        AND PAD1_NEW,X          ; 4　今押されている物＝新しく押された物
        STA PAD1_NEW,X          ; 4
        STY PAD1_HELD,X         ; 4　次の回の「前の状態」
        DEX                     ; 2
        BPL .pad                ; 3
        RTS                     ; 6

; ReadDownVerifyPads：続けて 2 回同じになるまで読む（音の割り込みで読みが 1 つずれるのを避けるため）。拡張端子は混ぜない。
; 呼ばれる所：218 番のゲーム　返す物：上と同じで、C＝1
; 時間：819 から（読み直し 1 回ごとに、2P が違えば 382、1P だけなら 387 増える）　大きさ：22
        .at $EA36
ReadDownVerifyPads:
        JSR ReadPads            ; 363
.again:
        LDY PAD1_NEW            ; 3　前の回の 1P は Y、2P はスタックに持つ
        LDA PAD2_NEW            ; 3
        PHA                     ; 3
        JSR ReadPads            ; 363　もう 1 回読む。Y は変わらない
        PLA                     ; 4
        CMP PAD2_NEW            ; 3　2P から比べる
        BNE .again              ; 3／2　違えば、今読んだ値を新しい「前の回」にして、やり直す
        CPY PAD1_NEW            ; 3
        BNE .again              ; 3／2
        BEQ PadDown             ; 3　ここへ来たら必ず同じ
        .nofall
; ReadOrDownVerifyPads：同じく、拡張端子を混ぜる。混ぜた後の値で比べる。27 本のゲームが呼ぶ。C＝1 で戻る。
; 時間：879 から（読み直し 1 回ごとに、2P が違えば 412、1P だけなら 417 増える）　大きさ：28
        .at $EA4C
ReadOrDownVerifyPads:
        JSR ReadPads            ; 363
        JSR OrPads              ; 30
.again:
        LDY PAD1_NEW            ; 3
        LDA PAD2_NEW            ; 3
        PHA                     ; 3
        JSR ReadPads            ; 363
        JSR OrPads              ; 30
        PLA                     ; 4
        CMP PAD2_NEW            ; 3
        BNE .again              ; 3／2
        CPY PAD1_NEW            ; 3
        BNE .again              ; 3／2
        BEQ PadDown             ; 3　必ず同じ
        .nofall
; ReadDownExpPads：本体と拡張端子の 4 つを別々に。ゲーム（3 本）が呼ぶ。時間：496　大きさ：28
; 返す物：$F5〜$F8＝新しく押された物（1P・2P・拡張 1・拡張 2）、$F1〜$F4＝今の状態、A＝$F5、Y＝$F1、X＝$FF、N＝1
        .at $EA68
ReadDownExpPads:
        JSR ReadPads            ; 363
        LDA TMP0                ; 3　拡張の 2 つを $F7・$F8 へ移し、$F5〜$F8 の 4 つ並びにする
        STA PAD1_HELD           ; 3
        LDA TMP1                ; 3
        STA PAD2_HELD           ; 3
        LDX #3                  ; 2　拡張 2 から 1P へ
.pad:
        LDA PAD1_NEW,X          ; 4
        TAY                     ; 2
        EOR PAD_RAW,X           ; 4　$F1〜$F4＝前の状態
        AND PAD1_NEW,X          ; 4
        STA PAD1_NEW,X          ; 4
        STY PAD_RAW,X           ; 4
        DEX                     ; 2
        BPL .pad                ; 3
        RTS                     ; 6
