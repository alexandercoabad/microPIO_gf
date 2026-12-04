# microPIO example programs

Nine programs for the three-slot ring, each with its instruction values, a waveform, and what to look for. Together with the SPI master in the datasheet (`info.md`)
they cover serial master and slave, counted loops, PWM, triggering, delays and sequencing.

Everything here is checked three ways: the waveforms below are generated from the cycle-exact model (`tools/pio.py docs --check docs/EXAMPLES.md` fails if they drift),
the cocotb tests in `test/test_examples.py` run every program on the RTL and the gate-level netlist and compare the pins with those waveforms, and the same tests check
properties worked out by hand (bit order, periods, delays). The chip itself is not changed by any of this: examples are only data you load.

## How to load and read an example

1. `ui[0]` = PROG_MODE = 1. For each of the three instructions, put the value from the table on `ui[7:2]`, raise `ui[1]` (STROBE), lower it. The first row is slot 0 and runs first.
2. Set PROG_MODE = 0. The program runs one instruction per clock from slot 0.
3. `python3 tools/pio.py asm "SET_X 3" "SHIFT AUTOPULL" "JMP X--"` prints the table and the exact `ui_in` byte sequence for any program of your own
   (`python3 tools/pio.py asm` syntax is in `tools/pio.py --help`).

Waveforms: one column per clock, `#` = 1, `_` = 0, `.` = a zero hex digit. Input rows are the value of `ui_in` applied at that clock's rising edge;
output rows are what the pins show right after it (STALLED, SR_DONE and PIO_OUT react to `ui_in` combinationally). Clock 0 is the first clock after PROG_MODE goes low.

### Rules of thumb these examples rely on

- **A STROBE edge is seen only by the instruction that executes in that very clock.** `PULL` and auto-pull `SHIFT` wait for it; any other instruction misses it. If the ring is on another slot
  when you pulse STROBE, nothing happens (see the serializer).
- **`DELAY n` takes n + 1 clocks, but only once X is n.** X is 0 after reset and after PROG_MODE, so the *first* pass takes one clock and reloads X with n. Every later pass takes n + 1.
  That is why the first PWM period and the first SPI bit are shorter.
- **`JMP` goes back one slot, not to a label.** In a 3-slot ring a loop body is therefore one instruction long. `JMP x--` repeats the instruction in front of it X + 1 times.
- **`SR_DONE` counts shifts, not frames.** It is 1 after reset, `PULL`, and every fourth `SHIFT`. Holding PROG_MODE high for one clock (without STROBE) clears the counter and X
  but leaves the program alone: a cheap frame resync (see the SPI slave).
- Inputs are not synchronised to the clock; drive them from the same clock domain.

---

## 1. SPI mode 0 master with an adjustable clock rate

The SPI master from the datasheet, with `DELAY` between bits so that SCK runs at clk / (n + 3) for `DELAY n` (n = 0..3, so clk/3 to clk/6).

<!-- listing:spi_slow -->
| Slot | Instruction | Value on `ui[7:2]` |
| :-: | :-- | :-: |
| 0 | `SHIFT AUTOPULL SIDE=0 PIN=0` | `0x14` |
| 1 | `DELAY 2` | `0x32` |
| 2 | `SET_PIN SIDE=1` | `0x1E` |
<!-- /listing -->

Send `ui[7:4]` = `0xA` with a STROBE edge at clock 0 (the ring is on `SHIFT`, waiting). MISO (`PIO_IN[0]`) carries `1 1 0 0` and is read only at the `SHIFT` clocks.

<!-- wave:spi_slow -->
```
clock    |012345678901234567890123
         |0         1         2   
STROBE   |#_______________________
DATA     |AAAAAAAAAAAAAAAAAAAAAAAA
PIO_IN0  |####____________________
PIO_OUT0 |###_____#####___________
PIO_OUT1 |__#____#____#____#######
STALLED  |_________________#######
SR_DONE  |_____________###########
SR       |555BBBBB66666CCCCCCCCCCC
```

