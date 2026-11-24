import pytest

from rada.devices import codec

CODEC8 = bytes.fromhex(
    "000000000000003608010000016B40D8EA30010000000000000000000000000000000105021503010101425E0F01F10000601A014E0000000000000000010000C7CF"
)
CODEC8E = bytes.fromhex(
    "000000000000004A8E010000016B412CEE000100000000000000000000000000000000010005000100010100010011001D00010010015E2C880002000B000000003544C87A000E000000001DD7E06A00000100002994"
)
GETINFO = bytes.fromhex("000000000000000F0C010500000007676574696E666F0100004312")
GETINFO_REPLY = bytes.fromhex(
    "00000000000000900C010600000088494E493A323031392F372F323220373A3232205254433A323031392F372F323220373A3533205253543A32204552523A312053523A302042523A302043463A302046473A3020464C3A302054553A302F302055543A3020534D533A30204E4F4750533A303A3330204750533A31205341543A302052533A332052463A36352053463A31204D443A30010000C78F"
)


def test_codec8_sample():
    assert codec.crc16(CODEC8[8:-4]) == 0xC7CF
    kind, recs = codec.parse_avl(CODEC8[8:-4])
    assert kind == codec.CODEC8
    assert len(recs) == 1
    assert recs[0]["time"] == "2019-06-10T10:04:46+00:00"
    assert recs[0]["io"]["21"] == 3
    assert recs[0]["io"]["78"] == 0


def test_codec8e_sample():
    assert codec.crc16(CODEC8E[8:-4]) == 0x2994
    kind, recs = codec.parse_avl(CODEC8E[8:-4])
    assert kind == codec.CODEC8E
    assert recs[0]["io"]["17"] == 0x1D
    assert recs[0]["io"]["14"] == 0x1DD7E06A


def test_frame_roundtrips_the_sample():
    assert codec.frame(CODEC8[8:-4]) == CODEC8


def test_truncated_body_rejected():
    with pytest.raises(ValueError):
        codec.parse_avl(CODEC8[8:-6])


def test_trailing_bytes_rejected():
    with pytest.raises(ValueError):
        codec.parse_avl(CODEC8[8:-4] + b"\x00")


def test_unknown_codec_rejected():
    with pytest.raises(ValueError):
        codec.parse_avl(b"\x07\x00\x00")


def test_codec12_command_matches_teltonika_sample():
    assert codec.codec12_command("getinfo") == GETINFO


def test_codec12_reply_sample():
    kind, text = codec.parse_codec12(GETINFO_REPLY[8:-4])
    assert kind == codec.CODEC12_RESPONSE
    assert text.startswith("INI:2019/7/22 7:22 RTC:")
    assert text.endswith("MD:0")


@pytest.mark.parametrize(
    "imei,ok",
    [("354002395635202", True), ("354002395635203", False), ("35400239563520", False), ("35400239563520a", False)],
)
def test_luhn(imei, ok):
    assert codec.luhn_ok(imei) is ok


@pytest.mark.parametrize("text", ["", "  ", "getgpsé", "a" * 1001, "get\x00gps"])
def test_bad_commands_refused(text):
    with pytest.raises(ValueError):
        codec.validate_command(text)


def test_command_is_trimmed():
    assert codec.validate_command("  getgps ") == "getgps"


WIKI_IMEI = "358480084593450"


def codec12_reply(text: str) -> bytes:
    data = text.encode("ascii")
    return codec.frame(
        bytes([codec.CODEC12, 1, codec.CODEC12_RESPONSE]) + len(data).to_bytes(4, "big") + data + b"\x01"
    )


@pytest.mark.parametrize(
    "text, iccid",
    [
        (f"IMEI: {WIKI_IMEI}, CCID: 8937002180500123456", "8937002180500123456"),
        (f"IMEI:{WIKI_IMEI} ICCID:89254021000000000112", "89254021000000000112"),
        (f"imei: {WIKI_IMEI}, ccid: 8925402100000000011F", "8925402100000000011"),
    ],
)
def test_iccid_read_from_getimeiccid_reply(text, iccid):
    assert codec.iccid_from_reply(text, WIKI_IMEI) == iccid


@pytest.mark.parametrize(
    "text",
    [
        "IMEI: 358480084593999, CCID: 8937002180500123456",
        "CCID: 8937002180500123456",
        f"IMEI: {WIKI_IMEI}, CCID: 893700218050012345678901",
        f"IMEI: {WIKI_IMEI}, CCID: 8937002180500123456 CCID: 8937002180500123457",
        f"IMEI: {WIKI_IMEI}, IMEI: 358480084593999, CCID: 8937002180500123456",
        GETINFO_REPLY[15:-5].decode("ascii"),
        "",
    ],
)
def test_reply_without_exactly_this_trackers_iccid_is_not_read(text):
    assert codec.iccid_from_reply(text, WIKI_IMEI) is None


def test_codec12_reply_helper_parses_back():
    kind, text = codec.parse_codec12(codec12_reply("IMEI: 1, CCID: 2")[8:-4])
    assert (kind, text) == (codec.CODEC12_RESPONSE, "IMEI: 1, CCID: 2")
