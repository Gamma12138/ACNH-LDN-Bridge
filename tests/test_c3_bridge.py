from __future__ import annotations

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pokeldn"))

import c3_bridge
from capture_projectdodo_secret import scan_log
from pokeldn.ldn import local_protocol, mesh_protocol, pia5, station_protocol


GAME_PRIVATE_IP = "192.0.2.10"
NATIVE_HOST_IP = "169.254.53.1"
SWITCH_PROXY_IP = "169.254.49.2"
SWITCH_LDN_IP = "169.254.53.2"

GOLDEN_PLAIN_PACKET = bytes.fromhex(
    "32ab986409000000000102030400000401020304050607080000000000000000"
    "7f11007924000000000000000000000001114900000000000000000001000000"
    "0200000003000000040000000000000005000000000000000100000000000000"
    "a9fe35013039000000a9fe35023039000001a9fe35019c400000020000000000"
    "000000ff0000000000000000ff0000000000000000ff0000000000000000ff00"
    "00000000000000ff000000007f110010680000000000000000000000707265"
    "666978c000020a737566666978deadbeef"
)
GOLDEN_ENCRYPTED_PACKET = bytes.fromhex(
    "32ab9864890000000001020304000004010203040506070839b3492a321987d"
    "2e55b414295637fa658853f611a79b331819db1f81b6e70dda142453ce83d78"
    "c818db6d634fc57c208bbf3b4a186c087c5fc43a1476e5ed5b9b3630c80287e"
    "3784ed20de6da63602748553cbd9a8e1907022da0deac1a5ca8c0413cc46c"
    "68d56586d944baa9f991809df5b47e9f099bae5f048c499c719b8b4ece7a92"
    "6d935072573e1c532779acfa09efec5075dae39dbf341ea79e7e2298b892c7"
    "a953ed6ebdaf724f2cd8c791822dc73d86deadbeef"
)


def make_rewriter() -> c3_bridge.AcnhPiaAddressRewriter:
    advertise = bytes.fromhex("10203040000000000000000044332211")
    return c3_bridge.AcnhPiaAddressRewriter(
        advertise,
        bytes.fromhex("48f1eb209b22"),
        GAME_PRIVATE_IP,
        NATIVE_HOST_IP,
    )


def make_packet(
    rewriter: c3_bridge.AcnhPiaAddressRewriter,
    plaintext: bytes,
    *,
    encrypted: bool,
    footer_size: int,
) -> bytes:
    source_variable = 0x01020304
    nonce = bytes.fromhex("0102030405060708")
    header = bytearray(0x20)
    header[0:4] = c3_bridge.PIA_MAGIC
    header[4] = c3_bridge.PIA_VERSION | (
        c3_bridge.PIA_ENCRYPTED_FLAG if encrypted else 0
    )
    header[9:13] = source_variable.to_bytes(4, "big")
    header[15] = footer_size
    header[16:24] = nonce
    footer = bytes.fromhex("deadbeef")[:footer_size]
    if encrypted:
        iv = pia5.gcm_iv(rewriter.station_crc, source_variable, nonce)
        ciphertext, tag = pia5.encrypt_payload(rewriter.session_key, iv, plaintext)
        header[24:32] = tag
    else:
        ciphertext = plaintext
    return bytes(header) + ciphertext + footer


def plaintext_for_packet() -> bytes:
    local = local_protocol.build_update_session(
        sequence_id=1,
        network_id=2,
        host_variable_id=3,
        host_service_variable_id=4,
        host_constant_id=5,
        nodes=[
            (GAME_PRIVATE_IP, 12345, 0),
            (SWITCH_PROXY_IP, 12345, 1),
            (GAME_PRIVATE_IP, 40000, 2),
        ],
    )
    local_message = pia5.build_message(
        local,
        protocol=local_protocol.PROTOCOL,
        message_flags=0x11,
    )
    unrelated = b"prefix" + bytes.fromhex("c000020a") + b"suffix"
    unrelated_message = pia5.build_message(
        unrelated,
        protocol=0x68,
        message_flags=0x11,
    )
    return local_message + unrelated_message


