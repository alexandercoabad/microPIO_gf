#!/usr/bin/env python3
"""microPIO assembler, loader and waveform tool (runs on the cycle-exact model, no simulator needed).

    pio.py asm  "SET_X 3" "SHIFT AUTOPULL" "JMP X--"    assemble three instructions, print the load sequence
    pio.py list                                         list the examples
    pio.py wave NAME                                    program + waveform of one example
    pio.py docs --update docs/EXAMPLES.md               rewrite the listing and waveform blocks in the docs
    pio.py docs --check  docs/EXAMPLES.md               exit 1 if a block is out of date

Syntax (case-insensitive, ';' starts a comment):
    JMP                        jump back one slot
    JMP X--                    if X != 0: X = X - 1 and jump back one slot
    WAIT PIN0|PIN1 HIGH|LOW    stall until PIO_IN[pin] has that level
    SHIFT [AUTOPULL] [SIDE=0|1] [PIN=0|1]
    SET_PIN 0..3               PIO_OUT = value       (bit 1 = PIO_OUT[1], bit 0 = PIO_OUT[0])
    SET_PIN SIDE=0|1           PIO_OUT[1] only (side-set)
    SET_X 0..3 | PULL | DELAY 0..3 | INV
    RAW 0x14                   a 6-bit instruction value
"""

import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "test"))
sys.path.insert(0, HERE)
from model import MicroPIO, inst, JMP, WAIT, SHIFT, SET_PIN, SET_X, PULL, DELAY, INV, NAMES  # noqa: E402


class AsmError(Exception):
    pass


def _num(tok, hi, line):
    try:
        v = int(tok, 0)
    except ValueError:
        raise AsmError(f"'{line}': '{tok}' is not a number") from None
    if not 0 <= v <= hi:
        raise AsmError(f"'{line}': {v} is out of range 0-{hi}")
    return v


def assemble_line(line):
    text = line.split(";", 1)[0].strip()
    t = text.upper().split()
    if not t:
        raise AsmError("empty instruction")
    m, a = t[0], t[1:]
    if m == "RAW":
        return _num(a[0], 63, text)
    if m == "JMP":
        return inst(JMP, 4 if a == ["X--"] else 0) if a in ([], ["X--"]) else _bad(text)
    if m == "WAIT":
        if len(a) != 2 or a[0] not in ("PIN0", "PIN1") or a[1] not in ("HIGH", "LOW"):
            _bad(text)
        return inst(WAIT, ((a[1] == "HIGH") << 1) | int(a[0][3]))
    if m == "SHIFT":
        op = 0
        for x in a:
            if x == "AUTOPULL":
                op |= 4
            elif x in ("SIDE=0", "SIDE=1"):
                op |= int(x[5]) << 1
            elif x in ("PIN=0", "PIN=1"):
                op |= int(x[4])
            else:
                _bad(text)
        return inst(SHIFT, op)
    if m == "SET_PIN":
        if len(a) == 1 and a[0] in ("SIDE=0", "SIDE=1"):
            return inst(SET_PIN, 4 | (int(a[0][5]) << 1))
        if len(a) == 1:
            return inst(SET_PIN, _num(a[0], 3, text))
        _bad(text)
    if m in ("SET_X", "DELAY"):
        if len(a) != 1:
            _bad(text)
        return inst(SET_X if m == "SET_X" else DELAY, _num(a[0], 3, text))
    if m in ("PULL", "INV"):
        if a:
            _bad(text)
        return inst(PULL if m == "PULL" else INV)
    raise AsmError(f"'{text}': unknown instruction")


def _bad(text):
    raise AsmError(f"'{text}': cannot parse")


def assemble(lines):
    if len(lines) != 3:
        raise AsmError(f"a program is exactly three instructions, got {len(lines)} (use SET_X 0 as filler)")
    return [assemble_line(x) for x in lines]


def disassemble(v):
    opc, op = v >> 3, v & 7
    if opc == JMP:
        return "JMP X--" if op & 4 else "JMP"
    if opc == WAIT:
        return f"WAIT PIN{op & 1} {'HIGH' if op & 2 else 'LOW'}"
    if opc == SHIFT:
        return "SHIFT" + (" AUTOPULL" if op & 4 else "") + f" SIDE={(op >> 1) & 1} PIN={op & 1}"
    if opc == SET_PIN:
        return f"SET_PIN SIDE={(op >> 1) & 1}" if op & 4 else f"SET_PIN {op & 3}"
    if opc == SET_X:
        return f"SET_X {op & 3}"
    if opc == DELAY:
        return f"DELAY {op & 3}"
    return NAMES[opc]


def ui_word(prog=0, strobe=0, pio_in=0, data=0):
    return prog | (strobe << 1) | ((pio_in & 3) << 2) | ((data & 0xF) << 4)


def load_sequence(prog):
    """the ui_in values that program the ring: per instruction, value on ui[7:2] with PROG_MODE = 1, then STROBE high;
    finally PROG_MODE stays 1 with STROBE low for one clock before it is released"""
    seq = []
    for i in prog:
        seq += [(i << 2) | 1, (i << 2) | 3]
    return seq + [1]


def boot(prog):
    """a model that has been reset and programmed exactly like the cocotb Bench does"""
    m = MicroPIO()
    for _ in range(4):
        m.step(1, 0)
    m.step(1)
    for ui in load_sequence(prog):
        m.step(ui)
    return m


