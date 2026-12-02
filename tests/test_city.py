from sosync import city, scenario


def test_addresses_round_trip_to_within_one_cell():
    for y in range(city.H):
        for x in range(city.W):
            if city.is_water_body(x, y):
                continue
            p = city.search(city.address_text(x, y))[0]
            assert p.precision == "exact"
            assert city.dist((p.x, p.y), (x, y)) <= 1.01, (x, y, p)


def test_ambiguous_landmarks_return_every_match_until_a_ward_is_given():
    both = city.search("behind Murugan kovil")
    assert {p.id for p in both} == {"L07", "L08"}
    one = city.search("Murugan mandir ke peeche, Kamala Nagar")
    assert one[0].id == "L07"


def test_ward_only_text_is_too_vague():
    places = city.search("somewhere in Lake View")
    assert [p.precision for p in places] == ["area"]
    assert city.place(places[0].id).precision == "area"


def test_place_ids_parse_and_reject_garbage():
    assert city.place("L13").label.startswith("Jama Masjid")
    assert city.place("A-KN-3-14").precision == "exact"
    assert city.place("W-OT").precision == "area"
    assert city.place("L99") is None and city.place("A-ZZ-1-1") is None and city.place("") is None


def test_relief_camps_and_base_stay_dry_at_the_highest_flood():
    peak = 3.9
    for lm in city.CAMPS + [city.BASE, city.HELIPAD]:
        assert city.depth(lm.x, lm.y, scenario.water_level(scenario.SIM_END, peak)) == 0, lm.name