- MOSI (`PIO_OUT[0]`) shows `1 0 1 0` at the four SCK rising edges (clocks 2, 7, 12, 17): MSB first, stable while SCK is high.
- SCK is high for one clock per bit; the period is 5 clocks (n = 2). MOSI changes at each `SHIFT` (clocks 0, 3, 8, 13), so the setup time before the SCK edge is n + 2 = 4 clocks, except for the first bit, which gets only 2: X starts at 0, so the first `DELAY` passes in one clock.
- `SR` ends as `C` (the received `1100`), `SR_DONE` = 1, `STALLED` = 1: the engine waits for the next STROBE.

## 2. Nibble serializer with a counted loop

`SET_X 3` / auto-pull `SHIFT` / `JMP x--`: the `JMP x--` repeats the `SHIFT` four times (X = 3, 2, 1, 0), exactly one nibble, then `SET_X 3` re-arms the loop and the `SHIFT` waits for the next STROBE.
One STROBE edge = one nibble, no external counting. This is the "UART-like" building block: a bit stream with a fixed bit time (here 2 clocks per bit); start and stop bits are not part of it
(three slots are too few for framing), so add them in the receiver or with a one-line wrapper outside the chip.

<!-- listing:serializer -->
| Slot | Instruction | Value on `ui[7:2]` |
| :-: | :-- | :-: |
| 0 | `SET_X 3` | `0x23` |
| 1 | `SHIFT AUTOPULL SIDE=0 PIN=0` | `0x14` |
| 2 | `JMP X--` | `0x04` |
<!-- /listing -->

Two nibbles, `0xA` (STROBE at clock 3) and `0x5` (STROBE at clock 22). `PIO_IN[0]` supplies `1 1 0 0` and `0 0 1 1` at the `SHIFT` clocks, so the same four SHIFTs also receive a nibble.

<!-- wave:serializer -->
```
clock    |012345678901234567890123456789012345
         |0         1         2         3     
STROBE   |___#__________________#_____________
DATA     |AAAAAAAAAAAAAAAAAAAA5555555555555555
PIO_IN0  |######___________________####_______
PIO_OUT0 |___##__##_______________##__########
STALLED  |###________###########________######
SR_DONE  |###______#############______########
SR       |...55BB66CCCCCCCCCCCCCAA449933333333
```

- Bits leave MSB first, each held two clocks: `1 0 1 0`, then `0 1 0 1`.
- `STALLED` is high between nibbles, never inside one. `SR` ends as `C`, then `3` (what was received).
- **Do not strobe at clock 0**: the ring starts on `SET_X`, which does not look at STROBE, so the edge is lost. Wait one clock (or strobe again). `test_strobe_must_meet_the_waiting_instruction` shows this.

## 3. Square wave and PWM

Output `1`, wait, output `0`. `DELAY n` sets the length. Which slot carries the delay decides the duty cycle:

| Program | High | Low | Period |
| :-- | :-: | :-: | :-: |
| `SET_PIN 1`, `DELAY n`, `SET_PIN 0` | n + 2 | 1 | n + 3 |
| `SET_PIN 1`, `SET_PIN 0`, `DELAY n` | 1 | n + 2 | n + 3 |

With n = 0..3 that gives duty cycles 2/3, 3/4, 4/5, 5/6 and 1/3, 1/4, 1/5, 1/6, with periods of 3 to 6 clocks (measured on the RTL for every n, both programs). Both output pins are free: use `SET_PIN 3` and `SET_PIN 0` instead to drive the same waveform on both.

<!-- listing:pwm_high -->
| Slot | Instruction | Value on `ui[7:2]` |
| :-: | :-- | :-: |
| 0 | `SET_PIN 1` | `0x19` |
| 1 | `DELAY 1` | `0x31` |
| 2 | `SET_PIN 0` | `0x18` |
<!-- /listing -->

<!-- wave:pwm_high -->
```
clock    |012345678901234567890123
         |0         1         2   
PIO_OUT0 |##_###_###_###_###_###_#
```

<!-- listing:pwm_low -->
| Slot | Instruction | Value on `ui[7:2]` |
| :-: | :-- | :-: |
| 0 | `SET_PIN 1` | `0x19` |
| 1 | `SET_PIN 0` | `0x18` |
| 2 | `DELAY 3` | `0x33` |
<!-- /listing -->

