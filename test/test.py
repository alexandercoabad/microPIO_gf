# SPDX-FileCopyrightText: © 2026 Alexander Co Abad
# SPDX-License-Identifier: Apache-2.0
"""tt_um_micro_pio: directed tests with hand-computed expectations, plus random programs and
inputs compared with model.py on every clock (RTL and gate level).

All inputs change on the falling clock edge and outputs are read on the falling edge, half a
clock after the rising edge that updated them, so the same tests also pass on the gate-level
netlist with the gf180mcu models' unit delays.
"""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from model import (JMP, WAIT, SHIFT, SET_PIN, SET_X, PULL, DELAY, INV, NOP, MicroPIO, inst)

PROG, STROBE = 0x01, 0x02


def ui_word(prog=0, strobe=0, pio_in=0, data=0):
    return prog | (strobe << 1) | ((pio_in & 3) << 2) | ((data & 0xF) << 4)


class Bench:
    def __init__(self, dut):
        self.dut, self.m, self.trace, self.rst = dut, MicroPIO(), [], 1

    async def start(self):
        d = self.dut
        cocotb.start_soon(Clock(d.clk, 40, unit="ns").start())       # 25 MHz
        d.rst_n.value, d.ui_in.value = 0, 0
        await FallingEdge(d.clk)
        self.m.async_reset()
        # reset is released with PROG_MODE = 1: the ring has no reset, so whatever it holds must
        # not run before the first program is loaded
        for _ in range(4):
            await self.tick(PROG, rst_n=0)
        await self.tick(PROG)

    def _read(self):
        s = str(self.dut.uo_out.value)
        return s

    def _check(self):
        s = self._read()
        val, mask = self.m.uo()
        got = 0
        for i, ch in enumerate(reversed(s)):                         # LSB first
            bit = 1 << i
            if ch in "01":
                got |= int(ch) << i
            elif mask & bit:
                raise AssertionError(f"uo_out bit {i} is {ch}, expected {(val >> i) & 1} (uo_out={s})")
        assert (got ^ val) & mask == 0, f"uo_out {got:#04x}, model {val:#04x} (mask {mask:#04x}, ui_in {self.m.last_ui:#04x}, ring {self.m.slots}, tick {len(self.trace)})"
        self.trace.append(got if all(c in "01" for c in s) else None)
        self._check_ring()

    def _check_ring(self):
        """RTL simulation only: the instruction ring itself must match the model (the netlist has no such signal)"""
        if not self.m.imem_known:
            return
        try:
            imem = self.dut.user_project.imem.value
        except AttributeError:
            return
        t = str(imem)
        if "x" in t.lower() or "z" in t.lower():
            return
        v = int(t, 2)
        ring = [v & 63, (v >> 6) & 63, (v >> 12) & 63]
        assert ring == self.m.slots, f"instruction ring {ring}, model {self.m.slots} (tick {len(self.trace)}, ui_in {self.m.last_ui:#04x})"

    async def tick(self, ui, rst_n=1):
        """one clock: at the falling edge check the outputs, then apply ui_in / rst_n"""
        await FallingEdge(self.dut.clk)
        self._check()
        self.dut.ui_in.value = ui
        if rst_n != self.rst:
            self.dut.rst_n.value = rst_n
            if rst_n == 0:
                self.m.async_reset()
            self.rst = rst_n
        self.m.step(ui, rst_n)

    async def run(self, ui, n):
        for _ in range(n):
            await self.tick(ui() if callable(ui) else ui)

    async def load(self, prog):
        """program the three ring slots (PROG_MODE = 1, STROBE pulse per instruction)"""
        assert len(prog) == 3
        for i in prog:
            await self.tick(ui_word(prog=1) | (i << 2))
            await self.tick(ui_word(prog=1, strobe=1) | (i << 2))
        await self.tick(ui_word(prog=1))

    async def last(self):
        """observe the outputs once more (one more clock with the same inputs, so the model stays in step)"""
        await self.tick(self.m.last_ui)

    async def exec(self, ui, n):
        """run n clocks with ui_in = ui (PROG_MODE = 0) right after load(); returns the n + 1 observed
        uo_out values S0..Sn: S0 = before the first instruction runs, Sj = after the j-th clock"""
        for _ in range(n):
            await self.tick(ui)
        await self.last()
        out = self.trace[-(n + 1):]
        assert None not in out
        return out


def f(v, k):
    return (v >> k) & 1


