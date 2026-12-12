"""Reader for Avalanche's RTPC format (game files such as global_animal_types.blo).

Based on deca/ff_rtpc.py from the Mod Builder (MIT license), heavily simplified.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field


@dataclass
class Node:
    name_hash: int
    props: dict = field(default_factory=dict)      # name_hash -> value
    children: list = field(default_factory=list)


def _strz(d: bytes, p: int) -> str:
    return d[p:d.index(b"\0", p)].decode("utf-8", "replace")


def _prop(d: bytes, raw: int, typ: int):
    if typ == 1:
        return raw
    if typ == 2:
        return struct.unpack("<f", struct.pack("<I", raw))[0]
    if typ == 3:
        return _strz(d, raw)
    if typ in (4, 5, 6, 7, 8):
        n = {4: 2, 5: 3, 6: 4, 7: 9, 8: 16}[typ]
        return list(struct.unpack_from(f"<{n}f", d, raw))
    if typ in (9, 10, 11, 16):
        n = struct.unpack_from("<I", d, raw)[0]
        fmt = {9: "I", 10: "f", 11: "B", 16: "Q"}[typ]
        return list(struct.unpack_from(f"<{n}{fmt}", d, raw + 4))
    if typ == 13:
        return struct.unpack_from("<Q", d, raw)[0]
    return raw


def _node(d: bytes, p: int) -> Node:
    name_hash, off, pc, cc = struct.unpack_from("<IIHH", d, p)
    node = Node(name_hash)
    q = off
    for _ in range(pc):
        h, raw, typ = struct.unpack_from("<IIB", d, q)
        node.props[h] = _prop(d, raw, typ)
        q += 9
    q += (4 - q % 4) % 4
    for i in range(cc):
        node.children.append(_node(d, q + 12 * i))
    return node


def load(data: bytes) -> Node:
    if data[:4] != b"RTPC":
        raise ValueError("not an RTPC file")
    return _node(data, 8)
