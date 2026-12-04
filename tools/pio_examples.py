"""The example programs: source text, stimulus and which waveform lanes to draw.

Shared by tools/pio.py (documentation waveforms) and test/test_examples.py (RTL / gate-level tests),
so the waveforms in docs/EXAMPLES.md are the ones the chip is tested against.

Every `ui(c)` returns ui_in for clock c, counted from the first clock after the program is loaded
and PROG_MODE released (the engine starts at slot 0).
"""


def ui_word(strobe=0, pio_in=0, data=0):
    return (strobe << 1) | ((pio_in & 3) << 2) | ((data & 0xF) << 4)


def sampled(pairs):
    """bit value for a pin that is only looked at by SHIFT: pairs = [(clock_of_SHIFT, bit), ...].
    The pin holds each bit from just after the previous SHIFT up to and including its own clock,
    so a SHIFT that is one clock early or late would read the wrong value."""
    pairs = sorted(pairs)

    def f(c):
        for t, b in pairs:
            if c <= t:
                return b
        return 0
    return f


# -- SPI master, slowed down with DELAY ------------------------------------------------------------
# SHIFT runs at clocks 0, 3, 8, 13 (the first DELAY passes in one clock because X starts at 0)
_miso_slow = sampled([(0, 1), (3, 1), (8, 0), (13, 0)])                       # receives 0xC

# -- nibble serializer, counted loop ---------------------------------------------------------------
_miso_ser = sampled([(3, 1), (5, 1), (7, 0), (9, 0), (22, 0), (24, 0), (26, 1), (28, 1)])   # 0xC, then 0x3

# -- SPI slave receiver: an external master sends 1 0 1 1 | 0 1 0 0, 4 clocks per bit ---------------
_slave_bits = [1, 0, 1, 1, 0, 1, 0, 0]


def _slave(c):
    k, ph = divmod(c, 4)
    if k >= len(_slave_bits):
        return 0
    return ui_word(pio_in=((1 if ph in (1, 2) else 0) << 1) | _slave_bits[k])     # PIO_IN[1] = SCK, PIO_IN[0] = MOSI


# -- delay line: single pulse at clock 2, double pulse at clocks 8-9 -----------------------------------
_pulses = {2, 8, 9}

EXAMPLES = [
    dict(name="spi_slow", title="SPI mode 0 master with an adjustable clock rate (DELAY)",
         prog=["SHIFT AUTOPULL SIDE=0 PIN=0", "DELAY 2", "SET_PIN SIDE=1"],
         ui=lambda c: ui_word(strobe=int(c == 0), pio_in=_miso_slow(c), data=0xA),
         n=24, lanes=["STROBE", "DATA", "PIO_IN0", "PIO_OUT0", "PIO_OUT1", "STALLED", "SR_DONE", "SR"]),

    dict(name="serializer", title="Nibble serializer with a counted loop (JMP x--), two nibbles",
         prog=["SET_X 3", "SHIFT AUTOPULL SIDE=0 PIN=0", "JMP X--"],
         ui=lambda c: ui_word(strobe=int(c in (3, 22)), pio_in=_miso_ser(c), data=0xA if c < 20 else 0x5),
         n=36, lanes=["STROBE", "DATA", "PIO_IN0", "PIO_OUT0", "STALLED", "SR_DONE", "SR"]),

    dict(name="pwm_high", title="Square wave / PWM, mostly high (DELAY 1: 3 high, 1 low)",
         prog=["SET_PIN 1", "DELAY 1", "SET_PIN 0"], ui=lambda c: 0,
         n=24, lanes=["PIO_OUT0"]),

    dict(name="pwm_low", title="Square wave / PWM, mostly low (DELAY 3: 1 high, 5 low)",
         prog=["SET_PIN 1", "SET_PIN 0", "DELAY 3"], ui=lambda c: 0,
         n=24, lanes=["PIO_OUT0"]),

    dict(name="sequencer", title="Three-state output sequencer",
         prog=["SET_PIN 1", "SET_PIN 3", "SET_PIN 2"], ui=lambda c: 0,
         n=15, lanes=["PIO_OUT0", "PIO_OUT1"]),

    dict(name="trigger", title="Triggered pulse train (WAIT)",
         prog=["WAIT PIN1 HIGH", "SET_PIN 1", "SET_PIN 0"],
         ui=lambda c: ui_word(pio_in=2 if 5 <= c <= 12 else 0),
         n=22, lanes=["PIO_IN1", "PIO_OUT0", "STALLED"]),

    dict(name="spi_slave", title="SPI slave / serial receiver (WAIT + SHIFT)",
         prog=["WAIT PIN1 HIGH", "SHIFT SIDE=0 PIN=0", "WAIT PIN1 LOW"],
         ui=_slave,
         n=36, lanes=["PIO_IN1", "PIO_IN0", "STALLED", "SR_DONE", "SR"]),

    dict(name="delay_line", title="Four-clock delay line and input history (SHIFT x 3)",
         prog=["SHIFT SIDE=0 PIN=0"] * 3,
         ui=lambda c: ui_word(pio_in=int(c in _pulses)),
         n=20, lanes=["PIO_IN0", "PIO_OUT0", "SR_DONE", "SR"]),

    dict(name="pull_inv", title="Parallel load and invert (PULL, INV)",
         prog=["PULL", "INV", "SET_X 0"],
         ui=lambda c: ui_word(strobe=int(c == 2), data=0x6),
         n=8, lanes=["STROBE", "DATA", "STALLED", "SR_DONE", "SR"]),
]
