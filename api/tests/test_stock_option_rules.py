"""Fast validation checks for optional brands and editable choices."""

import pytest
from pydantic import ValidationError

from app.options import OptionCreate, OptionUpdate
from app.stock import ModelCreate, ModelUpdate


def test_brand_and_code_optional_and_whitespace_normalized():
    m = ModelCreate(title_en=" Shirt ", brand=" ", code=" ")
    assert m.title_en == "Shirt" and m.brand is None and m.code is None
    assert ModelCreate(title_en="Shirt").brand is None
    assert ModelUpdate(brand=None).model_fields_set == {"brand"}


@pytest.mark.parametrize("value", [" ", None])
def test_blank_model_name_is_rejected(value):
    with pytest.raises(ValidationError):
        ModelCreate(title_en=value)
    with pytest.raises(ValidationError):
        ModelUpdate(title_en=value)


def test_dropdown_names_and_scope_validation():
    assert (
        OptionCreate(kind="fabric", name_en=" Cotton  blend ").name_en == "Cotton blend"
    )
    with pytest.raises(ValidationError):
        OptionCreate(kind="fabric", name_en="Cotton", audience_id=1)
    with pytest.raises(ValidationError):
        OptionCreate(kind="category", name_en=" ")
    with pytest.raises(ValidationError):
        OptionUpdate(name_en=None)
    assert OptionUpdate(active=False).model_dump(exclude_unset=True) == {
        "active": False
    }
