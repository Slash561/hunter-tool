"""Reader for Avalanche's ADF format (e.g. population files in the save).

Based on the Mod Builder's ADF reader (deca/ff_adf.py, MIT license,
see THIRD_PARTY_NOTICES.md), heavily simplified and without numba.

Every value read knows its position in the file (``Value.pos``), so it can
be overwritten later in place, without rebuilding the file.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

PRIM = {
    0x580D0A62: "<b", 0x0CA2821D: "<B", 0xD13FCF93: "<h", 0x86D152BD: "<H",
    0x192FE633: "<i", 0x075E4E4F: "<I", 0xAF41354F: "<q", 0xA139E01F: "<Q",
    0x7515A207: "<f", 0xC609F663: "<d",
}
STRING = 0x8955583E


@dataclass
class Member:
    name: str
    type_hash: int
    size: int
    offset: int
    bit_offset: int


@dataclass
class TypeDef:
    metatype: int
    size: int
    type_hash: int
    name: str
    element_type_hash: int
    element_length: int
    members: list = field(default_factory=list)


@dataclass
class Value:
    """A simple value with its position (absolute in the ADF buffer)."""
    value: object
    pos: int
    fmt: str = ""
    bit: int | None = None

    def __repr__(self):
        return repr(self.value)


class Adf:
    def __init__(self, data: bytes):
        self.data = data
        (magic, self.version, inst_count, inst_off, td_count, td_off,
         sh_count, sh_off, nt_count, nt_off) = struct.unpack_from("<4s9I", data, 0)
        if magic != b" FDA":
            raise ValueError("not an ADF file")
        # Name table
        lens = data[nt_off:nt_off + nt_count]
        p = nt_off + nt_count
        self.names = []
        for n in lens:
            self.names.append(data[p:p + n].decode("utf-8", "replace"))
            p += n + 1
        # Types
        self.types: dict[int, TypeDef] = {}
        p = td_off
        for _ in range(td_count):
            meta, size, _align, th, name_i, _flags, eth, elen = struct.unpack_from("<4IQ3I", data, p)
            p += 36
            td = TypeDef(meta, size, th, self.names[name_i], eth, elen)
            count = struct.unpack_from("<I", data, p)[0]
            p += 4
            if meta == 1:
                for _ in range(count):
                    mn, mth, msize, moff, _dt, _dv = struct.unpack_from("<Q4IQ", data, p)
                    p += 32
                    td.members.append(Member(self.names[mn], mth, msize, moff & 0xFFFFFF, moff >> 24))
            elif meta == 8:
                for _ in range(count):
                    en, ev = struct.unpack_from("<QI", data, p)
                    p += 12
                    td.members.append((self.names[en], ev))
            self.types[th] = td
        # Instances
        self.instances = {}
        p = inst_off
        for _ in range(inst_count):
            _nh, th, off, size, name_i = struct.unpack_from("<4IQ", data, p)
            p += 24
            self.instances[self.names[name_i]] = self._read(off, th, off)

    def _read(self, pos: int, th: int, base: int, bit: int | None = None):
        d = self.data
        if th in PRIM:
            fmt = PRIM[th]
            return Value(struct.unpack_from(fmt, d, pos)[0], pos, fmt)
        if th == STRING:
            off = struct.unpack_from("<I", d, pos)[0]
            end = d.index(b"\0", base + off)
            return Value(d[base + off:end].decode("utf-8", "replace"), pos)
        td = self.types.get(th)
        if td is None:
            raise ValueError(f"unknown type {th:08x}")
        if td.metatype == 1:
            return {m.name: self._read(pos + m.offset, m.type_hash, base, m.bit_offset)
                    for m in td.members}
        if td.metatype in (3, 4):
            if td.metatype == 3:
                off, _flags, length = struct.unpack_from("<3I", d, pos)
                start = base + off
            else:
                start, length = pos, td.element_length
            elem = td.element_type_hash
            esize = self._size(elem)
            return [self._read(start + i * esize, elem, base) for i in range(length)]
        if td.metatype == 7:
            fmt = {1: "<B", 2: "<H", 4: "<I", 8: "<Q"}[td.size]
            raw = struct.unpack_from(fmt, d, pos)[0]
            return Value((raw >> (bit or 0)) & 1, pos, fmt, bit or 0)
        if td.metatype == 8:
            return Value(struct.unpack_from("<I", d, pos)[0], pos, "<I")
        if td.metatype == 9:
            fmt = {4: "<I", 8: "<Q"}.get(td.size, "<I")
            return Value(struct.unpack_from(fmt, d, pos)[0], pos, fmt)
        raise ValueError(f"type {td.name} (metatype {td.metatype}) not supported")

    def _size(self, th: int) -> int:
        if th in PRIM:
            return struct.calcsize(PRIM[th])
        if th == STRING:
            return 8
        return self.types[th].size


# ---------------------------------------------------------------- Save file

@dataclass
class SaveFile:
    """A save file: header ``SAVE`` + ``COMP`` + zlib + ADF.

    Header: "SAVE" u32 version, u32 unpacked length, u32 0, "COMP" u32 0x101,
    u32 unpacked length, u32 0. No checksum of its own; the game packs with
    zlib level 1 (repacked, the file is identical byte for byte).
    """
    header: bytes      # everything before the zlib data
    prefix: bytes      # bytes before " FDA" in the unpacked content
    adf: Adf

    @classmethod
    def load(cls, raw: bytes) -> "SaveFile":
        if raw[:4] != b"SAVE":
            raise ValueError("not a save file")
        i = raw.index(b"COMP")
        body = zlib.decompress(raw[i + 16:])
        j = body.index(b" FDA")
        return cls(raw[:i + 16], body[:j], Adf(bytearray(body[j:])))

    def set(self, v: Value, new) -> None:
        """Overwrites a simple value in place (the length stays the same)."""
        if not v.fmt:
            raise ValueError("value cannot be written")
        if v.bit is not None:
            raw = struct.unpack_from(v.fmt, self.adf.data, v.pos)[0]
            raw = (raw & ~(1 << v.bit)) | ((1 if new else 0) << v.bit)
            struct.pack_into(v.fmt, self.adf.data, v.pos, raw)
        else:
            struct.pack_into(v.fmt, self.adf.data, v.pos, new)
        v.value = new

    def to_bytes(self) -> bytes:
        return self.header + zlib.compress(self.prefix + bytes(self.adf.data), 1)


def plain(v):
    """Turns values read into plain Python values (for display)."""
    if isinstance(v, Value):
        return v.value
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [plain(x) for x in v]
    return v
