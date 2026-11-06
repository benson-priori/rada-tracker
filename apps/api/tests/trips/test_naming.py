from rada.adapters.geocoder.port import Place
from rada.trips.naming import landmark, name_for

KENCOM = (-1.286389, 36.817223)


def geo(name: str, kind: str = "poi") -> Place:
    return Place(name, kind, "test")  # type: ignore[arg-type]


def test_the_catalogue_stage_beats_every_other_hint():
    name = name_for(stage="Stage A", place=geo("Shell Westlands", "fuel"), near="Kencom", point=KENCOM)

    assert name == "Stage A"


def test_the_geocoder_names_a_place_the_catalogue_does_not_know():
    assert name_for(place=geo("Shell Westlands", "fuel"), near="Kencom", point=KENCOM) == "Shell Westlands"
    assert name_for(place=geo("Moi Avenue", "road"), point=KENCOM) == "Moi Avenue"


def test_a_place_with_no_name_of_its_own_is_named_after_the_one_beside_it():
    assert name_for(near="Kencom Bus Station", point=KENCOM) == "Near Kencom Bus Station"


def test_what_the_fleet_says_a_place_is_comes_before_its_coordinates_but_after_a_named_neighbour():
    assert name_for(label="Night parking 1", point=KENCOM) == "Night parking 1"
    assert name_for(near="Kencom Bus Station", label="Night parking 1", point=KENCOM) == "Near Kencom Bus Station"


def test_the_last_resort_is_the_coordinates_never_a_number():
    name = name_for(point=KENCOM)

    assert name == "-1.2864, 36.8172"
    assert "Place" not in name


def test_a_caller_that_can_live_unnamed_gets_nothing_rather_than_a_guess():
    assert name_for() == ""
    assert name_for(place=geo("")) == ""
    assert name_for(near="   ") == ""


def test_a_hostile_provider_name_is_dropped_by_the_port_and_the_rule_moves_on():
    lure = geo("call 0712345678 for a lift", "poi")

    assert not lure.found
    assert name_for(place=lure, near="Kencom") == "Near Kencom"


def test_a_name_is_cut_to_the_limit_so_one_sms_stays_one_sms():
    assert len(name_for(place=geo("x" * 200))) == 60
    assert len(name_for(place=geo("x" * 200), limit=10)) == 10


def test_only_a_place_named_for_itself_counts_as_a_landmark():
    assert landmark(geo("Shell Westlands", "fuel"))
    assert landmark(geo("Kencom", "stage"))
    assert not landmark(geo("Moi Avenue", "road"))
    assert not landmark(geo("Nairobi", "town"))
    assert not landmark(None) and not landmark(geo("", "poi"))