def simulate(prog, ui_fn, n):
    """run n clocks with ui_in = ui_fn(c) at clock c. Returns (uis, outs): outs[c] is uo_out after
    clock c as the pins show it (STALLED / SR_DONE / PIO_OUT react to ui_in of that same clock)."""
    m = boot(prog)
    uis, outs = [], []
    for c in range(n):
        u = ui_fn(c)
        m.step(u)
        uis.append(u)
        outs.append(m.uo()[0])
    return uis, outs


LANES = {
    "STROBE":   lambda u, o: (u >> 1) & 1,
    "PIO_IN0":  lambda u, o: (u >> 2) & 1,
    "PIO_IN1":  lambda u, o: (u >> 3) & 1,
    "PIO_OUT0": lambda o, _=None: o & 1,
    "PIO_OUT1": lambda o, _=None: (o >> 1) & 1,
    "SR_DONE":  lambda o, _=None: (o >> 2) & 1,
    "STALLED":  lambda o, _=None: (o >> 3) & 1,
}


def render(prog, ui_fn, n, lanes):
    """ASCII waveform, one column per clock: '#' = 1, '_' = 0. Inputs are the ui_in applied at that clock's
    rising edge, outputs are what the pins show right after it. SR / DATA are hex digits."""
    uis, outs = simulate(prog, ui_fn, n)
    w = max(len(x) for x in lanes + ["clock"])
    top = "".join(str(c // 10 % 10) if c % 10 == 0 else " " for c in range(n))
    rows = [f"{'clock':<{w}} |{''.join(str(c % 10) for c in range(n))}", f"{'':<{w}} |{top}"]
    for lane in lanes:
        if lane == "DATA":
            s = "".join("%X" % (u >> 4) if (u >> 4) else "." for u in uis)
        elif lane == "SR":
            s = "".join("%X" % (o >> 4) if (o >> 4) else "." for o in outs)
        elif lane in ("STROBE", "PIO_IN0", "PIO_IN1"):
            s = "".join("#" if LANES[lane](u, None) else "_" for u in uis)
        else:
            s = "".join("#" if LANES[lane](o) else "_" for o in outs)
        rows.append(f"{lane:<{w}} |{s}")
    return "\n".join(rows)


def listing(prog):
    rows = ["| Slot | Instruction | Value on `ui[7:2]` |", "| :-: | :-- | :-: |"]
    for i, v in enumerate(prog):
        rows.append(f"| {i} | `{disassemble(v)}` | `0x{v:02X}` |")
    return "\n".join(rows)


def example_block(ex):
    prog = assemble(ex["prog"])
    return render(prog, ex["ui"], ex["n"], ex["lanes"])


def docs(path, update):
    """keep the '<!-- listing:NAME -->' tables and '<!-- wave:NAME -->' blocks of a markdown file in sync with pio_examples.py"""
    from pio_examples import EXAMPLES
    text = open(path).read()
    new = text
    for ex in EXAMPLES:
        for kind, body in (("wave", None), ("listing", None)):
            if kind == "wave":
                pat = re.compile(r"(<!-- wave:%s -->\n```\n)[^`]*(\n```)" % re.escape(ex["name"]))
                text_new = example_block(ex)
            else:
                pat = re.compile(r"(<!-- listing:%s -->\n)(?:(?!<!-- /listing -->).)*?(\n<!-- /listing -->)" % re.escape(ex["name"]), re.S)
                text_new = listing(assemble(ex["prog"]))
            if not pat.search(new):
                print(f"{path}: no '<!-- {kind}:{ex['name']} -->' block", file=sys.stderr)
                return 1
            new = pat.sub(lambda m: m.group(1) + text_new + m.group(2), new, count=1)
    if update:
        open(path, "w").write(new)
        print(f"{path}: listing and waveform blocks updated")
        return 0
    if new != text:
        print(f"{path}: listing / waveform blocks are OUT OF DATE, run: pio.py docs --update {path}", file=sys.stderr)
        return 1
    print(f"{path}: listing and waveform blocks match the model")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a_asm = sub.add_parser("asm")
    a_asm.add_argument("lines", nargs=3)
    sub.add_parser("list")
    a_w = sub.add_parser("wave")
    a_w.add_argument("name")
    a_d = sub.add_parser("docs")
    g = a_d.add_mutually_exclusive_group(required=True)
    g.add_argument("--update", metavar="MD")
    g.add_argument("--check", metavar="MD")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "asm":
            prog = assemble(a.lines)
            print(listing(prog))
            print("\nui_in sequence (PROG_MODE = 1 throughout; hold each value for at least one clock):")
            print("  " + " ".join(f"0x{v:02X}" for v in load_sequence(prog)) + "   then ui_in[0] = 0 to run")
            return 0
        from pio_examples import EXAMPLES
        if a.cmd == "list":
            for ex in EXAMPLES:
                print(f"{ex['name']:<12} {ex['title']}")
            return 0
        if a.cmd == "wave":
            ex = next((e for e in EXAMPLES if e["name"] == a.name), None)
            if ex is None:
                print("unknown example, try: pio.py list", file=sys.stderr)
                return 2
            print(listing(assemble(ex["prog"])))
            print()
            print(example_block(ex))
            return 0
        return docs(a.update or a.check, bool(a.update))
    except AsmError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
