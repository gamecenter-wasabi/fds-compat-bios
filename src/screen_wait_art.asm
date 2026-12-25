; ============================================================================
; screen_wait_art.asm ： ディスクが無い時の画面の絵と曲のデータ　［部分：screen］
;
; このファイルは art/gen_wait.py が書く（手で直さず、gen_wait.py を直して作り直す）。読む処理は screen_wait.asm。
; 絵と曲は全部自作。置く場所は決めず、空いている所へアセンブラーが置く（.segment）。
; ============================================================================

WAIT_FIRST_PART = 15              ; 看板の絵の、最初の部品の番号（DrawRects の番号の決まりに合わせる）
WAIT_EDGE       = 7               ; 看板の辺 4 個（上の外・左の外・上の内・左の内）と、続く左上の角 4 個の、データの中での順番
WAIT_FLOOR      = 1              ; 上下の横線の部品の、データの中での順番
WAIT_TEXT_RECT  = 57            ; 看板の言葉を消す四角の、並べ方のデータの中での位置
WAIT_NOTE_HIGH  = 4               ; 音の高さの表の、何番から後ろが 256 以上（上位 1）か
WAIT_SONG_2     = 12              ; 曲のデータの中で、矩形波 2 が始まる位置
WAIT_SONG_3     = 21              ; 三角波が始まる位置
WAIT_NOTE_REST  = 12              ; 休みの番号

; ---- 猫と犬。「記号の番号＋続く長さ」と「1 段上の写しの長さ」の列。形は gen_wait.py の runs、記号の意味は CODE ----
        .segment PetCat
PetCat:
        .db $18,$41,$50,$41,$C8,$BC,$2D,$48,$16,$84,$8D,$68,$1A,$23,$50,$D6
        .db $DC,$54,$94,$16,$E3,$73,$6A,$A2,$07,$25,$50,$E7,$85,$D2,$16,$0F
        .db $0E,$2D,$10,$60
        .endsegment

        .segment PetWalk0
PetWalk0:
        .db $16,$48,$A4,$CA,$40,$79,$1D,$75,$37,$D4,$2E,$25,$6B,$5E,$33,$C5
        .db $BC,$02,$DF,$8B,$0A,$0A,$D4,$04,$20,$E5,$70,$70,$AD,$FD,$B0,$2D
        .db $4D,$CC,$B5,$B5,$C0
        .endsegment

        .segment PetWalk1
PetWalk1:
        .db $16,$48,$A4,$CA,$40,$71,$34,$4B,$B9,$4C,$99,$7D,$46,$8B,$61,$71
        .db $2A,$8F,$AF,$83,$90,$6F,$20,$A0,$5A,$CD,$20,$1D,$A0,$76,$A0,$66
        .db $70,$DB,$0C,$DA,$16,$6C,$0F,$30,$3B,$7B,$00
        .endsegment

        .segment PetWalk2
PetWalk2:
        .db $16,$48,$A4,$CA,$40,$79,$1D,$75,$37,$A1,$2B,$EC,$4C,$59,$5C,$38
        .db $CF,$80,$A0,$71,$63,$2A,$E5,$85,$D7,$9C,$30,$E5,$F0,$5E,$67,$E6
        .db $68,$3A,$5B,$07,$6B,$6D,$80
        .endsegment

        .segment PetCatUpA
PetCatUpA:
        .db $1D,$8A,$07,$62,$A6,$17,$85,$AC,$5A,$14,$36,$06,$90,$39,$1A,$49
        .db $C7,$DD,$1E,$C5,$E1,$7E,$82,$9A,$92,$7E,$56,$0E,$79,$76,$80
        .endsegment

        .segment PetCatUpB
PetCatUpB:
        .db $14,$4C,$A4,$45,$57,$93,$2F,$9A,$74,$CA,$FB,$6C,$5A,$2F,$CB,$E6
        .db $C1,$48,$3E,$1A,$41,$80,$5E,$05,$48,$99,$C3,$A3,$60,$7F,$67,$AC
        .db $3F,$00
        .endsegment

        .segment PetDog
PetDog:
        .db $1C,$5B,$05,$C5,$C4,$5D,$A9,$6F,$6D,$AC,$34,$0E,$35,$84,$54,$17
        .db $B3,$62,$7F,$8F,$7C,$45,$4E,$16,$FB,$A4,$0F,$45,$2B,$05,$61,$E0
        .db $38
        .endsegment

        .segment PetDogUpA
