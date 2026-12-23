from app.domain.cuisine import groups_for, parse_tags, tags_from_overture


def test_groups_collapse_fine_tags() -> None:
    assert groups_for(parse_tags("sushi;japanese;yakitori")) == ["Japanese"]
    assert groups_for(parse_tags("pizza; pasta")) == ["Italian"]


def test_unknown_tag_kept_as_label() -> None:
    assert groups_for(parse_tags("scandinavian")) == ["Scandinavian"]


def test_tags_that_are_not_cuisines_are_dropped() -> None:
    assert groups_for(parse_tags("italian;pasta;garlic")) == ["Italian"]
    assert groups_for(parse_tags("grill;californian")) == ["Californian"]
    assert groups_for(parse_tags("restaurant")) == []


def test_one_name_per_group() -> None:
    assert groups_for(["breakfast_and_brunch"]) == groups_for(["brunch"]) == ["Brunch"]
    assert groups_for(["indo_chinese"]) == ["Indian", "Chinese"]


def test_overture_categories_map_to_cuisines_only_when_they_name_one() -> None:
    assert tags_from_overture("sushi_restaurant") == ["sushi"]
    assert tags_from_overture("southern_american_restaurant") == ["southern"]
    assert tags_from_overture("cocktail_bar") == []
    assert tags_from_overture("restaurant") == []
    assert tags_from_overture("breakfast_and_brunch_restaurant") == ["breakfast_and_brunch"]
