; ============================================================================
; vram_ext.asm ： VRAM の処理の続きの窓（$FA00〜$FAFF、256 バイト）　［部分：vram］
;
; 決まった番地に入りきらなかった処理の続きを置く。JMP で来ると 3 サイクル余計にかかるので、時間に余りのある所だけを移してある。
; 右の注釈の数は、その命令のサイクル。
; ============================================================================

; VsStep1／VsStep32：VramStructWrite の記録の続き。番地の進み方を $2000 へ書き、長さを X に出して、データを送る所へ戻る。
; 来る所：VramStructNext だけ
; 受け取る物：X＝長さのバイト、Y＝2、C＝色の番地か（0＝色。変えずに返す）、$00/$01＝記録の番地
; 返す物：X＝長さ（1〜64）、Y＝3　変える物：A・$2000・$FF のビット 2
; 時間：長さのバイトを読んでから $2000 まで 18（ビット 7 が 1 なら 17）。$2000 から最初の $2007 まで、写す時 43、埋める時 45。
        .at $FA00
VsStep1:                        ; ビット 7 が 0：1 つずつ進む
        LDA CTRL_COPY           ; 3
        AND #$FB                ; 2
        NOP                     ; 2　時間合わせ
        STA PPUCTRL             ; 4　$2000 が先、控えの $FF が後（間に NMI が来た時の見え方が変わるため）
        STA CTRL_COPY           ; 3
        JMP VsLength            ; 3
        .nofall
VsStep32:                       ; ビット 7 が 1：32 ずつ進む
        LDA CTRL_COPY           ; 3
        ORA #$04                ; 2
        STA PPUCTRL             ; 4
        STA CTRL_COPY           ; 3
        BIT CTRL_COPY           ; 3　時間合わせ（上の JMP と同じだけ）
VsLength:
        INY                     ; 2　Y＝データの始まり
        TXA                     ; 2
        AND #$40                ; 2　ビット 6＝同じ値で埋める
        BEQ .copy               ; 3／2
        TXA                     ; 2
        AND #$3F                ; 2　長さ
        BNE .samecount          ; 3／2
        LDA #64                 ; 2　0 は 64 の意味（この時だけ 1 長い）
.samecount:
        TAX                     ; 2
        NOP                     ; 2　時間合わせ
        JMP VramStructWrite.last ; 3
        .nofall
.copy:
        TXA                     ; 2
        AND #$3F                ; 2
        BNE .copycount          ; 3／2
        LDA #64                 ; 2
.copycount:
        TAX                     ; 2
        NOP                     ; 2　時間合わせ。ここから 3 つで 7（余った時間）
        NOP                     ; 2
        BIT CTRL_COPY           ; 3
        JMP VramStructWrite.copy ; 3
        .nofall

; VbufAsk：GetVramBufferByte の続き。欲しい番地を列に書いておき、「まだ無い」（C＝1）で戻る。
; 受け取る物：Y＝P（列の中の位置）、$00＝番地の上位、$01＝下位　返す物：A＝$01、Y＝P＋1、C＝1。X は保つ　時間：26　大きさ：13
; 同じ並び（13 バイト）：2 バイトを Y の位置へ順に写すだけで、下位が違う時の時間（73）にも余りが無いため。
VbufAsk:
        LDA TMP0                ; 3
        STA VBUF_READ,Y         ; 5
        INY                     ; 2
        LDA TMP1                ; 3
        STA VBUF_READ,Y         ; 5
        SEC                     ; 2
        RTS                     ; 6
