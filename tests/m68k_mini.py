"""A small MC68000 interpreter, just enough to run PRAMUTIL.BIN in the tests.

It implements the instructions that the program uses (MOVE, MOVEA, MOVEQ,
MOVEM, LEA, the immediate group, ADD/SUB/CMP/AND/OR and their A/Q forms,
CLR, TST, SWAP, MULU, DIVU, shifts and rotates, BTST, Bcc/BRA/BSR, DBcc,
RTS, JMP, JSR) with all the addressing modes. Anything else raises
UnimplementedInstruction, and so do word and long accesses at odd addresses
(an address error on a real 68000).

The Lisa side is a model: RAM from 0, the PRAM at the odd addresses
$FCC181..$FCC1FF, the rest of the static RAM ($FCC001..$FCC7FF) with the floppy
disk controller that uses it (see LisaModel), and the keyboard VIA at $FCDD81 (IFR bit 1 = a COPS byte is
waiting, reading ORA takes it). COPS commands: the byte written to ORA (no
handshake) is taken when DDRA is set to $FF; port B bit 6 (CRDY) toggles like
in LisaEm (set on 3 of 4 reads). Command $21 switches the Lisa off. Reads and writes of other I/O addresses raise
BusError.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable

PRAM_FIRST = 0xFCC181
PRAM_SIZE = 64
SRAM_FIRST = 0xFCC001
SRAM_SIZE = 1024
PRAM_OFFSET = 0xC0  # of the PRAM in the static RAM
FDC_ROM_VERSION = 0xA8
FDC_ROM_VERSION_OFFSET = 0x18
KB_VIA = 0xFCDD81
KB_IFR = KB_VIA + 0x1A
KB_ORA = KB_VIA + 0x02
KB_ORB = KB_VIA + 0x00
KB_ORA_NO_HANDSHAKE = KB_VIA + 0x1E
KB_DDRA = KB_VIA + 0x06
COPS_POWER_OFF = 0x21

MASKS = {1: 0xFF, 2: 0xFFFF, 4: 0xFFFFFFFF}
MSBS = {1: 0x80, 2: 0x8000, 4: 0x80000000}


class UnimplementedInstruction(Exception):
    pass


class BusError(Exception):
    pass


class WaitingForKey(Exception):
    """The program polls the keyboard, and no COPS byte is queued."""


class PoweredOff(Exception):
    """The program sent the COPS the power-off command."""


def sign_extend(value: int, size: int) -> int:
    value &= MASKS[size]
    return value - (MASKS[size] + 1) if value & MSBS[size] else value


class LisaModel:
    """Memory and I/O of the emulated Lisa.

    The floppy disk controller is modeled after the source of I/O ROM 88: "idle" (it
    changes its ImAlive byte, and takes commands from offset 0), "wait" (after the
    command $88: it only reads offset 0, until it holds $69 and then $96), and
    "restarting" (it clears offsets 0-$BF, and later sets its ROM version). While it is
    not waiting, a write outside the PRAM and offset 0 raises BusError: on a real Lisa
    it could crash the controller.
    """

    def __init__(self, ram_size: int = 0x100000) -> None:
        self.ram = bytearray(ram_size)
        self.sram = bytearray(SRAM_SIZE)
        self.sram[FDC_ROM_VERSION_OFFSET] = FDC_ROM_VERSION
        self.pram = memoryview(self.sram)[PRAM_OFFSET:PRAM_OFFSET + PRAM_SIZE]
        self.fdc_state = "idle"
        self.fdc_delay = 0  # reads until the controller reacts
        self.fdc_last_byte0 = 0
        self.fdc_restarts = 0
        self.fdc_takes_commands = True
        self.fdc_wakes_up = True
        # LisaEm: an access to offset 0 that finds or writes a non-zero value changes
        # offsets $30-$37 and $40 while the controller waits, and it does not restart
        self.like_lisaem = False
        self.cops_queue: deque[int] = deque()
        self.empty_polls = 0
        self.pram_write_log: list[tuple[int, int]] = []
        # Optional fault model: maps a written byte to the byte the cell keeps.
        self.pram_cell_filter: Callable[[int, int], int] | None = None
        # Optional fault model: the static RAM is in two 4-bit RAM chips (0: bits 0-3,
        # 1: bits 4-7); maps (chip, offset in the static RAM) to the selected cell.
        self.sram_chip_cell: Callable[[int, int], int] | None = None
        # Like pram_cell_filter, with offsets in the whole static RAM
        self.sram_cell_filter: Callable[[int, int], int] | None = None
        self.port_a = 0
        self.ddra = 0
        self.crdy_reads = 0
        self.cops_commands: list[int] = []

    def _cell_read(self, offset: int) -> int:
        if self.sram_chip_cell:
            return (self.sram[self.sram_chip_cell(0, offset)] & 0x0F
                    | self.sram[self.sram_chip_cell(1, offset)] & 0xF0)
        return self.sram[offset]

    def _cell_write(self, offset: int, value: int) -> None:
        if self.sram_cell_filter:
            value = self.sram_cell_filter(offset, value) & 0xFF
        if self.pram_cell_filter and PRAM_OFFSET <= offset < PRAM_OFFSET + PRAM_SIZE:
            value = self.pram_cell_filter(offset - PRAM_OFFSET, value) & 0xFF
        if self.sram_chip_cell:
            low, high = self.sram_chip_cell(0, offset), self.sram_chip_cell(1, offset)
            self.sram[low] = self.sram[low] & 0xF0 | value & 0x0F
            self.sram[high] = self.sram[high] & 0x0F | value & 0xF0
        else:
            self.sram[offset] = value

    def _lisaem_side_effect(self) -> None:
        if self.like_lisaem and self.fdc_state == "wait" and self.sram[0]:
            self.sram[0x30:0x38] = self.sram[0:8]
            self.sram[0x40] = (self.sram[0x40] - 1) & 0xFF

    def _fdc_step(self) -> None:
        """Let the floppy disk controller do something (called at each access)."""
        if self.fdc_state == "idle":
            self.sram[0x28] = (self.sram[0x28] + 1) & 0xFF  # ImAlive
            if self._cell_read(0) & 0x80 and self.fdc_takes_commands:
                self.fdc_delay += 1
                if self.fdc_delay > 5:
                    self.fdc_delay = 0
                    if self._cell_read(0) == 0x88:
                        self.fdc_state = "wait"
                    self._cell_write(0, 0)
                    self.fdc_last_byte0 = 0
        elif self.fdc_state == "wait":
            byte0 = self._cell_read(0)
            if self.fdc_last_byte0 == 0x69 and byte0 == 0x96 and self.fdc_wakes_up:
                self.fdc_state = "restarting"
                self.sram[0:0xC0] = bytes(0xC0)
            self.fdc_last_byte0 = byte0
        elif self.fdc_state == "restarting":
            self.fdc_delay += 1
            if self.fdc_delay > 100:
                self.fdc_delay = 0
                self._cell_write(FDC_ROM_VERSION_OFFSET, FDC_ROM_VERSION)
                self.fdc_state = "idle"
                self.fdc_restarts += 1

    def _read_sram(self, offset: int) -> int:
        self._fdc_step()
        value = self._cell_read(offset)
        if offset == 0:
            self._lisaem_side_effect()
        return value

    def _write_sram(self, offset: int, value: int) -> None:
        in_pram = PRAM_OFFSET <= offset < PRAM_OFFSET + PRAM_SIZE
        if in_pram:
            self.pram_write_log.append((offset - PRAM_OFFSET, value))
        elif offset and self.fdc_state != "wait":
            raise BusError(f"write to offset ${offset:03X} of the static RAM while the floppy controller runs")
        self._cell_write(offset, value)
        if offset == 0:
            self._lisaem_side_effect()
        self._fdc_step()

    def read8(self, address: int) -> int:
        address &= 0xFFFFFF
        if address < len(self.ram):
            return self.ram[address]
        if SRAM_FIRST <= address < SRAM_FIRST + 2 * SRAM_SIZE and address & 1:
            return self._read_sram((address - SRAM_FIRST) // 2)
        if address == KB_IFR:
            if self.cops_queue:
                self.empty_polls = 0
                return 0x02
            self.empty_polls += 1
            if self.empty_polls > 3:
                self.empty_polls = 0
                raise WaitingForKey()
            return 0x00
        if address == KB_ORB:
            self.crdy_reads = (self.crdy_reads + 1) & 3
            return 0x40 if self.crdy_reads else 0x00
        if address == KB_DDRA:
            return self.ddra
        if address == KB_ORA:
            if not self.cops_queue:
                raise BusError("read of the keyboard VIA ORA with no COPS byte waiting")
            return self.cops_queue.popleft()
        raise BusError(f"read of unmapped address ${address:06X}")

    def write8(self, address: int, value: int) -> None:
        address &= 0xFFFFFF
        value &= 0xFF
        if address < len(self.ram):
            self.ram[address] = value
            return
        if SRAM_FIRST <= address < SRAM_FIRST + 2 * SRAM_SIZE and address & 1:
            self._write_sram((address - SRAM_FIRST) // 2, value)
            return
        if address == KB_ORA_NO_HANDSHAKE:
            self.port_a = value
            return
        if address == KB_DDRA:
            self.ddra = value
            if value == 0xFF:
                self.cops_commands.append(self.port_a)
                if self.port_a == COPS_POWER_OFF:
                    raise PoweredOff()
            return
        raise BusError(f"write of ${value:02X} to unmapped address ${address:06X}")


class Operand:
    """A decoded effective address: a register, a memory address, or an immediate."""

    def __init__(self, cpu: CPU, kind: str, value: int) -> None:
        self.cpu, self.kind, self.value = cpu, kind, value

    def read(self, size: int) -> int:
        if self.kind == "d":
            return self.cpu.d[self.value] & MASKS[size]
        if self.kind == "a":
            return self.cpu.a[self.value] & MASKS[size]
        if self.kind == "imm":
            return self.value & MASKS[size]
        return self.cpu.read(self.value, size)

    def write(self, size: int, data: int) -> None:
        data &= MASKS[size]
        if self.kind == "d":
            old = self.cpu.d[self.value]
            self.cpu.d[self.value] = (old & ~MASKS[size] & 0xFFFFFFFF) | data
        elif self.kind == "a":
            self.cpu.a[self.value] = sign_extend(data, size) & 0xFFFFFFFF
        elif self.kind == "imm":
            raise UnimplementedInstruction("write to an immediate operand")
        else:
            self.cpu.write(self.value, size, data)


class CPU:
    def __init__(self, lisa: LisaModel, pc: int, sp: int) -> None:
        self.lisa = lisa
        self.d = [0] * 8
        self.a = [0] * 8
        self.a[7] = sp
        self.pc = pc
        self.sr = 0x2700
        self.x = self.n = self.z = self.v = self.c = False
        self.steps = 0
        self.powered_off = False

    # ---- memory
    def read(self, address: int, size: int) -> int:
        address &= 0xFFFFFF
        if size > 1 and address & 1:
            raise UnimplementedInstruction(f"address error: {size}-byte read at odd address ${address:06X}")
        value = 0
        for offset in range(size):
            value = (value << 8) | self.lisa.read8(address + offset)
        return value

    def write(self, address: int, size: int, value: int) -> None:
        address &= 0xFFFFFF
        if size > 1 and address & 1:
            raise UnimplementedInstruction(f"address error: {size}-byte write at odd address ${address:06X}")
        for offset in range(size):
            self.lisa.write8(address + offset, (value >> (8 * (size - 1 - offset))) & 0xFF)

    def fetch16(self) -> int:
        value = self.read(self.pc, 2)
        self.pc = (self.pc + 2) & 0xFFFFFFFF
        return value

    def fetch32(self) -> int:
        return (self.fetch16() << 16) | self.fetch16()

    def push32(self, value: int) -> None:
        self.a[7] = (self.a[7] - 4) & 0xFFFFFFFF
        self.write(self.a[7], 4, value)

    def pop32(self) -> int:
        value = self.read(self.a[7], 4)
        self.a[7] = (self.a[7] + 4) & 0xFFFFFFFF
        return value

    # ---- effective addresses
    def _index(self, extension: int) -> int:
        register = (extension >> 12) & 7
        value = self.a[register] if extension & 0x8000 else self.d[register]
        if not extension & 0x0800:
            value = sign_extend(value, 2)
        return value + sign_extend(extension, 1)

    def ea(self, mode: int, register: int, size: int) -> Operand:
        if mode == 0:
            return Operand(self, "d", register)
        if mode == 1:
            return Operand(self, "a", register)
        if mode == 2:
            return Operand(self, "mem", self.a[register])
        if mode == 3:
            address = self.a[register]
            step = 2 if (register == 7 and size == 1) else size
            self.a[register] = (address + step) & 0xFFFFFFFF
            return Operand(self, "mem", address)
        if mode == 4:
            step = 2 if (register == 7 and size == 1) else size
            self.a[register] = (self.a[register] - step) & 0xFFFFFFFF
            return Operand(self, "mem", self.a[register])
        if mode == 5:
            return Operand(self, "mem", (self.a[register] + sign_extend(self.fetch16(), 2)) & 0xFFFFFFFF)
        if mode == 6:
            extension = self.fetch16()
            return Operand(self, "mem", (self.a[register] + self._index(extension)) & 0xFFFFFFFF)
        if mode == 7:
            if register == 0:
                return Operand(self, "mem", sign_extend(self.fetch16(), 2) & 0xFFFFFFFF)
            if register == 1:
                return Operand(self, "mem", self.fetch32())
            if register == 2:
                base = self.pc
                return Operand(self, "mem", (base + sign_extend(self.fetch16(), 2)) & 0xFFFFFFFF)
            if register == 3:
                base = self.pc
                extension = self.fetch16()
                return Operand(self, "mem", (base + self._index(extension)) & 0xFFFFFFFF)
            if register == 4:
                value = self.fetch32() if size == 4 else self.fetch16()
                return Operand(self, "imm", value & MASKS[size])
        raise UnimplementedInstruction(f"addressing mode {mode}/{register}")

    # ---- flags
    def set_nz(self, value: int, size: int) -> None:
        value &= MASKS[size]
        self.n = bool(value & MSBS[size])
        self.z = value == 0

    def logic_flags(self, value: int, size: int) -> None:
        self.set_nz(value, size)
        self.v = self.c = False

    def add(self, source: int, destination: int, size: int, set_x: bool = True) -> int:
        mask, msb = MASKS[size], MSBS[size]
        total = (source & mask) + (destination & mask)
        result = total & mask
        self.c = total > mask
        self.v = bool((source ^ result) & (destination ^ result) & msb)
        self.set_nz(result, size)
        if set_x:
            self.x = self.c
        return result

    def sub(self, source: int, destination: int, size: int, set_x: bool = True) -> int:
        mask, msb = MASKS[size], MSBS[size]
        source &= mask
        destination &= mask
        result = (destination - source) & mask
        self.c = source > destination
        self.v = bool((source ^ destination) & (result ^ destination) & msb)
        self.set_nz(result, size)
        if set_x:
            self.x = self.c
        return result

    def condition(self, cc: int) -> bool:
        n, z, v, c = self.n, self.z, self.v, self.c
        return [
            True, False, not c and not z, c or z, not c, c, not z, z,
            not v, v, not n, n, n == v, n != v, not z and n == v, z or n != v,
        ][cc]

    # ---- execution
    def step(self) -> None:
        start_pc = self.pc
        saved = (list(self.d), list(self.a), self.x, self.n, self.z, self.v, self.c, self.sr)
        try:
            self._execute()
        except WaitingForKey:
            self.pc = start_pc
            self.d, self.a, self.x, self.n, self.z, self.v, self.c, self.sr = (
                saved[0], saved[1], saved[2], saved[3], saved[4], saved[5], saved[6], saved[7])
            raise
        except (UnimplementedInstruction, BusError) as error:
            raise type(error)(f"at PC=${start_pc:06X}: {error}") from None
        self.steps += 1

    def run_until_key_wait(self, max_steps: int = 12_000_000) -> None:
        """Run until the program waits for a key (with no COPS byte queued), or
        switches the Lisa off (then self.powered_off is True)."""
        if self.powered_off:
            raise RuntimeError("the Lisa is off")
        for _ in range(max_steps):
            try:
                self.step()
            except WaitingForKey:
                return
            except PoweredOff:
                self.powered_off = True
                return
        raise RuntimeError(f"no key wait after {max_steps} instructions (PC=${self.pc:06X})")

    def _execute(self) -> None:
        opcode = self.fetch16()
        group = opcode >> 12
        handler = getattr(self, f"_group{group:X}", None)
        if handler is None:
            raise UnimplementedInstruction(f"opcode ${opcode:04X}")
        handler(opcode)

    @staticmethod
    def _size_from_bits(bits: int) -> int:
        return {0: 1, 1: 2, 2: 4}[bits]

    def _group0(self, opcode: int) -> None:
        if opcode == 0x007C:  # ORI #imm,SR
            self.sr |= self.fetch16()
            return
        if opcode & 0xFFC0 == 0x0800:  # BTST #imm,<ea>
            bit = self.fetch16() & 0xFF
            mode, register = (opcode >> 3) & 7, opcode & 7
            if mode == 0:
                self.z = not (self.d[register] >> (bit & 31)) & 1
            else:
                self.z = not (self.ea(mode, register, 1).read(1) >> (bit & 7)) & 1
            return
        operation = (opcode >> 9) & 7
        size_bits = (opcode >> 6) & 3
        if opcode & 0x0100 or size_bits == 3 or operation not in (0, 1, 2, 3, 5, 6):
            raise UnimplementedInstruction(f"opcode ${opcode:04X}")
        size = self._size_from_bits(size_bits)
        immediate = self.fetch32() if size == 4 else self.fetch16() & MASKS[size]
        operand = self.ea((opcode >> 3) & 7, opcode & 7, size)
        value = operand.read(size)
        if operation == 0:  # ORI
            result = value | immediate
            self.logic_flags(result, size)
            operand.write(size, result)
        elif operation == 1:  # ANDI
            result = value & immediate
            self.logic_flags(result, size)
            operand.write(size, result)
        elif operation == 2:  # SUBI
            operand.write(size, self.sub(immediate, value, size))
        elif operation == 3:  # ADDI
            operand.write(size, self.add(immediate, value, size))
        elif operation == 5:  # EORI
            result = value ^ immediate
            self.logic_flags(result, size)
            operand.write(size, result)
        elif operation == 6:  # CMPI
            self.sub(immediate, value, size, set_x=False)

    def _move(self, opcode: int, size: int) -> None:
        source = self.ea((opcode >> 3) & 7, opcode & 7, size).read(size)
        destination_mode, destination_register = (opcode >> 6) & 7, (opcode >> 9) & 7
        if destination_mode == 1:  # MOVEA: sign-extended, no flags
            self.a[destination_register] = sign_extend(source, size) & 0xFFFFFFFF
            return
        self.ea(destination_mode, destination_register, size).write(size, source)
        self.logic_flags(source, size)

    def _group1(self, opcode: int) -> None:
        self._move(opcode, 1)

    def _group2(self, opcode: int) -> None:
        self._move(opcode, 4)

    def _group3(self, opcode: int) -> None:
        self._move(opcode, 2)

    def _group4(self, opcode: int) -> None:
        mode, register = (opcode >> 3) & 7, opcode & 7
        if opcode == 0x4E75:  # RTS
            self.pc = self.pop32()
            return
        if opcode == 0x4E71:  # NOP
            return
        if opcode & 0xF1C0 == 0x41C0:  # LEA
            self.a[(opcode >> 9) & 7] = self.ea(mode, register, 4).value
            return
        if opcode & 0xFFC0 == 0x4EC0:  # JMP
            self.pc = self.ea(mode, register, 4).value
            return
        if opcode & 0xFFC0 == 0x4E80:  # JSR
            target = self.ea(mode, register, 4).value
            self.push32(self.pc)
            self.pc = target
            return
        if opcode & 0xFFF8 == 0x4840:  # SWAP
            value = self.d[register]
            value = ((value << 16) | (value >> 16)) & 0xFFFFFFFF
            self.d[register] = value
            self.logic_flags(value, 4)
            return
        if opcode & 0xFB80 == 0x4880 and mode != 0:  # MOVEM
            self._movem(opcode)
            return
        if opcode & 0xFF00 == 0x4400 and (opcode >> 6) & 3 != 3:  # NEG
            size = self._size_from_bits((opcode >> 6) & 3)
            operand = self.ea(mode, register, size)
            operand.write(size, self.sub(operand.read(size), 0, size))
            return
        if opcode & 0xFF00 in (0x4200, 0x4A00) and (opcode >> 6) & 3 != 3:  # CLR, TST
            size = self._size_from_bits((opcode >> 6) & 3)
            operand = self.ea(mode, register, size)
            if opcode & 0xFF00 == 0x4200:
                operand.write(size, 0)
                self.logic_flags(0, size)
            else:
                self.logic_flags(operand.read(size), size)
            return
        raise UnimplementedInstruction(f"opcode ${opcode:04X}")

    def _movem(self, opcode: int) -> None:
        size = 4 if opcode & 0x40 else 2
        to_registers = bool(opcode & 0x0400)
        mask = self.fetch16()
        mode, register = (opcode >> 3) & 7, opcode & 7
        registers = [("d", i) for i in range(8)] + [("a", i) for i in range(8)]
        if not to_registers and mode == 4:  # registers to -(An): mask bit 0 = A7
            address = self.a[register]
            for bit in range(16):
                if mask & (1 << bit):
                    kind, index = registers[15 - bit]
                    address -= size
                    value = (self.d if kind == "d" else self.a)[index]
                    self.write(address, size, value & MASKS[size])
            self.a[register] = address & 0xFFFFFFFF
            return
        if to_registers and mode == 3:  # (An)+ to registers: mask bit 0 = D0
            address = self.a[register]
            for bit in range(16):
                if mask & (1 << bit):
                    kind, index = registers[bit]
                    value = sign_extend(self.read(address, size), size) & 0xFFFFFFFF
                    (self.d if kind == "d" else self.a)[index] = value
                    address += size
            self.a[register] = address & 0xFFFFFFFF
            return
        raise UnimplementedInstruction(f"MOVEM ${opcode:04X} mode {mode}")

    def _group5(self, opcode: int) -> None:
        mode, register = (opcode >> 3) & 7, opcode & 7
        if opcode & 0xF0F8 == 0x50C8:  # DBcc
            base = self.pc
            displacement = sign_extend(self.fetch16(), 2)
            if not self.condition((opcode >> 8) & 15):
                counter = (self.d[register] - 1) & 0xFFFF
                self.d[register] = (self.d[register] & 0xFFFF0000) | counter
                if counter != 0xFFFF:
                    self.pc = (base + displacement) & 0xFFFFFFFF
            return
        size_bits = (opcode >> 6) & 3
        if size_bits == 3:
            raise UnimplementedInstruction(f"Scc ${opcode:04X}")
        size = self._size_from_bits(size_bits)
        quick = (opcode >> 9) & 7 or 8
        subtract = bool(opcode & 0x0100)
        if mode == 1:  # ADDQ/SUBQ to An: whole register, no flags
            delta = -quick if subtract else quick
            self.a[register] = (self.a[register] + delta) & 0xFFFFFFFF
            return
        operand = self.ea(mode, register, size)
        value = operand.read(size)
        operand.write(size, self.sub(quick, value, size) if subtract else self.add(quick, value, size))

    def _group6(self, opcode: int) -> None:
        base = self.pc
        displacement = sign_extend(opcode, 1)
        if displacement == 0:
            displacement = sign_extend(self.fetch16(), 2)
        target = (base + displacement) & 0xFFFFFFFF
        cc = (opcode >> 8) & 15
        if cc == 1:  # BSR
            self.push32(self.pc)
            self.pc = target
        elif self.condition(cc):
            self.pc = target

    def _group7(self, opcode: int) -> None:
        if opcode & 0x0100:
            raise UnimplementedInstruction(f"opcode ${opcode:04X}")
        value = sign_extend(opcode, 1) & 0xFFFFFFFF
        self.d[(opcode >> 9) & 7] = value
        self.logic_flags(value, 4)

    def _arith(self, opcode: int, operation: str) -> None:
        """Groups 8, 9, B, C, D: OR, SUB, CMP/EOR, AND, ADD, their A forms, MULU, DIVU."""
        data_register = (opcode >> 9) & 7
        opmode = (opcode >> 6) & 7
        mode, register = (opcode >> 3) & 7, opcode & 7
        if opmode in (3, 7):
            if operation in ("add", "sub", "cmp"):  # ADDA, SUBA, CMPA
                size = 2 if opmode == 3 else 4
                source = sign_extend(self.ea(mode, register, size).read(size), size) & 0xFFFFFFFF
                if operation == "add":
                    self.a[data_register] = (self.a[data_register] + source) & 0xFFFFFFFF
                elif operation == "sub":
                    self.a[data_register] = (self.a[data_register] - source) & 0xFFFFFFFF
                else:
                    self.sub(source, self.a[data_register], 4, set_x=False)
                return
            if operation == "and" and opmode == 3:  # MULU
                source = self.ea(mode, register, 2).read(2)
                result = (self.d[data_register] & 0xFFFF) * source
                self.d[data_register] = result & 0xFFFFFFFF
                self.logic_flags(result, 4)
                return
            if operation == "or" and opmode == 3:  # DIVU
                source = self.ea(mode, register, 2).read(2)
                if source == 0:
                    raise UnimplementedInstruction("division by zero")
                dividend = self.d[data_register]
                quotient, remainder = divmod(dividend, source)
                if quotient > 0xFFFF:
                    self.v = True
                    return
                self.d[data_register] = (remainder << 16) | quotient
                self.logic_flags(quotient, 2)
                return
            raise UnimplementedInstruction(f"opcode ${opcode:04X}")
        size = self._size_from_bits(opmode & 3)
        to_memory = bool(opmode & 4)
        if to_memory and mode in (0, 1) and operation in ("add", "sub", "or", "and"):
            raise UnimplementedInstruction(f"ADDX/SUBX/ABCD/SBCD/EXG ${opcode:04X}")
        if operation == "cmp" and to_memory:  # EOR Dn,<ea> (CMPM not supported)
            if mode == 1:
                raise UnimplementedInstruction(f"CMPM ${opcode:04X}")
            operand = self.ea(mode, register, size)
            result = operand.read(size) ^ self.d[data_register]
            self.logic_flags(result, size)
            operand.write(size, result)
            return
        operand = self.ea(mode, register, size)
        register_operand = Operand(self, "d", data_register)
        if to_memory:
            source, destination = register_operand.read(size), operand.read(size)
            target = operand
        else:
            source, destination = operand.read(size), register_operand.read(size)
            target = register_operand
        if operation == "add":
            target.write(size, self.add(source, destination, size))
        elif operation == "sub":
            target.write(size, self.sub(source, destination, size))
        elif operation == "cmp":
            self.sub(source, destination, size, set_x=False)
        elif operation == "and":
            result = source & destination
            self.logic_flags(result, size)
            target.write(size, result)
        elif operation == "or":
            result = source | destination
            self.logic_flags(result, size)
            target.write(size, result)

    def _group8(self, opcode: int) -> None:
        self._arith(opcode, "or")

    def _group9(self, opcode: int) -> None:
        self._arith(opcode, "sub")

    def _groupB(self, opcode: int) -> None:
        self._arith(opcode, "cmp")

    def _groupC(self, opcode: int) -> None:
        self._arith(opcode, "and")

    def _groupD(self, opcode: int) -> None:
        self._arith(opcode, "add")

    def _groupE(self, opcode: int) -> None:
        size_bits = (opcode >> 6) & 3
        if size_bits == 3:
            raise UnimplementedInstruction(f"memory shift ${opcode:04X}")
        size = self._size_from_bits(size_bits)
        mask, msb = MASKS[size], MSBS[size]
        register = opcode & 7
        if opcode & 0x20:
            count = self.d[(opcode >> 9) & 7] & 63
        else:
            count = (opcode >> 9) & 7 or 8
        left = bool(opcode & 0x0100)
        kind = (opcode >> 3) & 3
        value = self.d[register] & mask
        carry = False
        overflow = False
        for _ in range(count):
            if kind in (0, 1):  # ASx, LSx
                if left:
                    carry = bool(value & msb)
                    new_value = (value << 1) & mask
                    if kind == 0 and (new_value & msb) != (value & msb):
                        overflow = True
                    value = new_value
                else:
                    carry = bool(value & 1)
                    value = (value >> 1) | (value & msb if kind == 0 else 0)
                self.x = carry
            elif kind == 3:  # ROx
                if left:
                    carry = bool(value & msb)
                    value = ((value << 1) & mask) | (1 if carry else 0)
                else:
                    carry = bool(value & 1)
                    value = (value >> 1) | (msb if carry else 0)
            else:
                raise UnimplementedInstruction(f"ROXL/ROXR ${opcode:04X}")
        self.d[register] = (self.d[register] & ~mask & 0xFFFFFFFF) | value
        self.set_nz(value, size)
        self.v = overflow
        self.c = carry if count else False
