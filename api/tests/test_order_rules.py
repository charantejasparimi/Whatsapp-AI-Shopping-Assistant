import pytest

from app.orders import STEPS, CustomerIn, OrderCreate, check_status, normalize_phone


def test_steps_per_type():
    assert STEPS["tailoring"] == ["new", "measuring", "stitching", "ready", "delivered"]
    assert STEPS["printing"] == ["new", "design", "printing", "ready", "delivered"]


@pytest.mark.parametrize(("t", "s"), [("tailoring", "design"), ("printing", "stitching"), ("tailoring", "done")])
def test_status_must_be_a_step_of_the_type(t, s):
    with pytest.raises(ValueError):
        check_status(t, s)


def test_valid_status_passes():
    assert check_status("printing", "design") == "design"


@pytest.mark.parametrize(("raw", "want"), [("98765 43210", "9876543210"), ("+91 98765-43210", "9876543210"), ("09876543210", "9876543210")])
def test_phone_is_normalised(raw, want):
    assert normalize_phone(raw) == want
    assert CustomerIn(name="A", phone=raw).phone == want


@pytest.mark.parametrize("raw", ["12345", "1234567890", "98765432101"])
def test_bad_phone_is_rejected(raw):
    with pytest.raises(ValueError):
        CustomerIn(name="A", phone=raw)


def test_items_only_on_printing_orders():
    with pytest.raises(ValueError):
        OrderCreate(type="tailoring", customer={"name": "A"}, title="Shirt", items=[{"size_label": "L", "qty": 2}])


def test_measurements_are_cleaned_and_sizes_normalised():
    o = OrderCreate(
        type="printing",
        customer={"name": "A"},
        title="  Jerseys ",
        measurements={" chest ": " 40 ", "blank": " "},
        items=[{"size_label": "xxl", "qty": 3}],
    )
    assert o.title == "Jerseys"
    assert o.measurements == {"chest": "40"}
    assert o.items[0].size_label == "2XL"


def test_customer_name_needed_without_id():
    with pytest.raises(ValueError):
        OrderCreate(type="tailoring", customer={"phone": "9876543210"}, title="Shirt")
