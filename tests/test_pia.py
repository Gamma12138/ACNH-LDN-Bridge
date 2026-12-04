"""Pia framing and address translation."""

from __future__ import annotations

import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pokeldn.ldn import (
    local_protocol,
    mesh_protocol,
    pia5,
    station_protocol,
)

from acnh_bridge import constants, pia
from support import (
    GAME_PRIVATE_IP,
    GOLDEN_ENCRYPTED_PACKET,
    GOLDEN_PLAIN_PACKET,
    NATIVE_HOST_IP,
    SWITCH_LDN_IP,
    SWITCH_PROXY_IP,
    build_connection_request_message,
    build_mesh_update_message,
    make_packet,
    make_rewriter,
    plaintext_for_packet,
)


class PiaAddressRewriterTests(unittest.TestCase):
    def test_unencrypted_footer_and_protocol_fields_are_rewritten(self) -> None:
        rewriter = make_rewriter()
        packet = make_packet(
            rewriter,
            plaintext_for_packet(),
            encrypted=False,
            footer_size=4,
        )

        result = rewriter.rewrite(packet, SWITCH_PROXY_IP, SWITCH_LDN_IP)

        self.assertEqual(result.protocols, (0x24, 0x68))
        self.assertIn((GAME_PRIVATE_IP, NATIVE_HOST_IP, 2), result.applied)
        self.assertIn((SWITCH_PROXY_IP, SWITCH_LDN_IP, 1), result.applied)
        self.assertEqual(result.packet, GOLDEN_PLAIN_PACKET)
        self.assertEqual(result.packet[-4:], bytes.fromhex("deadbeef"))
        # The fixture keeps the address inside an unrelated protocol on purpose, so the
        # detector must report exactly that one leftover.
        self.assertEqual(rewriter.last_leftovers, (GAME_PRIVATE_IP,))
        rewritten = result.packet[constants.PIA_CIPHERTEXT_OFFSET : -4]
        local = pia5.parse_messages(rewritten)[0]
        parsed = local_protocol.parse_update_session(local.payload)
        self.assertEqual(parsed.nodes[0].ip, NATIVE_HOST_IP)
        self.assertEqual(parsed.nodes[1].ip, SWITCH_LDN_IP)
        self.assertEqual(parsed.nodes[2].ip, NATIVE_HOST_IP)
        unrelated = pia5.parse_messages(rewritten)[1]
        self.assertIn(bytes.fromhex("c000020a"), unrelated.payload)

    def test_encrypted_packet_recalculates_tag_and_preserves_footer(self) -> None:
        rewriter = make_rewriter()
        packet = make_packet(
            rewriter,
            plaintext_for_packet(),
            encrypted=True,
            footer_size=4,
        )

        result = rewriter.rewrite(packet, SWITCH_PROXY_IP, SWITCH_LDN_IP)

        self.assertEqual(result.protocols, (0x24, 0x68))
        self.assertEqual(sum(count for _, _, count in result.applied), 3)
        self.assertEqual(result.packet, GOLDEN_ENCRYPTED_PACKET)
        self.assertNotEqual(
            result.packet[constants.PIA_TAG_OFFSET : constants.PIA_CIPHERTEXT_OFFSET],
            packet[constants.PIA_TAG_OFFSET : constants.PIA_CIPHERTEXT_OFFSET],
        )
        self.assertEqual(result.packet[-4:], bytes.fromhex("deadbeef"))
        source_variable = int.from_bytes(result.packet[9:13], "big")
        iv = pia5.gcm_iv(
            rewriter.station_crc,
            source_variable,
            result.packet[constants.PIA_NONCE_OFFSET : constants.PIA_TAG_OFFSET],
        )
        plaintext = pia5.decrypt_payload(
            rewriter.session_key,
            iv,
            result.packet[constants.PIA_CIPHERTEXT_OFFSET : -4],
            result.packet[constants.PIA_TAG_OFFSET : constants.PIA_CIPHERTEXT_OFFSET],
        )
        self.assertIsNotNone(plaintext)
        local = pia5.parse_messages(plaintext)[0]
        parsed = local_protocol.parse_update_session(local.payload)
        self.assertEqual(parsed.nodes[0].ip, NATIVE_HOST_IP)
        self.assertEqual(parsed.nodes[1].ip, SWITCH_LDN_IP)

    def test_unrelated_ip_bytes_are_not_blindly_replaced(self) -> None:
        rewriter = make_rewriter()
        payload = b"before" + bytes.fromhex("c000020a") + b"after"
        message = pia5.build_message(payload, protocol=0x68, message_flags=0x11)
        packet = make_packet(rewriter, message, encrypted=False, footer_size=0)

        result = rewriter.rewrite(packet, SWITCH_PROXY_IP, SWITCH_LDN_IP)

        self.assertEqual(result.packet, packet)
        self.assertEqual(result.protocols, ())
        self.assertEqual(result.applied, ())

    def test_station_location_only_rewrites_address_fields(self) -> None:
        rewriter = make_rewriter()
        packet = make_packet(
            rewriter,
            build_connection_request_message(),
            encrypted=False,
            footer_size=0,
        )

        result = rewriter.rewrite(packet, SWITCH_PROXY_IP, SWITCH_LDN_IP)

        self.assertEqual(result.protocols, (0x14,))
        self.assertEqual(result.applied, ((GAME_PRIVATE_IP, NATIVE_HOST_IP, 2),))
        rewritten = pia5.parse_messages(result.packet[0x20:])[0]
        parsed = station_protocol.parse_connection_response(b"\x02\x00" + rewritten.payload[2:])
        self.assertEqual(parsed["location"]["public"][0], NATIVE_HOST_IP)
        self.assertEqual(parsed["location"]["private"][0], NATIVE_HOST_IP)

    def test_mesh_station_entries_are_rewritten_at_their_offsets(self) -> None:
        rewriter = make_rewriter()
        packet = make_packet(
            rewriter,
            build_mesh_update_message(),
            encrypted=False,
            footer_size=0,
        )

        result = rewriter.rewrite(packet, SWITCH_PROXY_IP, SWITCH_LDN_IP)

        self.assertEqual(result.protocols, (0x18,))
        self.assertEqual(result.applied, ((GAME_PRIVATE_IP, NATIVE_HOST_IP, 4),))
        rewritten = pia5.parse_messages(result.packet[0x20:])[0]
        parsed = mesh_protocol.parse_update_mesh(rewritten.payload)
        self.assertEqual(
            [entry["location"]["public"][0] for entry in parsed["station_info"]],
            [NATIVE_HOST_IP, NATIVE_HOST_IP],
        )

    def test_malformed_message_returns_packet_without_raising(self) -> None:
        rewriter = make_rewriter()
        malformed = b"\x7f\x11\xff\xff\x68\x00\x00\x00"
        packet = make_packet(rewriter, malformed, encrypted=False, footer_size=0)

        result = rewriter.rewrite(packet, SWITCH_PROXY_IP, SWITCH_LDN_IP)

        self.assertEqual(result.packet, packet)
        self.assertEqual(result.protocols, ())
        self.assertEqual(result.applied, ())

    def test_unknown_layout_reports_the_address_it_could_not_translate(self) -> None:
        rewriter = make_rewriter()
        unknown = pia5.build_message(
            b"before" + bytes.fromhex("c000020a") + b"after",
            protocol=0x68,
            message_flags=0x11,
        )
        packet = make_packet(rewriter, unknown, encrypted=False, footer_size=0)

        result = rewriter.rewrite(packet, SWITCH_PROXY_IP, SWITCH_LDN_IP)

        self.assertEqual(result.packet, packet)
        self.assertEqual(result.applied, ())
        self.assertEqual(rewriter.last_leftovers, (GAME_PRIVATE_IP,))

    def test_compressed_message_with_a_translated_address_is_reported(self) -> None:
        rewriter = make_rewriter()
        compressed = zlib.compress(b"mesh" + bytes.fromhex("c000020a") + b"tail")
        message = pia5.build_message(
            compressed,
            protocol=0x68,
            message_flags=0x11 | pia5.MESSAGE_FLAG_ZLIB,
        )
        packet = make_packet(rewriter, message, encrypted=False, footer_size=0)

        result = rewriter.rewrite(packet, SWITCH_PROXY_IP, SWITCH_LDN_IP)

        self.assertEqual(result.packet, packet)
        self.assertEqual(result.protocols, ())
        self.assertEqual(result.applied, ())
        self.assertTrue(rewriter.last_skipped_compressed)
        self.assertEqual(rewriter.last_leftovers, ())

    def test_rewrite_is_idempotent(self) -> None:
        rewriter = make_rewriter()
        packet = make_packet(rewriter, plaintext_for_packet(), encrypted=True, footer_size=4)

        first = rewriter.rewrite(packet, SWITCH_PROXY_IP, SWITCH_LDN_IP)
        second = rewriter.rewrite(first.packet, SWITCH_PROXY_IP, SWITCH_LDN_IP)

        self.assertEqual(second.packet, first.packet)
        self.assertEqual(second.applied, ())