<!-- wave:pwm_low -->
```
clock    |012345678901234567890123
         |0         1         2   
PIO_OUT0 |#__#_____#_____#_____#__
```

The first period is shorter than the rest (X starts at 0). The duty cycle is a property of the program: there is no input to change it while running; reload the ring (three STROBEs) to change it.

## 4. Pull a nibble, invert it

The smallest use of the parallel port: `PULL` waits for STROBE and loads `DATA_IN` into `SR`, `INV` inverts it, `SET_X 0` is the filler. Useful as a first "does my board work" program:
SR shows the data on `uo[7:4]`, then its complement stays there.

<!-- listing:pull_inv -->
| Slot | Instruction | Value on `ui[7:2]` |
| :-: | :-- | :-: |
| 0 | `PULL` | `0x28` |
| 1 | `INV` | `0x38` |
| 2 | `SET_X 0` | `0x20` |
<!-- /listing -->

<!-- wave:pull_inv -->
```
clock   |01234567
        |0       
STROBE  |__#_____
DATA    |66666666
STALLED |##__####
SR_DONE |########
SR      |..699999
```

Here STROBE rises at clock 2 with `DATA` = 6: `SR` becomes `6`, then `9` one clock later. Holding STROBE high does not repeat it: only a rising edge counts.

## 5. Three-state output sequencer

`SET_PIN` writes both outputs. Three `SET_PIN`s walk the two pins through three states per three clocks: `01`, `11`, `10`, a 2-bit "Gray-like" sequence
(a stepper-motor style drive, or two overlapping phases). A three-slot ring gives three states per pass; for a fourth state replace one `SET_PIN` by a `SHIFT`, which also writes both pins, or hold a state longer with a `DELAY` slot (example 3).

<!-- listing:sequencer -->
| Slot | Instruction | Value on `ui[7:2]` |
| :-: | :-- | :-: |
| 0 | `SET_PIN 1` | `0x19` |
| 1 | `SET_PIN 3` | `0x1B` |
| 2 | `SET_PIN 2` | `0x1A` |
<!-- /listing -->

<!-- wave:sequencer -->
```
clock    |012345678901234
         |0         1    
PIO_OUT0 |##_##_##_##_##_
PIO_OUT1 |_##_##_##_##_##
```

## 6. Triggered pulse train

`WAIT PIN1 HIGH` stalls (STALLED = 1) until the input goes high, then two `SET_PIN`s make a one-clock pulse. While the input stays high the pulse repeats every three clocks;
when it falls the engine stops in `WAIT` again. A gated oscillator; with a one-clock trigger it is a pulse generator with a fixed latency, as long as the engine is already waiting when the trigger arrives.

<!-- listing:trigger -->
| Slot | Instruction | Value on `ui[7:2]` |
| :-: | :-- | :-: |
| 0 | `WAIT PIN1 HIGH` | `0x0B` |
| 1 | `SET_PIN 1` | `0x19` |
| 2 | `SET_PIN 0` | `0x18` |
<!-- /listing -->

<!-- wave:trigger -->
```
clock    |0123456789012345678901
         |0         1         2 
PIO_IN1  |_____########_________
PIO_OUT0 |______#__#__#_________
STALLED  |#####________#########
```

`PIO_IN[1]` is high for clocks 5 to 12: pulses at 6, 9 and 12, then `STALLED` returns. The pulse comes one clock after the input is seen (the `WAIT` itself takes the clock in which the pin is high).

## 7. SPI slave / serial receiver

The input side of SPI: an external master supplies SCK on `PIO_IN[1]` and MOSI on `PIO_IN[0]`. `WAIT PIN1 HIGH` waits for the clock to rise, `SHIFT` samples the data into `SR`,
`WAIT PIN1 LOW` waits for the clock to fall. Four SCK pulses move one nibble into `SR`; `SR` is always the last four bits received, and `SR_DONE` marks every fourth.

<!-- listing:spi_slave -->
| Slot | Instruction | Value on `ui[7:2]` |
| :-: | :-- | :-: |
| 0 | `WAIT PIN1 HIGH` | `0x0B` |
| 1 | `SHIFT SIDE=0 PIN=0` | `0x10` |
| 2 | `WAIT PIN1 LOW` | `0x09` |
<!-- /listing -->

