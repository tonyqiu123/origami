; A UART transmitter written by hand, 8N1. An example for the assembler, origami/asm.py. Ours, Apache-2.0.
; One pass sends one bit, so the clock is the baud rate. Chip pin uo[2] is the line.

.name   uart_tx
.clock  115200
.pins   uo_out[0]
.let    txd   = b30.0       ; the pin, shown at the next commit
.let    pop   = b30.6       ; 1 takes the byte out of the link
.let    ready = b25.5       ; the link has a byte
.let    data  = B2          ; what is left of the byte. Bit 0 goes next
.let    left  = B3          ; bits that are left, with the stop bit
.let    idle  = f1
.let    first = f2          ; this pass sends the start bit
.start  txd = 1

    idle = (left == 0)                      | commit
    first = idle & ready                    | if !idle left = left add -1
    txd = !first & (idle | b2.0)            | if !idle data = data shr fill 1
    pop = first                             | if first data = B26
    if first left = 9
    end