class StationLocationBoundTests(unittest.TestCase):
    def test_a_station_location_cannot_reach_past_its_own_size(self) -> None:
        import socket
        import struct

        rewriter = make_rewriter()
        old = socket.inet_aton(GAME_PRIVATE_IP)
        new = socket.inet_aton(NATIVE_HOST_IP)
        data = bytearray(48)
        data[0] = 1  # a station message that carries a location
        data[15] = 0  # no extra protocols after the header
        struct.pack_into(">H", data, 16, 2)  # the location is only the two size bytes
        data[18] = 6  # the location claims a public address...
        data[19] = 6
        data[20:24] = old  # ...but this is the next field of the message

        changed = rewriter._rewrite_station_payload(data, 0, len(data), old, new)

        self.assertEqual(changed, 0)
        self.assertEqual(bytes(data[20:24]), old)

    def _location(self) -> tuple[bytearray, bytes, bytes]:
        import socket
        import struct

        old = socket.inet_aton(GAME_PRIVATE_IP)
        new = socket.inet_aton(NATIVE_HOST_IP)
        # size 6 is a four-byte address plus a two-byte port.
        field = old + struct.pack(">H", 12345)
        return bytearray(b"\x06\x06" + field + field + field), old, new

    def test_the_bound_stops_before_the_next_address(self) -> None:
        data, old, new = self._location()

        changed = pia._rewrite_station_location(data, 0, old, new, bound=8)

        self.assertEqual(changed, 1)
        self.assertEqual(bytes(data[2:6]), new)
        self.assertEqual(bytes(data[8:12]), old)

    def test_without_a_bound_every_address_in_the_record_is_rewritten(self) -> None:
        data, old, new = self._location()

        changed = pia._rewrite_station_location(data, 0, old, new)

        self.assertEqual(changed, 3)
        self.assertEqual(bytes(data[8:12]), new)
        self.assertEqual(bytes(data[14:18]), new)


if __name__ == "__main__":
    unittest.main()