PetDogUpA:
        .db $1D,$8A,$07,$62,$A6,$96,$DB,$97,$11,$70,$6C,$19,$6E,$56,$76,$B0
        .db $E0,$8A,$D3,$58,$45,$85,$F8,$C4,$10,$3F,$1B,$58,$8A,$86,$AA,$14
        .db $F3,$A4,$57,$81,$14,$B4,$58,$30
        .endsegment

        .segment PetDogUpB
PetDogUpB:
        .db $14,$5F,$43,$CB,$85,$C5,$53,$4D,$31,$6B,$36,$E5,$B7,$CD,$82,$D5
        .db $F0,$69,$06,$57,$81,$52,$26,$70,$E8,$D8,$1F,$D9,$EB,$0F,$C0
        .endsegment

; 1 コマは上半分と下半分の 2 つ。順番は 猫（歩き 3・ジャンプ）、犬（歩き 3・ジャンプ）
        .segment PetTables
PetLow:
        .db <PetCat,<PetWalk1,<PetCat,<PetWalk0,<PetCat,<PetWalk2,<PetCatUpA,<PetCatUpB
        .db <PetDog,<PetWalk1,<PetDog,<PetWalk0,<PetDog,<PetWalk2,<PetDogUpA,<PetDogUpB
        .endsegment
        .segment PetHighSeg
PetHigh:
        .db >PetCat,>PetWalk1,>PetCat,>PetWalk0,>PetCat,>PetWalk2,>PetCatUpA,>PetCatUpB
        .db >PetDog,>PetWalk1,>PetDog,>PetWalk0,>PetDog,>PetWalk2,>PetDogUpA,>PetDogUpB
        .endsegment
        .segment PetBitsSeg
PetBits:                 ; 記号 → 4 枚の面のビット（猫 8 つ、犬 8 つ）
        .db $00,$01,$02,$03,$08,$04,$0C,$00,$00,$01,$03,$02,$04,$04,$08,$0C
        .endsegment

; ---- 看板の部品（screen.asm の MoreTiles が読む形）と並べ方（DrawRects が読む形） ----
        .segment WaitTilesSeg
WaitTiles:                 ; 15 個。最後の 8 個が看板の辺と左上の角
        .db $88,$FF,$89,$00,$01,$FF,$83,$00,$04,$FF,$00,$00,$FF,$83,$00,$01
        .db $FF,$83,$00,$88,$08,$88,$07,$88,$70,$88,$80,$02,$3F,$7F,$84,$FF
        .db $02,$7F,$3F,$88,$00,$88,$FF,$82,$00,$84,$FF,$82,$00,$02,$FC,$FE
        .db $84,$FF,$02,$FE,$FC,$8D,$00,$85,$FF,$82,$00,$01,$FF,$83,$00,$88
        .db $07,$88,$C8,$8A,$FF,$86,$00,$88,$FF,$88,$C0,$89,$00,$07,$01,$03
        .db $0F,$1C,$18,$30,$71,$85,$00,$0C,$0F,$7F,$FF,$3F,$FF,$C0,$00,$0F
        .db $70,$80,$00,$01,$83,$03,$84,$07,$04,$62,$64,$C4,$C4,$84,$C8,$88
        .db $FF,$08,$07,$1F,$3C,$70,$60,$E0,$C0,$C0,$00
        .endsegment

        .segment WaitRectsSeg
WaitRects:                 ; 20 個。最後の 1 個は、看板の言葉の場所
        .db $3D,$26,$4F,$3D,$2A,$4F,$5D,$24,$40,$65,$25,$40,$68,$E4,$01,$71
        .db $04,$01,$88,$FA,$01,$91,$1A,$01,$A9,$C4,$01,$B1,$E4,$01,$C9,$DA
        .db $01,$D1,$FA,$01,$46,$0E,$30,$4A,$0F,$30,$46,$10,$30,$4A,$11,$30
        .db $4E,$8E,$00,$52,$8F,$01,$56,$91,$00,$3D,$2C,$37,$FF
        .endsegment

; ---- 曲。1 バイト＝音の高さの番号×16＋長さ（1 が 7 フレーム）。0＝終わり ----
        .segment WaitSongSeg
WaitSong:
        .db $64,$44,$16,$22,$53,$41,$22,$52,$32,$12,$06,$00,$A4,$84,$64,$94
        .db $A4,$74,$64,$36,$00,$64,$84,$94,$B4,$A3,$C1,$A4,$6A,$00
        .endsegment

        .segment WaitPitchSeg
WaitPitch:                 ; 音の高さの下位（三角波は同じ値で 1 オクターブ低く鳴る）
        .db $9F,$D5,$EF,$FD,$0C,$1C,$3F,$52,$67,$93,$AB,$DF
        .endsegment
