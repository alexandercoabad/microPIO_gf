# SPDX-FileCopyrightText: © 2026 Alexander Co Abad
# SPDX-License-Identifier: Apache-2.0
"""The example programs of docs/EXAMPLES.md on the chip (RTL and gate level).

For every example three things are checked:
  1. clock by clock against model.py (the Bench does this on every tick);
  2. the pins equal the waveform that tools/pio.py prints into docs/EXAMPLES.md, and that file is up to date;
  3. properties worked out by hand (bit order, periods, delays, windows), independent of the model.
"""

import os
import sys

import cocotb

from test import Bench, ui_word as raw_ui      # noqa: F401  (Bench checks every clock against the model)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import pio                                      # noqa: E402
from pio_examples import EXAMPLES, ui_word      # noqa: E402

EX = {e["name"]: e for e in EXAMPLES}


def bit(v, k):
    return (v >> k) & 1


def out0(S):  return [bit(v, 0) for v in S]       # PIO_OUT[0]
def out1(S):  return [bit(v, 1) for v in S]       # PIO_OUT[1]
def done(S):  return [bit(v, 2) for v in S]       # SR_DONE
def stall(S): return [bit(v, 3) for v in S]       # STALLED
def sr(S):    return [v >> 4 for v in S]          # SR


def rising(x):
    return [i for i in range(1, len(x)) if x[i] and not x[i - 1]]


async def reset(b):
    """asynchronous reset with PROG_MODE = 1, exactly like Bench.start(): SR, PIO_OUT, X and the bit counter go to 0"""
    for _ in range(4):
        await b.tick(1, rst_n=0)
    await b.tick(1)


async def run_prog(b, prog, ui_fn, n):
    """reset, program the ring, run n clocks; returns the n uo_out values after clocks 0..n-1"""
    await reset(b)
    await b.load(prog)
    for c in range(n):
        await b.tick(ui_fn(c))
    await b.last()
    S = b.trace[-(n + 1):]
    assert None not in S
    return S[1:]


async def run_example(dut, name):
    ex = EX[name]
    b = Bench(dut)
    await b.start()
    return await run_prog(b, pio.assemble(ex["prog"]), ex["ui"], ex["n"]), ex


# ---------------------------------------------------------------------------------------
@cocotb.test()
async def test_docs_are_up_to_date(dut):
    """docs/EXAMPLES.md contains exactly the waveforms the model produces"""
    assert pio.docs(os.path.join(HERE, "..", "docs", "EXAMPLES.md"), update=False) == 0


@cocotb.test()
async def test_every_example_matches_its_documented_waveform(dut):
    """the pins show what pio.py drew in the documentation (which is the model's output)"""
    b = Bench(dut)
    await b.start()
    for ex in EXAMPLES:
        prog = pio.assemble(ex["prog"])
        S = await run_prog(b, prog, ex["ui"], ex["n"])
        _, expect = pio.simulate(prog, ex["ui"], ex["n"])
        assert S == expect, f"{ex['name']}: pins {[hex(v) for v in S]} != documented {[hex(v) for v in expect]}"


@cocotb.test()
async def test_spi_slow_divider(dut):
    """SCK rises at clocks 2, 7, 12, 17 (period n + 3 = 5); MOSI is 1 0 1 0 at those edges, MISO 1 1 0 0 arrives in SR.
    MOSI changes at each SHIFT: 2 clocks before the first SCK edge (X starts at 0, the first DELAY is one clock), n + 2 = 4 before the others."""
    S, ex = await run_example(dut, "spi_slow")
    sck = rising(out1(S))
    assert sck == [2, 7, 12, 17], f"SCK rising edges {sck}"
    assert [out0(S)[c] for c in sck] == [1, 0, 1, 0], "MOSI = 0xA, MSB first, valid while SCK is high"
    assert [sck[i + 1] - sck[i] for i in range(3)] == [5, 5, 5], "period = DELAY + 3 clocks"
    # MOSI is updated by the SHIFTs at clocks 0, 3, 8, 13: it changes (1 -> 0 -> 1 -> 0) at 3, 8, 13
    assert [c for c in range(1, len(S)) if out0(S)[c] != out0(S)[c - 1]] == [3, 8, 13]
    assert [e - s for e, s in zip(sck, [0, 3, 8, 13])] == [2, 4, 4, 4], "setup time before each SCK rise: n clocks less for the first bit"
    assert sr(S)[-1] == 0xC and done(S)[-1] == 1 and stall(S)[-1] == 1


