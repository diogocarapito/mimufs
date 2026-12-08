"""Synthetic .zip/.7z archives for the archive-import tests (CLAUDE.md rule 2: no real data).

``zipcrypto_zip`` writes the legacy PKWARE encryption by hand, because Python's zipfile can
only read it and CI runners don't all have a ``zip`` command.
"""

from __future__ import annotations

import os
import struct
import zipfile
import zlib
from collections.abc import Mapping
from pathlib import Path

import py7zr
import pyzipper

Members = Mapping[str, bytes]  # name inside the archive -> content


def plain_zip(path: Path, members: Members) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def aes_zip(path: Path, members: Members, password: str) -> Path:
    with pyzipper.AESZipFile(path, "w", compression=zipfile.ZIP_DEFLATED,
                             encryption=pyzipper.WZ_AES) as zf:  # fmt: skip
        zf.setpassword(password.encode())
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def seven_zip(path: Path, members: Members, password: str | None = None,
              header_encryption: bool = False) -> Path:  # fmt: skip
    with py7zr.SevenZipFile(path, "w", password=password,
                            header_encryption=header_encryption) as sz:  # fmt: skip
        for name, data in members.items():
            sz.writestr(data, name)
    return path


# ------------------------------------------------------------------ ZipCrypto (stored)


class _Keys:
    def __init__(self, password: bytes) -> None:
        self.k = [0x12345678, 0x23456789, 0x34567890]
        for byte in password:
            self.update(byte)

    @staticmethod
    def _crc(crc: int, byte: int) -> int:
        return zlib.crc32(bytes([byte]), crc ^ 0xFFFFFFFF) ^ 0xFFFFFFFF

    def update(self, byte: int) -> None:
        k0, k1, k2 = self.k
        k0 = self._crc(k0, byte)
        k1 = ((k1 + (k0 & 0xFF)) * 134775813 + 1) & 0xFFFFFFFF
        k2 = self._crc(k2, k1 >> 24)
        self.k = [k0, k1, k2]

    def encrypt(self, plain: bytes) -> bytes:
        out = bytearray()
        for byte in plain:
            temp = (self.k[2] | 2) & 0xFFFF
            out.append(byte ^ (((temp * (temp ^ 1)) >> 8) & 0xFF))
            self.update(byte)
        return bytes(out)


def zipcrypto_zip(path: Path, members: Members, password: str) -> Path:
    local, central = bytearray(), bytearray()
    for name, data in members.items():
        crc = zlib.crc32(data)
        keys = _Keys(password.encode())
        header = os.urandom(11) + bytes([crc >> 24])
        body = keys.encrypt(header + data)
        raw_name = name.encode()
        offset = len(local)
        fields = (20, 0x1, 0, 0, 0, crc, len(body), len(data), len(raw_name), 0)
        local += struct.pack("<IHHHHHIIIHH", 0x04034B50, *fields) + raw_name + body
        central += (
            struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, *fields, 0, 0, 0, 0, offset)
            + raw_name
        )
    end = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(members), len(members),
                      len(central), len(local), 0)  # fmt: skip
    path.write_bytes(bytes(local + central + end))
    return path
