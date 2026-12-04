"""Cycle-exact Python model of tt_um_micro_pio, written from docs/info.md.

Inputs : ui_in[0]=PROG_MODE  [1]=STROBE  [3:2]=PIO_IN / INST[1:0]  [7:4]=DATA_IN / INST[5:2]
Outputs: uo_out = {SR[3:0], STALLED, SR_DONE, PIO_OUT[1:0]}   (STALLED/SR_DONE/PIO_OUT depend on ui_in too)

The instruction ring has no reset in hardware, so it is "unknown" until three instructions
have been loaded (imem_known); STALLED (uo_out[3]) is unknown until then.
"""

JMP, WAIT, SHIFT, SET_PIN, SET_X, PULL, DELAY, INV = range(8)
NAMES = ["JMP", "WAIT", "SHIFT", "SET_PIN", "SET_X", "PULL", "DELAY", "INV"]


def inst(opcode, op=0):
    return ((opcode & 7) << 3) | (op & 7)


NOP = inst(SET_X, 0)           # harmless filler: X = 0


class MicroPIO:
    def __init__(self):
        self.slots = [0, 0, 0]       # slots[0] is the current instruction (ring order)
        self.loads = 0
        self.last_ui = 0
        self.async_reset()

    # hardware: strobe_d, sr, bit_cnt, x_reg, pio_out have an async reset; the ring does not
    def async_reset(self):
        self.strobe_d, self.sr, self.bit_cnt, self.x, self.pio_out = 0, 0, 0, 0, 0

    @property
    def imem_known(self):
        return self.loads >= 3

    # ---- combinational view -------------------------------------------------
    def _decode(self, ui):
        prog, strobe = ui & 1, (ui >> 1) & 1
        pio_in = (ui >> 2) & 3
        data = (ui >> 4) & 0xF
        strobe_rise = strobe & (1 - self.strobe_d)
        cur = self.slots[0]
        opcode, op = cur >> 3, cur & 7
        sr_done = int(self.bit_cnt == 0)
        wait_stall = opcode == WAIT and ((pio_in >> (op & 1)) & 1) != ((op >> 1) & 1)
        pull_stall = opcode == PULL and not strobe_rise
        auto_stall = opcode == SHIFT and (op >> 2) & 1 and sr_done and not strobe_rise
        stalled = int(bool(wait_stall or pull_stall or auto_stall))
        return prog, strobe, pio_in, data, strobe_rise, opcode, op, sr_done, stalled

    def uo(self, ui=None):
        """uo_out for the given ui_in (default: the ui_in of the last clock edge).
        Returns (value, known_mask): bit 3 is unknown before the ring is loaded."""
        ui = self.last_ui if ui is None else ui
        sr_done, stalled = self._decode(ui)[7], self._decode(ui)[8]
        val = (self.sr << 4) | (stalled << 3) | (sr_done << 2) | self.pio_out
        mask = 0xFF if self.imem_known else 0xF7
        return val, mask

    # ---- one rising clock edge ---------------------------------------------
    def step(self, ui, rst_n=1):
        prog, strobe, pio_in, data, strobe_rise, opcode, op, sr_done, stalled = self._decode(ui)
        prog_inst = (ui >> 2) & 0x3F
        s0, s1, s2 = self.slots
        n_slots = list(self.slots)

        # instruction ring (no reset)
        if prog:
            if strobe_rise:
                n_slots = [s1, s2, prog_inst]          # {prog_inst, imem[17:6]}: shift in at the top
                self.loads += 1
        elif not stalled and self.imem_known:
            jmp_take = opcode == JMP and (not (op >> 2) & 1 or self.x != 0)
            if jmp_take:
                n_slots = [s2, s0, s1]                 # back one slot
            elif opcode == DELAY and self.x != 0:
                pass                                   # hold
            else:
                n_slots = [s1, s2, s0]                 # next slot

        # datapath / control (async reset: held in reset while rst_n = 0)
        sr, bit_cnt, x, pio_out = self.sr, self.bit_cnt, self.x, self.pio_out
        if rst_n:
            if prog:
                bit_cnt, x = 0, 0
            elif not stalled:
                if opcode == JMP:
                    if (op >> 2) & 1 and x != 0:
                        x -= 1
                elif opcode == SHIFT:
                    pio_out = (pio_out & 1) | (((op >> 1) & 1) << 1)
                    pin = (pio_in >> (op & 1)) & 1
                    if sr_done and (op >> 2) & 1:
                        pio_out = (pio_out & 2) | ((data >> 3) & 1)
                        sr = ((data & 7) << 1) | pin
                        bit_cnt = 3
                    else:
                        pio_out = (pio_out & 2) | ((sr >> 3) & 1)
                        sr = ((sr << 1) & 0xF) | pin
                        bit_cnt = (bit_cnt - 1) & 3
                elif opcode == SET_PIN:
                    if (op >> 2) & 1:
                        pio_out = (pio_out & 1) | (((op >> 1) & 1) << 1)
                    else:
                        pio_out = op & 3
                elif opcode == SET_X:
                    x = op & 3
                elif opcode == PULL:
                    sr, bit_cnt = data, 0
                elif opcode == DELAY:
                    x = (op & 3) if x == 0 else x - 1
                elif opcode == INV:
                    sr = (~sr) & 0xF
            self.strobe_d = strobe
        else:
            sr, bit_cnt, x, pio_out = 0, 0, 0, 0
            self.strobe_d = 0

        self.slots = n_slots
        self.sr, self.bit_cnt, self.x, self.pio_out = sr, bit_cnt, x, pio_out
        self.last_ui = ui