@cocotb.test()
async def test_spi_slow_all_rates(dut):
    """DELAY 0..3 gives SCK = clk / (n + 3): the gap between rising edges, for every n"""
    b = Bench(dut)
    await b.start()
    for n in range(4):
        prog = pio.assemble(["SHIFT AUTOPULL SIDE=0 PIN=0", f"DELAY {n}", "SET_PIN SIDE=1"])
        S = await run_prog(b, prog, lambda c: ui_word(strobe=int(c == 0), data=0xA), 6 + 4 * (n + 3))
        sck = rising(out1(S))
        assert len(sck) == 4 and sck[0] == 2, f"n={n}: {sck}"
        assert [sck[i + 1] - sck[i] for i in range(3)] == [n + 3] * 3, f"n={n}: SCK edges {sck}"
        assert [out0(S)[c] for c in sck] == [1, 0, 1, 0], f"n={n}: MOSI"


@cocotb.test()
async def test_serializer_counted_loop(dut):
    """one STROBE = exactly four bits, MSB first, 2 clocks each, then the engine waits again; works twice."""
    S, ex = await run_example(dut, "serializer")
    assert [out0(S)[c] for c in (3, 5, 7, 9)] == [1, 0, 1, 0], "0xA"
    assert [out0(S)[c] for c in (22, 24, 26, 28)] == [0, 1, 0, 1], "0x5"
    for start in (3, 22):
        assert all(out0(S)[start + 2 * k] == out0(S)[start + 2 * k + 1] for k in range(3)), "each bit lasts two clocks"
    assert sr(S)[9] == 0xC and sr(S)[28] == 0x3, "received nibbles (PIO_IN[0] = 1 1 0 0, then 0 0 1 1)"
    assert all(stall(S)[c] for c in range(11, 22)) and all(stall(S)[c] for c in range(30, 36)), "waits for the next STROBE"
    assert not any(stall(S)[c] for c in range(3, 10)), "never stalls inside a nibble"


@cocotb.test()
async def test_strobe_must_meet_the_waiting_instruction(dut):
    """a STROBE edge is only seen by the instruction that is executing in that clock: at clock 0 the ring is on SET_X, so it is missed"""
    b = Bench(dut)
    await b.start()
    prog = pio.assemble(EX["serializer"]["prog"])
    S = await run_prog(b, prog, lambda c: ui_word(strobe=int(c == 0), data=0xA), 12)
    assert all(v == 0 for v in out0(S)) and all(stall(S)[2:]), "no bits were sent: the edge arrived while SET_X was running"
    S = await run_prog(b, prog, lambda c: ui_word(strobe=int(c in (0, 3)), data=0xA), 12)
    assert out0(S)[3] == 1 and not stall(S)[3], "a second edge, now seen by SHIFT, starts the nibble"


@cocotb.test()
async def test_pwm_period_and_duty(dut):
    """[SET_PIN 1, DELAY n, SET_PIN 0]: high n + 2, low 1.  [SET_PIN 1, SET_PIN 0, DELAY n]: high 1, low n + 2.
    Measured in steady state (the first period is shorter because X starts at 0)."""
    b = Bench(dut)
    await b.start()
    for n in range(4):
        for name, lines, hi, lo in (
                ("high", ["SET_PIN 1", f"DELAY {n}", "SET_PIN 0"], n + 2, 1),
                ("low", ["SET_PIN 1", "SET_PIN 0", f"DELAY {n}"], 1, n + 2)):
            S = await run_prog(b, pio.assemble(lines), lambda c: 0, 8 * (n + 3))
            p = out0(S)[2 * (n + 3):]                                     # skip the start-up period(s)
            period = n + 3
            assert all(p[i] == p[i + period] for i in range(len(p) - period)), f"{name} n={n}: not periodic with {period}"
            assert sum(p[:period]) == hi and period - sum(p[:period]) == lo, f"{name} n={n}: {p[:period]}"
            assert not any(out1(S)), "PIO_OUT[1] stays 0"


@cocotb.test()
async def test_sequencer(dut):
    S, ex = await run_example(dut, "sequencer")
    assert [v & 3 for v in S] == [1, 3, 2] * 5


@cocotb.test()
async def test_trigger_pulses_only_while_input_high(dut):
    """WAIT stalls until PIO_IN[1] = 1; then a 1-clock pulse every 3 clocks for as long as the input stays high"""
    S, ex = await run_example(dut, "trigger")
    assert [c for c, v in enumerate(out0(S)) if v] == [6, 9, 12]
    assert all(stall(S)[c] for c in range(0, 5)) and not any(stall(S)[c] for c in range(5, 13))
    assert all(stall(S)[c] for c in range(13, 22)), "stalls again after the input falls"


