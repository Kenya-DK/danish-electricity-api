from datetime import datetime

from app.main import TZ, all_in_price, net_tariff


def at(hour, minute=0):
    return datetime(2026, 12, 14, hour, minute, tzinfo=TZ)


assert net_tariff(at(5, 59)) == 0.29
assert net_tariff(at(6, 0)) == 0.55
assert net_tariff(at(16, 59)) == 0.55
assert net_tariff(at(17, 0)) == 1.35
assert net_tariff(at(20, 59)) == 1.35
assert net_tariff(at(21, 0)) == 0.55

# Andel CSV 15.12.2026 17:00: spot 1.318 -> Elpris 1.96, all-in 3.66 incl VAT on tariff.
result = all_in_price(1.318, at(17))
assert abs(result["breakdown_dkk_kwh"]["energy_incl_vat"] - 1.794125) < 1e-6
assert abs(result["breakdown_dkk_kwh"]["grid_incl_vat"] - 1.6975) < 1e-6
assert abs(result["price_dkk_kwh"] - 3.491625) < 1e-6
print("all-in self-check ok")