# ---------------------------------------------------------------------------------------
@cocotb.test()
async def test_reset(dut):
    b = Bench(dut)
    await b.start()
    await b.last()
    # SR = 0, PIO_OUT = 0, SR_DONE = 1 (bit counter 0); STALLED is unknown until a program is loaded
    s = str(dut.uo_out.value)
    assert s[:4] == "0000" and s[5] == "1" and s[6:] == "00", f"after reset uo_out = {s}"


@cocotb.test()
async def test_spi_mode0_transfers(dut):
    """3-slot program: SHIFT (auto-pull, SCK = 0), SET_PIN (SCK = 1, MOSI kept), filler.
    Each transfer moves a nibble out on MOSI = PIO_OUT[0] (MSB first, valid while SCK = 1)
    and in from MISO = PIO_IN[0]; the received nibble ends up in SR = uo_out[7:4]."""
    b = Bench(dut)
    await b.start()
    await b.load([inst(SHIFT, 0b100), inst(SET_PIN, 0b110), NOP])

    for tx, miso in ((0xA, 0xC), (0x5, 0x3), (0xF, 0x0), (0x1, 0x8), (0x0, 0xF)):
        # SHIFT runs at clocks 0, 3, 6, 9 and samples MISO (PIO_IN[0]) only then: show the wrong
        # value in between so a mis-timed sample would be caught. Clock 0 carries the STROBE edge.
        for c in range(13):
            k = c // 3
            bit = f(miso, 3 - k) if k < 4 else 0
            pin = bit if c % 3 == 0 else 1 - bit
            await b.tick(ui_word(strobe=int(c == 0), pio_in=pin, data=tx))
        await b.last()
        S = b.trace[-14:]
        assert None not in S
        sck = [f(v, 1) for v in S[1:13]]
        assert sck == [0, 1, 1, 0, 1, 1, 0, 1, 1, 0, 1, 1], f"SCK {sck}"
        mosi = [f(v, 0) for v in S[1:13]]
        assert mosi == [f(tx, 3)] * 3 + [f(tx, 2)] * 3 + [f(tx, 1)] * 3 + [f(tx, 0)] * 3, f"MOSI {mosi} for {tx:#x}"
        assert S[10] >> 4 == miso and f(S[10], 2) == 1, f"MISO: SR = {S[10] >> 4:#x}, expected {miso:#x}"
        assert f(S[13], 3) == 1 and S[13] >> 4 == miso, "stalled waiting for the next auto-pull, SR kept"


@cocotb.test()
async def test_set_pin_modes(dut):
    """SET_PIN: op[2]=0 writes both outputs; op[2]=1 writes only PIO_OUT[1] (side-set)."""
    b = Bench(dut)
    await b.start()
    await b.load([inst(SET_PIN, 0b001), inst(SET_PIN, 0b110), inst(SET_PIN, 0b010)])
    S = await b.exec(0, 6)
    assert [v & 3 for v in S] == [0b00, 0b01, 0b11, 0b10, 0b01, 0b11, 0b10]


@cocotb.test()
async def test_wait_stalls_until_pin(dut):
    """WAIT stalls (STALLED = 1) until PIO_IN[pin] == polarity."""
    b = Bench(dut)
    await b.start()
    # WAIT for PIO_IN[1] == 1 (op = 0b011: polarity 1, pin 1), then SET_PIN 11, then SET_PIN 00
    await b.load([inst(WAIT, 0b011), inst(SET_PIN, 0b011), inst(SET_PIN, 0b000)])
    S = await b.exec(ui_word(pio_in=0b01), 5)       # PIO_IN[1] = 0: stalled, outputs stay 0
    assert all(f(v, 3) == 1 and v & 3 == 0 for v in S[1:])
    S = await b.exec(ui_word(pio_in=0b10), 3)       # PIO_IN[1] = 1: WAIT passes, SET_PIN 11 runs
    assert f(S[1], 3) == 0 and S[1] & 3 == 0 and S[2] & 3 == 0b11 and S[3] & 3 == 0b00
    # inverted polarity: wait for PIO_IN[0] == 0 (op = 0b000)
    await b.load([inst(WAIT, 0b000), inst(SET_PIN, 0b001), inst(SET_PIN, 0b000)])
    S = await b.exec(ui_word(pio_in=0b01), 4)
    assert all(f(v, 3) == 1 for v in S[1:])


