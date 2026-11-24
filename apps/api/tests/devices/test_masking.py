import secrets

import pytest

from rada.devices.masking import mask_secrets

VALUE = secrets.token_hex(4)


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        (f"setparam 3003:{VALUE};3004:{VALUE}", "setparam 3003:***;3004:***"),
        (f"Param ID:3004 Value:{VALUE}", "Param ID:3004 Value:***"),
        (f"setparam 800:0;802:{VALUE};803:1", "setparam 800:0;802:***;803:1"),
        (f"setparam 2004:1.2.3.4;3004:{VALUE};2005:5027", "setparam 2004:1.2.3.4;3004:***;2005:5027"),
        ("setparam 13003:7;30040:8;1802:9", "setparam 13003:7;30040:8;1802:9"),
        ("setparam 3004:", "setparam 3004:"),
        ("setparam 3003:***;3004:***", "setparam 3003:***;3004:***"),
        ("getinfo", "getinfo"),
    ],
)
def test_the_listener_masks_secrets_as_the_database_does(text, masked):
    assert mask_secrets(text) == masked
