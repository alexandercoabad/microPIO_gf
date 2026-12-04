![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# microPIO

A tiny programmable-I/O engine for the Tiny Tapeout micro tile (clk, rst_n, 8 inputs, 8 outputs, no bidirectional pins).
Three 6-bit instructions run in a ring, one per clock, and bit-bang two output pins with exact timing: SPI, UART-like
serial, PWM and similar protocols, with no CPU.

- 8 opcodes: `JMP` / `JMP x--`, `WAIT`, `SHIFT` (with auto-pull), `SET_PIN` (with side-set), `SET_X`, `PULL`, `DELAY`, `INV`
- a shared 4-bit shift register on `uo[7:4]`, `SR_DONE` and `STALLED` status outputs
- the program is loaded through the input pins (PROG_MODE + STROBE), three instructions, no external memory
- [Datasheet: instruction set, programming procedure, SPI example, pins](docs/info.md)
- [**Example programs**](docs/EXAMPLES.md): SPI master (adjustable rate), SPI slave, nibble serializer with a counted loop, PWM, triggered pulses, delay line, sequencer, with waveforms
- `src/project.v`: one file, `tt_um_micro_pio`
- Author: Alexander Co Abad, Discord `alexandercoabad_25756`

## Hardening result

From the GitHub Actions `gds` run of this repository (commit `8a3e03d`): 189 cells, 29 flip-flops, **69.0 % utilisation** of the micro tile, 4035 um of wire,
Tiny Tapeout precheck 17 of 17 passed, gate-level test passed, linter clean.

## Tests

```sh
cd test && make -B                                  # 24 cocotb tests (RTL); the gds workflow repeats them on the gate-level netlist
python3 tools/pio.py docs --check docs/EXAMPLES.md  # the waveforms in docs/EXAMPLES.md are what the model produces
```

- `test/test.py`: directed tests with hand-computed expectations, plus random programs and inputs compared with the cycle-exact Python model (`test/model.py`) on every clock.
- `test/test_examples.py`: every example program on the chip, compared with the model, with the documented waveform, and with properties worked out by hand (bit order, SCK period, delays, windows, frame resync).
  The tests caught two mistakes in the first draft of the examples (state left over between programs, a misread SCK period), and they fail when the RTL is deliberately broken (checked with six mutations of `project.v`).

## Tools

```sh
python3 tools/pio.py asm "SET_X 3" "SHIFT AUTOPULL" "JMP X--"   # assemble three instructions, print the table and the ui_in load sequence
python3 tools/pio.py list                                       # the examples
python3 tools/pio.py wave spi_slave                             # program and waveform of one example
```

The examples live in `tools/pio_examples.py` (program text plus stimulus); no hardware or simulator is needed to look at a waveform.

## About Tiny Tapeout

Tiny Tapeout is an educational project that makes it easier and cheaper than ever to get your digital and analog designs manufactured on a real chip. Learn more at https://tinytapeout.com.

## Enable GitHub actions to build the results page

- [Enabling GitHub Pages](https://tinytapeout.com/faq/#my-github-action-is-failing-on-the-pages-part)

## Resources

- [FAQ](https://tinytapeout.com/faq/)
- [Digital design lessons](https://tinytapeout.com/digital_design/)
- [Learn how semiconductors work](https://tinytapeout.com/siliwiz/)
- [Join the community](https://tinytapeout.com/discord)
- [Build your design locally](https://www.tinytapeout.com/guides/local-hardening/)

## What next?

- [Submit your design to the next shuttle](https://app.tinytapeout.com/).
- Edit [this README](README.md) and explain your design, how it works, and how to test it.
- Share your project on your social network of choice:
  - LinkedIn [#tinytapeout](https://www.linkedin.com/search/results/content/?keywords=%23tinytapeout) [@TinyTapeout](https://www.linkedin.com/company/100708654/)
  - Mastodon [#tinytapeout](https://chaos.social/tags/tinytapeout) [@matthewvenn](https://chaos.social/@matthewvenn)
  - X (formerly Twitter) [#tinytapeout](https://twitter.com/hashtag/tinytapeout) [@tinytapeout](https://twitter.com/tinytapeout)
  - Bluesky [@tinytapeout.com](https://bsky.app/profile/tinytapeout.com)