@cocotb.test()
async def test_jmp_unconditional_goes_back_one_slot(dut):
    """JMP (op[2]=0) jumps back one slot: [SET_PIN 01, JMP, SET_PIN 11] loops on the first two."""
    b = Bench(dut)
    await b.start()
    await b.load([inst(SET_PIN, 0b001), inst(JMP, 0), inst(SET_PIN, 0b011)])
    S = await b.exec(0, 20)
    assert all(v & 3 == 0b01 for v in S[1:]), "SET_PIN 11 in slot 2 must never run"


@cocotb.test()
async def test_counted_loop(dut):
    """JMP with op[2]=1 jumps back while X != 0 and decrements X. [SET_X 2, SHIFT in 1, JMP x--]
    runs the SHIFT three times per pass (X + 1), so SR fills as a thermometer 0001 0011 0111 1111."""
    b = Bench(dut)
    await b.start()
    await b.load([inst(SET_X, 2), inst(SHIFT, 0b000), inst(JMP, 0b100)])
    S = await b.exec(ui_word(pio_in=0b01), 10)
    # SET_X, SHIFT, JMP, SHIFT, JMP, SHIFT, JMP (X = 0: falls through), SET_X, SHIFT, JMP
    assert [v >> 4 for v in S] == [0, 0, 1, 1, 3, 3, 7, 7, 7, 15, 15]


@cocotb.test()
async def test_delay_holds_for_x_cycles(dut):
    """[SET_X 3, DELAY, SET_PIN 01]: DELAY occupies X + 1 = 4 cycles before SET_PIN runs."""
    b = Bench(dut)
    await b.start()
    await b.load([inst(SET_X, 3), inst(DELAY, 0), inst(SET_PIN, 0b001)])
    S = await b.exec(0, 7)
    assert [v & 3 for v in S] == [0, 0, 0, 0, 0, 0, 1, 1]


@cocotb.test()
async def test_pull_and_inv(dut):
    """[PULL, INV, filler]: PULL stalls until STROBE rises, loads SR = DATA_IN; INV flips SR."""
    b = Bench(dut)
    await b.start()
    await b.load([inst(PULL), inst(INV), NOP])
    S = await b.exec(ui_word(data=0x6), 3)                 # stalled in PULL, SR untouched
    assert all(f(v, 3) == 1 and v >> 4 == 0 for v in S)
    S = await b.exec(ui_word(strobe=1, data=0x6), 2)       # STROBE rises: PULL runs, then INV
    assert S[1] >> 4 == 0x6 and f(S[1], 2) == 1 and f(S[1], 3) == 0 and S[2] >> 4 == 0x9
    # STROBE held high is not a new rising edge: the next PULL stalls again
    S = await b.exec(ui_word(strobe=1, data=0x6), 4)
    assert f(S[-1], 3) == 1 and S[-1] >> 4 == 0x9


@cocotb.test()
async def test_reprogram_in_prog_mode(dut):
    """Re-entering PROG_MODE replaces the program (and clears the bit counter and X)."""
    b = Bench(dut)
    await b.start()
    await b.load([inst(SET_X, 1), inst(SHIFT, 0b100), inst(JMP, 0)])
    await b.exec(ui_word(data=0x9), 6)
    await b.load([inst(SET_PIN, 0b011), inst(SET_PIN, 0b000), inst(SET_PIN, 0b001)])
    S = await b.exec(0, 6)
    assert {v & 3 for v in S[1:]} == {0b11, 0b00, 0b01}


def random_ui(rng, mode):
    if mode == "prog":
        return ui_word(prog=1, strobe=rng.randrange(2), pio_in=rng.randrange(4), data=rng.randrange(16))
    return ui_word(prog=0, strobe=int(rng.random() < 0.3), pio_in=rng.randrange(4), data=rng.randrange(16))


@cocotb.test()
async def test_random_programs_vs_model(dut):
    """Random programs (all 64 instructions, including JMP, DELAY, WAIT) with random inputs, random
    re-programming and random resets, compared with the model on every clock."""
    b = Bench(dut)
    await b.start()
    rng = random.Random(0x91A)
    for _ in range(60):
        await b.load([rng.randrange(64) for _ in range(3)])
        for _ in range(rng.choice((40, 80, 160))):
            await b.tick(random_ui(rng, "run"))
        if rng.random() < 0.2:                      # mid-run asynchronous reset
            await b.tick(random_ui(rng, "run"), rst_n=0)
            await b.tick(random_ui(rng, "run"), rst_n=0)
            await b.tick(random_ui(rng, "run"))
        if rng.random() < 0.3:                      # PROG_MODE toggled with the ring partly loaded
            for _ in range(rng.randrange(1, 9)):
                await b.tick(random_ui(rng, "prog"))
    await b.last()
