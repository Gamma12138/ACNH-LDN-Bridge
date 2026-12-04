"""Parse Pia 5.27-5.45 frames and translate the addresses Project Dodo publishes.

Only the fields that carry an address are touched: the local session node table,
the station location records, and the mesh station entries. Everything else in
the packet, including the footer and any compressed message, is left alone.
"""

from __future__ import annotations

import socket
import struct
import zlib
from typing import TYPE_CHECKING, Any, NamedTuple

from .constants import (
    ACNH_GAME_KEY,
    LOCAL_NODE_COUNT,
    LOCAL_NODE_SIZE,
    LOCAL_PROTOCOL,
    LOCAL_UPDATE_SESSION,
    LOCAL_UPDATE_SESSION_FIXED,
    MESH_JOIN_RESPONSE,
    MESH_JOIN_RESPONSE_HEADER,
    MESH_LOCATION_FIELD,
    MESH_PROTOCOL,
    MESH_STATION_SIZE,
    MESH_UPDATE,
    MESH_UPDATE_HEADER,
    PIA_CIPHERTEXT_OFFSET,
    PIA_ENCRYPTED_FLAG,
    PIA_FOOTER_SIZE_OFFSET,
    PIA_HEADER_SIZE,
    PIA_MAGIC,
    PIA_NONCE_OFFSET,
    PIA_TAG_OFFSET,
    PIA_VERSION,
    STATION_MESSAGES_WITH_LOCATION,
    STATION_PROTOCOL,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


class RewriteResult(NamedTuple):
    """A rewritten packet, the protocols it carried, and the mappings that applied."""

    packet: bytes
    protocols: tuple[int, ...]
    applied: tuple[tuple[str, str, int], ...]


def _rewrite_ipv4_at(
    data: bytearray,
    offset: int,
    old_address: bytes,
    new_address: bytes,
) -> int:
    end = offset + 4
    if offset < 0 or end > len(data) or data[offset:end] != old_address:
        return 0
    data[offset:end] = new_address
    return 1


def _rewrite_station_location(
    data: bytearray,
    offset: int,
    old_address: bytes,
    new_address: bytes,
    bound: int | None = None,
) -> int:
    """Rewrite only address fields in a Pia station-location structure."""
    limit = len(data) if bound is None else min(bound, len(data))
    if offset + 2 > limit:
        return 0
    public_size, private_size = data[offset], data[offset + 1]
    cursor = offset + 2
    changed = 0
    for size in (public_size, private_size):
        if cursor + size > limit:
            return changed
        if size == 6:
            changed += _rewrite_ipv4_at(data, cursor, old_address, new_address)
        cursor += size
    if cursor + 6 <= limit:
        changed += _rewrite_ipv4_at(data, cursor, old_address, new_address)
    return changed


def _compressed_message_carries(data: bytes, address: bytes) -> bool:
    """Whether a zlib message body mentions an address that should be translated."""
    try:
        body = zlib.decompress(data)
    except zlib.error:
        return False
    return address in body


def iter_message_payloads(data: bytes) -> Iterator[tuple[int, int, int, bool]]:
    """Yield ``(protocol, start, end, compressed)`` for every Pia message.

    The payload spans are returned without decompressing them, so callers can
    rewrite in place and keep the packet length.
    """
    offset = 0
    flags = size = protocol = 0
    saw_message = False
    while offset < len(data):
        present = data[offset]
        if present == 0xFF or (present == 0 and not saw_message):
            break
        offset += 1
        if present & 1:
            if offset >= len(data):
                break
            flags = data[offset]
            offset += 1
        if present & 2:
            if offset + 2 > len(data):
                break
            size = struct.unpack_from(">H", data, offset)[0]
            offset += 2
        if present & 4:
            if offset + 4 > len(data):
                break
            protocol = data[offset]
            offset += 4
        if present & 8:
            if offset + 8 > len(data):
                break
            offset += 8
        if size > len(data) - offset:
            break
        start = offset
        end = offset + size
        compressed = False
        if flags & 0x20 and size:
            try:
                zlib.decompress(data[start:end])
                compressed = True
            except zlib.error:
                pass
        yield protocol, start, end, compressed
        saw_message = True
        offset = end
        offset += -offset % 4


class PiaAddressRewriter:
    """Translate Project Dodo's public LAN address into its C3 link-local address."""

    def __init__(
        self,
        advertise_data: bytes,
        source_mac: bytes,
        game_private_ip: str,
        native_host_ip: str,
    ) -> None:
        if len(advertise_data) < 16:
            raise ValueError("Animal Crossing application data is shorter than 16 bytes")

        from pokeldn.ldn import pia5

        self._pia5: Any = pia5
        self.network_id_le = bytes(advertise_data[0:4])
        self.session_seed = struct.unpack_from("<I", advertise_data, 0x0C)[0]
        self.session_key: bytes = pia5.ldn_session_key(ACNH_GAME_KEY, self.session_seed)
        self.station_crc = pia5.ldn_nonce_crc(self.network_id_le, bytes(source_mac))
        self.game_private_ip = game_private_ip
        self.native_host_ip = native_host_ip
        # Addresses that should have been translated but survived the last rewrite.
        self.last_leftovers: tuple[str, ...] = ()
        # Set when a zlib message carried a translated address and was left untouched.
        self.last_skipped_compressed = False

    def _rewrite_message_payload(
        self,
        data: bytearray,
        protocol: int,
        start: int,
        end: int,
        old_address: bytes,
        new_address: bytes,
    ) -> int:
        if protocol == LOCAL_PROTOCOL:
            return self._rewrite_local_payload(data, start, end, old_address, new_address)
        if protocol == STATION_PROTOCOL:
            return self._rewrite_station_payload(data, start, end, old_address, new_address)
        if protocol == MESH_PROTOCOL:
            return self._rewrite_mesh_payload(data, start, end, old_address, new_address)
        return 0

    def _rewrite_local_payload(
        self,
        data: bytearray,
        start: int,
        end: int,
        old_address: bytes,
        new_address: bytes,
    ) -> int:
        if end - start < LOCAL_UPDATE_SESSION_FIXED or data[start] != 1:
            return 0
        if data[start + 1] != LOCAL_UPDATE_SESSION:
            return 0
        changed = 0
        for index in range(LOCAL_NODE_COUNT):
            address = start + LOCAL_UPDATE_SESSION_FIXED + index * LOCAL_NODE_SIZE
            if address + LOCAL_NODE_SIZE > end:
                break
            changed += _rewrite_ipv4_at(data, address, old_address, new_address)
        return changed

    def _rewrite_station_payload(
        self,
        data: bytearray,
        start: int,
        end: int,
        old_address: bytes,
        new_address: bytes,
    ) -> int:
        if end - start < 18 or data[start] not in STATION_MESSAGES_WITH_LOCATION:
            return 0
        protocol_count = data[start + 15]
        size_offset = start + 16 + protocol_count * 2
        if size_offset + 2 > end:
            return 0
        location_size = struct.unpack_from(">H", data, size_offset)[0]
        location_offset = size_offset + 2
        if location_offset + location_size > end:
            return 0
        return _rewrite_station_location(
            data,
            location_offset,
            old_address,
            new_address,
            bound=location_offset + location_size,
        )

    def _rewrite_mesh_payload(
        self,
        data: bytearray,
        start: int,
        end: int,
        old_address: bytes,
        new_address: bytes,
    ) -> int:
        if end - start < MESH_UPDATE_HEADER:
            return 0
        message_type = data[start]
        if message_type == MESH_UPDATE:
            count = data[start + 10]
            location_offset = start + MESH_UPDATE_HEADER
        elif message_type == MESH_JOIN_RESPONSE:
            if end - start < MESH_JOIN_RESPONSE_HEADER:
                return 0
            if data[start + 1] == 0 and data[start + 2 : start + 4] == b"\xff\xff":
                return 0
            count = data[start + 6]
            location_offset = start + MESH_JOIN_RESPONSE_HEADER
        else:
            return 0
        changed = 0
        for index in range(count):
            offset = location_offset + index * MESH_STATION_SIZE
            if offset + MESH_STATION_SIZE > end:
                break
            changed += _rewrite_station_location(
                data,
                offset,
                old_address,
                new_address,
                bound=min(end, offset + MESH_LOCATION_FIELD),
            )
        return changed

    def rewrite(
        self,
        packet: bytes,
        switch_proxy_ip: str | None = None,
        switch_ldn_ip: str | None = None,
    ) -> RewriteResult:
        """Return the rewritten packet, its protocols, and applied address mappings."""
        self.last_leftovers = ()
        self.last_skipped_compressed = False
        unchanged = RewriteResult(packet, (), ())
        try:
            if (
                len(packet) < PIA_HEADER_SIZE
                or packet[:4] != PIA_MAGIC
                or packet[4] & 0x7F != PIA_VERSION
            ):
                return unchanged

            footer_size = packet[PIA_FOOTER_SIZE_OFFSET]
            footer_start = len(packet) - footer_size if footer_size else len(packet)
            if footer_start < PIA_CIPHERTEXT_OFFSET:
                return unchanged

            nonce = packet[PIA_NONCE_OFFSET:PIA_TAG_OFFSET]
            tag = packet[PIA_TAG_OFFSET:PIA_CIPHERTEXT_OFFSET]
            ciphertext = packet[PIA_CIPHERTEXT_OFFSET:footer_start]
            source_variable = int.from_bytes(packet[9:13], "big")
            iv = self._pia5.gcm_iv(self.station_crc, source_variable, nonce)

            encrypted = bool(packet[4] & PIA_ENCRYPTED_FLAG)
            if encrypted:
                plaintext = self._pia5.decrypt_payload(self.session_key, iv, ciphertext, tag)
                if plaintext is None:
                    return unchanged
            else:
                plaintext = ciphertext

            mappings = [(self.game_private_ip, self.native_host_ip)]
            if switch_proxy_ip and switch_ldn_ip and switch_proxy_ip != switch_ldn_ip:
                mappings.append((switch_proxy_ip, switch_ldn_ip))

            rewritten = bytearray(plaintext)
            counts: dict[tuple[str, str], int] = {}
            for protocol, start, end, compressed in iter_message_payloads(plaintext):
                if compressed:
                    # Recompressing changes the message length, so the framing would have to be
                    # rebuilt and the packet would grow. Report the case instead of guessing.
                    for old_ip, _new_ip in mappings:
                        if _compressed_message_carries(
                            plaintext[start:end], socket.inet_aton(old_ip)
                        ):
                            self.last_skipped_compressed = True
                    continue
                for old_ip, new_ip in mappings:
                    old_address = socket.inet_aton(old_ip)
                    new_address = socket.inet_aton(new_ip)
                    count = self._rewrite_message_payload(
                        rewritten,
                        protocol,
                        start,
                        end,
                        old_address,
                        new_address,
                    )
                    if count:
                        key = (old_ip, new_ip)
                        counts[key] = counts.get(key, 0) + count

            # A translated address that is still in the plaintext means a message layout this
            # bridge does not know about, which otherwise looks like "traffic flows but the
            # visitor never lands".
            self.last_leftovers = tuple(
                old_ip for old_ip, _new_ip in mappings if socket.inet_aton(old_ip) in rewritten
            )

            if not counts:
                return unchanged

            rewritten_plaintext = bytes(rewritten)
            try:
                protocols: tuple[int, ...] = tuple(
                    sorted(
                        {
                            int(message.protocol)
                            for message in self._pia5.parse_messages(rewritten_plaintext)
                        }
                    )
                )
            except (ValueError, struct.error, zlib.error):
                protocols = ()

            if encrypted:
                rewritten_body, rewritten_tag = self._pia5.encrypt_payload(
                    self.session_key, iv, rewritten_plaintext
                )
                packet = (
                    packet[:PIA_TAG_OFFSET] + rewritten_tag + rewritten_body + packet[footer_start:]
                )
            else:
                packet = (
                    packet[:PIA_CIPHERTEXT_OFFSET] + rewritten_plaintext + packet[footer_start:]
                )
            applied = tuple((old_ip, new_ip, count) for (old_ip, new_ip), count in counts.items())
            return RewriteResult(packet, protocols, applied)
        except (KeyError, OSError, ValueError, struct.error, zlib.error):
            return unchanged