class PiaAddressRewriterTests(unittest.TestCase):
    def test_unencrypted_footer_and_protocol_fields_are_rewritten(self) -> None:
        rewriter = make_rewriter()
        packet = make_packet(
            rewriter,
            plaintext_for_packet(),
            encrypted=False,
            footer_size=4,
        )

        output, protocols, applied = rewriter.rewrite(
            packet,
            SWITCH_PROXY_IP,
            SWITCH_LDN_IP,
        )

        self.assertEqual(protocols, (0x24, 0x68))
        self.assertIn((GAME_PRIVATE_IP, NATIVE_HOST_IP, 2), applied)
        self.assertIn((SWITCH_PROXY_IP, SWITCH_LDN_IP, 1), applied)
        self.assertEqual(output, GOLDEN_PLAIN_PACKET)
        self.assertEqual(output[-4:], bytes.fromhex("deadbeef"))
        rewritten = output[c3_bridge.PIA_CIPHERTEXT_OFFSET:-4]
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

        output, protocols, applied = rewriter.rewrite(
            packet,
            SWITCH_PROXY_IP,
            SWITCH_LDN_IP,
        )

        self.assertEqual(protocols, (0x24, 0x68))
        self.assertEqual(sum(count for _, _, count in applied), 3)
        self.assertEqual(output, GOLDEN_ENCRYPTED_PACKET)
        self.assertNotEqual(
            output[c3_bridge.PIA_TAG_OFFSET:c3_bridge.PIA_CIPHERTEXT_OFFSET],
            packet[c3_bridge.PIA_TAG_OFFSET:c3_bridge.PIA_CIPHERTEXT_OFFSET],
        )
        self.assertEqual(output[-4:], bytes.fromhex("deadbeef"))
        source_variable = int.from_bytes(output[9:13], "big")
        iv = pia5.gcm_iv(
            rewriter.station_crc,
            source_variable,
            output[16:24],
        )
        plaintext = pia5.decrypt_payload(
            rewriter.session_key,
            iv,
            output[32:-4],
            output[24:32],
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
        packet = make_packet(
            rewriter,
            message,
            encrypted=False,
            footer_size=0,
        )

        output, protocols, applied = rewriter.rewrite(
            packet,
            SWITCH_PROXY_IP,
            SWITCH_LDN_IP,
        )

        self.assertEqual(output, packet)
        self.assertEqual(protocols, ())
        self.assertEqual(applied, ())

    def test_station_location_only_rewrites_address_fields(self) -> None:
        rewriter = make_rewriter()
        location = station_protocol.station_location(
            GAME_PRIVATE_IP,
            12345,
            station_protocol.ldn_constant_id(bytes.fromhex("48f1eb209b22")),
            1,
            2,
        )
        request = station_protocol.build_connection_request(
            target_constant_id=1,
            target_variable_id=2,
            protocols=((0x14, 1),),
            location=location,
        )
        message = pia5.build_message(
            request,
            protocol=station_protocol.PROTOCOL,
            message_flags=0x01,
        )
        packet = make_packet(rewriter, message, encrypted=False, footer_size=0)

        output, protocols, applied = rewriter.rewrite(
            packet,
            SWITCH_PROXY_IP,
            SWITCH_LDN_IP,
        )

        self.assertEqual(protocols, (0x14,))
        self.assertEqual(applied, ((GAME_PRIVATE_IP, NATIVE_HOST_IP, 2),))
        rewritten = pia5.parse_messages(output[0x20:])[0]
        parsed = station_protocol.parse_connection_response(
            b"\x02\x00" + rewritten.payload[2:]
        )
        self.assertEqual(parsed["location"]["public"][0], NATIVE_HOST_IP)
        self.assertEqual(parsed["location"]["private"][0], NATIVE_HOST_IP)

    def test_mesh_station_entries_are_rewritten_at_their_offsets(self) -> None:
        rewriter = make_rewriter()
        location = station_protocol.station_location(
            GAME_PRIVATE_IP,
            12345,
            station_protocol.ldn_constant_id(bytes.fromhex("48f1eb209b22")),
            1,
            2,
        )
        entries = (
            location.ljust(64, b"\0") + bytes((0, 0, 0, 0))
            + location.ljust(64, b"\0") + bytes((1, 0, 0, 0))
        )
        update = (
            bytes((mesh_protocol.UPDATE_MESH, 2, 0, 0))
            + struct.pack(">I", 1)
            + bytes((1, 0, 2, 0))
            + entries
        )
        message = pia5.build_message(
            update,
            protocol=mesh_protocol.PROTOCOL,
            message_flags=0x01,
        )
        packet = make_packet(rewriter, message, encrypted=False, footer_size=0)

        output, protocols, applied = rewriter.rewrite(
            packet,
            SWITCH_PROXY_IP,
            SWITCH_LDN_IP,
        )

        self.assertEqual(protocols, (0x18,))
        self.assertEqual(applied, ((GAME_PRIVATE_IP, NATIVE_HOST_IP, 4),))
        rewritten = pia5.parse_messages(output[0x20:])[0]
        parsed = mesh_protocol.parse_update_mesh(rewritten.payload)
        self.assertEqual(
            [entry["location"]["public"][0] for entry in parsed["station_info"]],
            [NATIVE_HOST_IP, NATIVE_HOST_IP],
        )

    def test_malformed_message_returns_packet_without_raising(self) -> None:
        rewriter = make_rewriter()
        malformed = b"\x7f\x11\xff\xff\x68\x00\x00\x00"
        packet = make_packet(
            rewriter,
            malformed,
            encrypted=False,
            footer_size=0,
        )

        output, protocols, applied = rewriter.rewrite(
            packet,
            SWITCH_PROXY_IP,
            SWITCH_LDN_IP,
        )

        self.assertEqual(output, packet)
        self.assertEqual(protocols, ())
        self.assertEqual(applied, ())

    def test_unknown_layout_reports_the_address_it_could_not_translate(self) -> None:
        rewriter = make_rewriter()
        unknown = pia5.build_message(
            b"before" + bytes.fromhex("c000020a") + b"after",
            protocol=0x68,
            message_flags=0x11,
        )
        packet = make_packet(rewriter, unknown, encrypted=False, footer_size=0)

        output, protocols, applied = rewriter.rewrite(
            packet,
            SWITCH_PROXY_IP,
            SWITCH_LDN_IP,
        )

        self.assertEqual(output, packet)
        self.assertEqual(applied, ())
        self.assertEqual(rewriter.last_leftovers, (GAME_PRIVATE_IP,))

    def test_compressed_message_with_a_translated_address_is_reported(self) -> None:
        rewriter = make_rewriter()
        compressed = zlib.compress(
            b"mesh" + bytes.fromhex("c000020a") + b"tail"
        )
        message = pia5.build_message(
            compressed,
            protocol=0x68,
            message_flags=0x11 | pia5.MESSAGE_FLAG_ZLIB,
        )
        packet = make_packet(rewriter, message, encrypted=False, footer_size=0)

        output, protocols, applied = rewriter.rewrite(
            packet,
            SWITCH_PROXY_IP,
            SWITCH_LDN_IP,
        )

        self.assertEqual(output, packet)
        self.assertEqual(protocols, ())
        self.assertEqual(applied, ())
        self.assertTrue(rewriter.last_skipped_compressed)
        self.assertEqual(rewriter.last_leftovers, ())


class CaptureTests(unittest.TestCase):
    def test_scan_log_reads_the_security_config_hex(self) -> None:
        old_passphrase = bytes(range(16))
        passphrase = bytes(range(16, 32))
        old_config = struct.pack("<HH", 1, len(old_passphrase)) + old_passphrase
        config = struct.pack("<HH", 1, len(passphrase)) + passphrase
        old_config = old_config.ljust(0x44, b"\0")
        config = config.ljust(0x44, b"\0")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nx_play.log"
            path.write_bytes(
                b"unrelated\nldn: security config "
                + " ".join(f"{byte:02x}" for byte in old_config).encode()
                + b"\nldn: security config "
                + " ".join(f"{byte:02x}" for byte in config).encode()
                + b"\n"
            )

            candidates = scan_log(path)

        self.assertEqual(candidates, {passphrase: "mode=1 len=16 log line 3"})


class NetworkProfileTests(unittest.TestCase):
    @mock.patch.object(c3_bridge, "detect_lan_ipv4", return_value="192.168.1.20")
    def test_loopback_profile_needs_no_ip_arguments(self, _detect) -> None:
        args = c3_bridge.parse_args(["--port", "COM7", "--keys", "prod.keys"])

        self.assertEqual(args.game_ip, "127.0.0.1")
        self.assertEqual(args.switch_ip, "169.254.49.2")
        self.assertEqual(args.control_ip, "192.168.1.20")
        self.assertEqual(args.game_private_ip, "192.168.1.20")


if __name__ == "__main__":
    unittest.main()
