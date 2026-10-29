import pytest

from rada.adapters.geocoder.port import MAX_NAME, Place, cache_key, clean_name, normalise_kind, nothing


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Kencom Stage", "Kencom Stage"),
        ("  Kencom   Stage  ", "Kencom Stage"),
        ("Kencom\nStage", "Kencom Stage"),
        ("Kencom\r\n\tStage", "Kencom Stage"),
        (f"Kencom{chr(0x2028)}Stage", "Kencom Stage"),
        (f"Kencom{chr(0)}Stage", "KencomStage"),
        (f"Kencom{chr(0x202E)}Stage", "KencomStage"),
        ("", ""),
        ("   ", ""),
        (None, ""),
        ("\n\r\t", ""),
        ("Mombasa Road / Nyayo Stadium", "Mombasa Road / Nyayo Stadium"),
        ("Kenyatta Avenue, Nairobi", "Kenyatta Avenue, Nairobi"),
    ],
)
def test_clean_name_removes_breaks_and_hidden_characters_without_mangling_real_names(raw, expected):
    assert clean_name(raw) == expected


@pytest.mark.parametrize(
    "lure",
    [
        "M-PESA REVERSAL: call 0712345678 now",
        "Stage, call 0712 345 678",
        "Pay +254-712-345-678 for parking",
        "Stage https://bit.ly/x?pay=1",
        "Kencom HTTP://evil.example",
        "Visit www.example.co.ke",
        "Refund at bit.ly/abc",
        "Stage\nhttps://bit.ly/x",
        "Refund at evil.com today",
        "Stage " + "".join(chr(0xFF10 + int(d)) for d in "0712345678"),
        "Stage 0712" + chr(0x200B) + "345678",
    ],
)
def test_a_name_carrying_a_phone_number_or_a_link_is_dropped_whole(lure):
    assert clean_name(lure) == ""
    assert not Place(lure, "stage", "nominatim").found


@pytest.mark.parametrize(
    "name",
    [
        "Outer Ring Road 2",
        "Thika Road, Exit 7",
        "Stage 12 / Gate 345",
        "A104 Nairobi-Nakuru",
        "St. Austin's Road",
        "Phase 2.1 Estate",
        "Moi Ave/Haile Selassie",
    ],
)
def test_ordinary_names_with_numbers_or_slashes_survive(name):
    assert clean_name(name) == name


def test_clean_name_caps_length_and_leaves_no_trailing_space():
    assert clean_name("x" * 200) == "x" * MAX_NAME
    capped = clean_name("y" * (MAX_NAME - 1) + " tail")
    assert len(capped) <= MAX_NAME and capped == capped.strip()


def test_place_sanitises_on_construction_so_no_adapter_can_forget():
    place = Place("Kencom\r\nStage" + "!" * 200, "stage", "nominatim")
    assert "\n" not in place.name and len(place.name) == MAX_NAME
    assert place.found and place.kind == "stage" and place.source == "nominatim"


def test_place_closes_the_kind_vocabulary_on_construction():
    assert Place("Somewhere", "fnord", "google").kind == "unknown"
    assert normalise_kind("stage") == "stage" and normalise_kind(None) == "unknown"


def test_nothing_is_an_empty_place_that_reports_not_found():
    place = nothing("nominatim")
    assert not place.found and place.name == "" and place.kind == "unknown" and place.source == "nominatim"


def test_cache_key_rounds_to_about_eleven_metres_so_one_turn_point_is_geocoded_once():
    assert cache_key(-1.286389, 36.817223) == cache_key(-1.2863912, 36.8172249)
    assert cache_key(-1.286389, 36.817223) != cache_key(-1.2865, 36.817223)
    assert cache_key(0, 0) == "0.0000,0.0000"