@cocotb.test()
async def test_spi_slave_window(dut):
    """each SCK pulse shifts MOSI into SR: SR is the last four bits received; SR_DONE marks every fourth bit"""
    S, ex = await run_example(dut, "spi_slave")
    bits = [1, 0, 1, 1, 0, 1, 0, 0]
    for k in range(8):
        c = 4 * k + 2                                                       # the SHIFT runs in the 2nd clock of each SCK pulse
        window = 0
        for b_ in bits[max(0, k - 3):k + 1]:
            window = (window << 1) | b_
        assert sr(S)[c] == window, f"after bit {k}: SR {sr(S)[c]:#x}, expected {window:#x}"
        assert done(S)[c] == int(k % 4 == 3), f"bit {k}: SR_DONE {done(S)[c]}"
    # PIO_OUT[0] repeats each bit four bits (16 clocks) later, at the SHIFT that pushes it out of SR
    assert [out0(S)[4 * (k + 4) + 2] for k in range(4)] == bits[:4]
    assert not any(out1(S))


@cocotb.test()
async def test_spi_slave_frame_resync_with_prog_mode(dut):
    """PROG_MODE for one clock (no STROBE) clears the bit counter without touching the program: SR_DONE counts from there"""
    b = Bench(dut)
    await b.start()
    prog = pio.assemble(EX["spi_slave"]["prog"])
    bits = [1, 0] + [None] + [1, 1, 0, 1]                                  # None = the resync clock group
    seq = []
    for v in bits:
        if v is None:
            seq += [("prog",)] + [("idle",)] * 3
        else:
            seq += [("bit", v, ph) for ph in range(4)]

    def ui(c):
        s = seq[c]
        if s[0] == "prog":
            return 1                                                       # PROG_MODE = 1, STROBE = 0
        if s[0] == "idle":
            return 0
        return ui_word(pio_in=((1 if s[2] in (1, 2) else 0) << 1) | s[1])

    S = await run_prog(b, prog, ui, len(seq))
    shift_clocks = [c for c, s in enumerate(seq) if s[0] == "bit" and s[2] == 2]
    d = [done(S)[c] for c in shift_clocks]
    assert d == [0, 0, 0, 0, 0, 1], f"SR_DONE after each bit: {d} (without the resync it would be 0 0 0 1 0 0)"
    assert sr(S)[shift_clocks[-1]] == 0b1101


@cocotb.test()
async def test_delay_line(dut):
    """three SHIFTs sample PIO_IN[0] every clock: PIO_OUT[0] is the input 4 clocks later; SR is the last four samples"""
    S, ex = await run_example(dut, "delay_line")
    n = ex["n"]
    inp = [int(c in (2, 8, 9)) for c in range(n)]
    o = out0(S)
    assert all(o[c + 4] == inp[c] for c in range(n - 4)), f"{o} vs {inp}"
    assert all(sr(S)[c] == sum(inp[c - k] << k for k in range(4) if c - k >= 0) for c in range(n))
    assert [c for c in range(n) if done(S)[c]] == [3, 7, 11, 15, 19]


@cocotb.test()
async def test_delay_line_on_the_other_pin(dut):
    """SHIFT PIN=1 watches PIO_IN[1] only: the same delay line, with a different signal on PIO_IN[0] that must be ignored"""
    b = Bench(dut)
    await b.start()
    prog = pio.assemble(["SHIFT SIDE=0 PIN=1"] * 3)
    pulses = {2, 8, 9}
    S = await run_prog(b, prog, lambda c: ui_word(pio_in=(int(c in pulses) << 1) | int(c % 3 == 0)), 20)
    assert [c for c, v in enumerate(out0(S)) if v] == [6, 12, 13], "PIO_IN[1] delayed by 4, PIO_IN[0] ignored"
    inp = [int(c in pulses) for c in range(20)]
    assert all(sr(S)[c] == sum(inp[c - k] << k for k in range(4) if c - k >= 0) for c in range(20)), "SR window sees only PIO_IN[1]"


@cocotb.test()
async def test_pull_inv(dut):
    S, ex = await run_example(dut, "pull_inv")
    assert sr(S) == [0, 0, 6, 9, 9, 9, 9, 9] and stall(S) == [1, 1, 0, 0, 1, 1, 1, 1]
