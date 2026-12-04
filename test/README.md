# Tests

`make -B` (cocotb + iverilog) runs `test.py`:

- directed tests with hand-computed expectations: reset, a 4-bit full-duplex SPI mode 0 transfer (MOSI / MISO / SCK timing, several data values), `SET_PIN` modes, `WAIT` stalls, `JMP` and counted `JMP x--` loops, `DELAY` timing, `PULL` / `INV`, re-programming;
- a random test: 60 random programs (all 64 instructions) with random inputs, mid-run resets and partial re-programming, compared with `model.py` on every clock. In RTL simulation the instruction ring is compared as well.

`model.py` is a cycle-exact Python model written from `docs/info.md`. All inputs change on the falling clock edge and outputs are read on the falling edge, so the same tests run unchanged on the gate-level netlist (`make -B GATES=yes`, done by the `gds` workflow). The instruction ring has no reset, so `STALLED` (`uo_out[3]`) is unknown until three instructions have been loaded; the tests account for that.
