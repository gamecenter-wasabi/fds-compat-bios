; ============================================================================
; input_ext.asm ： コントローラー・タイルなどの続きの窓（$FB00〜$FBFF、256 バイト）　［部分：input］
;
; 決まった番地に入りきらなかった処理の続きを置く。JMP で来ると 3 サイクル余計にかかる。
; ============================================================================

        .at $FB00
; UploadMirrored：UploadObject の 4 の段の用意のうち、左右の反転が有る時。並びの最後の位置から始める。
; 来る所：UploadObject の .mirrored だけ　受け取る物：Y＝並びの先頭の位置、X＝書く位置
; 変える物：A、Y＝並びの最後の位置、左右だけの時は $0C＝−縦（列から列へ、左へ戻るため）。X は保つ
; 時間：両方反転 19、左右だけ 30（終わりの JMP を含む）　大きさ：23
UploadMirrored:
        TYA                     ; 2
        CLC                     ; 2
        ADC UO_COUNT            ; 3
        TAY                     ; 2
        DEY                     ; 2　先頭＋N−1
        BIT UO_ATTR             ; 3
        BPL .leftright          ; 3／2
        JMP UploadObject.straight ; 3　両方反転：最後から後ろへ、1 続き
.leftright:
        LDA #0                  ; 2
        SEC                     ; 2
        SBC UO_STEP             ; 3
        STA UO_STEP             ; 3
        JMP UploadObject.bycolumn ; 3

; TileInvert：RAM の 8 バイトを、$03 が $FF なら反転して、VRAM へ書く。向きは見ない（種類 3 で読む時も書いてしまう。本物と同じ）。
; 呼ばれる所：LoadTileset の種類 3 だけ　受け取る物：$00/$01＝データの番地、Y＝0、$03＝$00 か $FF
; 返す物：Y は 8 進む、X＝0、C は保つ　時間：165（1 バイト 19）　大きさ：14
; 1 バイト 19 には余りが無い（TileCopy のように A で 8 の倍数を見ると 21 になる）ので、ここだけは X で数える。
; 短い処理（14 バイト）で、大きさと間隔から命令がこの 7 つに決まるため、本物と全部同じ並びになった（設計.md 5.2）。
TileInvert:
        LDX #8                  ; 2
.byte:
        LDA TMP3                ; 3
        EOR (ARG_PTR),Y         ; 5
        STA PPUDATA             ; 4
        INY                     ; 2
        DEX                     ; 2
        BNE .byte               ; 3
        RTS                     ; 6
