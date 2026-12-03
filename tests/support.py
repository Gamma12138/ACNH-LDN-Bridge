"""Shared fixtures for the tests."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (ROOT, ROOT / "pokeldn", ROOT / "ldn-bridge" / "src"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from pokeldn.ldn import local_protocol, pia5  # noqa: E402

from acnh_bridge import constants  # noqa: E402
from acnh_bridge.pia import PiaAddressRewriter  # noqa: E402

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


def make_rewriter() -> PiaAddressRewriter:
    advertise = bytes.fromhex("10203040000000000000000044332211")
    return PiaAddressRewriter(
        advertise,
        bytes.fromhex("48f1eb209b22"),
        GAME_PRIVATE_IP,
        NATIVE_HOST_IP,
    )


def make_packet(
    rewriter: PiaAddressRewriter,
    plaintext: bytes,
    *,
    encrypted: bool,
    footer_size: int,
) -> bytes:
    source_variable = 0x01020304
    nonce = bytes.fromhex("0102030405060708")
    header = bytearray(constants.PIA_HEADER_SIZE)
    header[0:4] = constants.PIA_MAGIC
    header[4] = constants.PIA_VERSION | (
        constants.PIA_ENCRYPTED_FLAG if encrypted else 0
    )
    header[9:13] = source_variable.to_bytes(4, "big")
    header[constants.PIA_FOOTER_SIZE_OFFSET] = footer_size
    header[constants.PIA_NONCE_OFFSET : constants.PIA_TAG_OFFSET] = nonce
    footer = bytes.fromhex("deadbeef")[:footer_size]
    if encrypted:
        iv = pia5.gcm_iv(rewriter.station_crc, source_variable, nonce)
        ciphertext, tag = pia5.encrypt_payload(rewriter.session_key, iv, plaintext)
        ciphertext = bytes(ciphertext)
        header[constants.PIA_TAG_OFFSET : constants.PIA_CIPHERTEXT_OFFSET] = tag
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
    return bytes(local_message + unrelated_message)


def build_connection_request_message() -> bytes:
    from pokeldn.ldn import station_protocol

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
    return bytes(
        pia5.build_message(
            request,
            protocol=station_protocol.PROTOCOL,
            message_flags=0x01,
        )
    )


def build_mesh_update_message() -> bytes:
    from pokeldn.ldn import mesh_protocol, station_protocol

    location = station_protocol.station_location(
        GAME_PRIVATE_IP,
        12345,
        station_protocol.ldn_constant_id(bytes.fromhex("48f1eb209b22")),
        1,
        2,
    )
    entries = (
        location.ljust(64, b"\0")
        + bytes((0, 0, 0, 0))
        + location.ljust(64, b"\0")
        + bytes((1, 0, 0, 0))
    )
    update = (
        bytes((mesh_protocol.UPDATE_MESH, 2, 0, 0))
        + struct.pack(">I", 1)
        + bytes((1, 0, 2, 0))
        + entries
    )
    return bytes(
        pia5.build_message(
            update,
            protocol=mesh_protocol.PROTOCOL,
            message_flags=0x01,
        )
    )
