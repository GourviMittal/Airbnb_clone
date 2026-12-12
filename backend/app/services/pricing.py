"""Price breakdown for a stay — the single source of truth for both quotes and bookings."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

SERVICE_FEE_RATE = Decimal("0.14")  # Airbnb's guest service fee (~14% of nightly subtotal)
TAX_RATE = Decimal("0.12")  # flat GST approximation applied to subtotal + cleaning fee


@dataclass(frozen=True)
class PriceQuote:
    nightly_price: int
    nights: int
    subtotal: int
    cleaning_fee: int
    service_fee: int
    taxes: int
    total: int


def _round_rupees(amount: Decimal) -> int:
    return int(amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def quote_stay(nightly_price: int, cleaning_fee: int, check_in: date, check_out: date) -> PriceQuote:
    nights = (check_out - check_in).days
    if nights <= 0:
        raise ValueError("Check-out must be after check-in")
    subtotal_dec = Decimal(nightly_price) * Decimal(nights)
    cleaning_dec = Decimal(cleaning_fee)
    service_fee = _round_rupees(subtotal_dec * SERVICE_FEE_RATE)
    taxes = _round_rupees((subtotal_dec + cleaning_dec) * TAX_RATE)
    subtotal = int(subtotal_dec)
    total = subtotal + cleaning_fee + service_fee + taxes
    return PriceQuote(
        nightly_price=nightly_price,
        nights=nights,
        subtotal=subtotal,
        cleaning_fee=cleaning_fee,
        service_fee=service_fee,
        taxes=taxes,
        total=total,
    )
