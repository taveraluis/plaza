from decimal import Decimal, ROUND_HALF_UP

Money = Decimal


def money(value: Decimal | int | float | str) -> Money:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def line_cost(
    quantity: int,
    unit_price: Decimal | int | float | str,
    min_order_qty: int,
    preferential_after_qty: int | None,
    preferential_unit_price: Decimal | int | float | str | None,
) -> tuple[Money, str | None]:
    """Price one product line.

    Units up to ``preferential_after_qty`` are billed at ``unit_price``.
    Extra units are billed at ``preferential_unit_price``.

    Brief example: unit 10, minimum 5, preferential 8 after 10 units.
    Qty 15 -> 10 * 10 + 5 * 8 = 140. Qty 2 -> conflict (below minimum).
    """
    if quantity < 1:
        return money(0), "Quantity must be at least 1."
    if quantity < min_order_qty:
        return money(0), (
            f"Minimum order for this item is {min_order_qty}. You requested {quantity}."
        )

    regular = money(unit_price)
    full_qty = quantity
    pref_qty = 0
    pref_price = money(0)

    if (
        preferential_after_qty is not None
        and preferential_unit_price is not None
        and preferential_after_qty >= 0
    ):
        pref_price = money(preferential_unit_price)
        full_qty = min(quantity, preferential_after_qty)
        pref_qty = max(0, quantity - preferential_after_qty)

    total = money(full_qty * regular + pref_qty * pref_price)
    return total, None


def shipping_total(wants_shipping: bool, flat_cost: Decimal | int | float | str) -> Money:
    return money(flat_cost) if wants_shipping else money(0)