The master sends `1 0 1 1`, then `0 1 0 0`, four clocks per bit.

<!-- wave:spi_slave -->
```
clock   |012345678901234567890123456789012345
        |0         1         2         3     
PIO_IN1 |_##__##__##__##__##__##__##__##_____
PIO_IN0 |####____########____####____________
STALLED |#_###_###_###_###_###_###_###_######
SR_DONE |##____________####____________######
SR      |..111122225555BBBB6666DDDDAAAA444444
```

- `SR` runs `1`, `2`, `5`, `B`, `6`, `D`, `A`, `4`: the sliding window of the bit stream. After four bits it holds `B` (`1011`) and `SR_DONE` is high; after eight it holds `4` (`0100`).
- Bits are sampled on SCK high (a rising-edge sampler, SPI mode 0 or 3). The `SHIFT` also drives the outputs: `PIO_OUT[0]` repeats each bit four bits later (the bit that falls out of `SR`) and `PIO_OUT[1]` stays 0. This is an echo, not a reply channel: a slave that answers needs data in `SR`, which only `PULL` or an auto-pull `SHIFT` can load.
- **Frame alignment.** `SR_DONE` counts from reset, so it only marks word boundaries if you started at one. To realign, hold PROG_MODE high for one clock with STROBE low: the bit counter restarts and the program is untouched.
  `test_spi_slave_frame_resync_with_prog_mode` does this after two bits and `SR_DONE` then arrives after four more.

## 8. Four-clock delay line and input history

Three `SHIFT`s in a row sample `PIO_IN[0]` every clock. `PIO_OUT[0]` is the oldest of the last four samples, so the output is the input **delayed by exactly four clocks**,
and `SR` on `uo[7:4]` is a four-sample window of the input: a tiny logic analyser. `SR_DONE` pulses every fourth clock.

<!-- listing:delay_line -->
| Slot | Instruction | Value on `ui[7:2]` |
| :-: | :-- | :-: |
| 0 | `SHIFT SIDE=0 PIN=0` | `0x10` |
| 1 | `SHIFT SIDE=0 PIN=0` | `0x10` |
| 2 | `SHIFT SIDE=0 PIN=0` | `0x10` |
<!-- /listing -->

A single pulse at clock 2 and a double pulse at clocks 8 and 9:

<!-- wave:delay_line -->
```
clock    |01234567890123456789
         |0         1         
PIO_IN0  |__#_____##__________
PIO_OUT0 |______#_____##______
SR_DONE  |___#___#___#___#___#
SR       |..1248..136C8.......
```

The output pulses appear at clocks 6, 12 and 13. Use `PIN=1` in the `SHIFT`s to watch `PIO_IN[1]` instead.

## 9. What does not fit

Useful to know before designing your own:

| Want | Why not |
| :-- | :-- |
| LSB-first serial | `SR` only shifts left; the MSB goes out first |
| More than 4 bits per word | `SR` is 4 bits; chain nibbles with STROBE |
| Loops with a body of several instructions | `JMP` goes back exactly one slot |
| Counts above 3 | `X` is 2 bits; combine `DELAY` slots or repeat the nibble |
| UART start/stop bits inside the program | three slots: the serializer needs all of them |
| Chip select | only two output pins: use a GPIO of the controlling microcontroller |
| Changing the duty cycle while running | the delay is in the instruction; reload the ring |

---

## Writing your own

```sh
python3 tools/pio.py asm "SET_PIN 1" "DELAY 3" "SET_PIN 0"     # table + ui_in sequence to load it
python3 tools/pio.py wave spi_slave                            # program and waveform of an example
python3 tools/pio.py list
```

To get a waveform for a program of your own, add an entry to `tools/pio_examples.py` (program text, a function `ui(c)` giving `ui_in` for each clock, which lanes to draw), then
`python3 tools/pio.py docs --update docs/EXAMPLES.md` after adding the two marker lines for it (`<!-- listing:NAME -->` and `<!-- wave:NAME -->`). `make -B` in `test/` then also runs it on the RTL
and compares the pins with the model.
