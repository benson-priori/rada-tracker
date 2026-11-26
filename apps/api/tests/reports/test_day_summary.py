from uuid import uuid4

from rada.reports.day_summary import DayFigures, MpesaFigure, VehicleDayRow, summarise


def row(trips=0, metres=0, seconds=0, linked: bool | None = False, cents: int | None = 0, plate="KDS 001A"):
    return VehicleDayRow(uuid4(), plate, trips, metres, seconds, linked, cents)


def test_a_vehicle_reads_its_average_trip_and_mpesa_per_trip():
    summary = summarise([row(3, 22000, 7200, True, 18500)])
    assert summary.vehicles[0].figures == DayFigures(3, 22000, 2400, MpesaFigure("received", 18500, 6167))


def test_a_vehicle_without_trips_has_no_average_and_no_per_trip_figure():
    figures = summarise([row(0, 0, 0, True, 500)]).vehicles[0].figures
    assert figures.average_trip_s is None
    assert figures.mpesa == MpesaFigure("received", 500, None)


def test_no_till_and_no_money_reads_not_linked():
    assert summarise([row(2, 9000, 3600)]).vehicles[0].figures.mpesa == MpesaFigure("not_linked")


def test_money_without_a_till_still_reads_as_received():
    assert summarise([row(1, 4000, 1800, False, 700)]).vehicles[0].figures.mpesa == MpesaFigure("received", 700, 700)


def test_a_reader_who_may_not_see_money_reads_hidden_for_vehicle_and_fleet():
    summary = summarise([row(2, 9000, 3600, None, None)])
    assert summary.vehicles[0].figures.mpesa == MpesaFigure("hidden")
    assert summary.fleet.mpesa == MpesaFigure("hidden")


def test_the_fleet_is_the_sum_of_its_vehicles_and_divides_like_by_like():
    summary = summarise([row(3, 22000, 7200, True, 18500), row(1, 5000, 1800, False, 0, plate="KDS 002A")])
    assert summary.fleet == DayFigures(4, 27000, 2250, MpesaFigure("received", 18500, 4625))
    assert [v.plate for v in summary.vehicles] == ["KDS 001A", "KDS 002A"]


def test_an_empty_fleet_reads_zeros_and_not_linked():
    assert summarise([]).fleet == DayFigures(0, 0, None, MpesaFigure("not_linked"))
