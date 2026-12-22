from app.domain.cuisine import groups_for, parse_tags


def test_groups_collapse_fine_tags() -> None:
    assert groups_for(parse_tags("sushi;japanese;yakitori")) == ["Japanese"]
    assert groups_for(parse_tags("pizza; pasta")) == ["Italian"]


def test_unknown_tag_kept_as_label() -> None:
    assert groups_for(parse_tags("garlic")) == ["Garlic"]
