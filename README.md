# Danish Electricity API

A small Docker-hosted API for Danish Energinet day-ahead electricity prices and bill-based average cost estimates.

## Deploy in Coolify

1. Put this folder in a Git repository, or upload it as a Docker Compose resource.
2. In Coolify, create a Docker Compose resource from the repository.
3. Keep the persistent volume `electricity_data:/data`.
4. Expose container port `8080` through the Coolify proxy.
5. Set `PRICE_AREA=DK2` for eastern Denmark or `DK1` for western Denmark.
6. Deploy. Open `/docs` to explore the API.

No API key or cloud account is required by this service. It fetches public data from Energinet over HTTPS. The service itself exposes a local HTTP API; keep it on a trusted network or protect it with your reverse proxy if it is reachable from the internet.

## Endpoints

- `GET /health`
- `GET /api/config`
- `GET /api/prices/current?area=DK2`
- `GET /api/prices/current/all-in?area=DK2`
- `GET /api/prices/today?area=DK2`
- `GET /api/prices/tomorrow?area=DK2`
- `GET /api/prices/summary?area=DK2`
- `GET /api/prices?start=2026-12-01&end=2026-12-07&area=DK2`
- `GET /api/cost/average?energy_kwh=12.5`
- `POST /api/admin/refresh`

Swagger UI: `/docs`

## Invoice-based average price

The initial environment values are based on the supplied October 2026 Andel Energi invoice:

- Invoice total: 463.21 DKK
- Household consumption: 151 kWh
- All-in average: 463.21 / 151 = approximately 3.0676 DKK/kWh

This is an average cost allocation, not the live marginal price. It includes fixed subscriptions allocated across the household's kWh. Update `INVOICE_TOTAL_DKK`, `INVOICE_KWH`, and `INVOICE_PERIOD` when entering a new bill, then redeploy.

## All-in marginal price

`GET /api/prices/current/all-in` (also nested as `all_in` in `/api/prices/current`) returns the live marginal price:

```
(spot + supplier markup) * (1 + VAT) + (net tariff + elafgift) * (1 + VAT)
```

Defaults match Andel Energi FlexEnergi / Radius Elnet east of the Great Belt, verified against the downloadable `timepris` CSV:

- Supplier markup: 0.1173 DKK/kWh
- VAT: 25%
- Elafgift 2026-2027: 0.008 DKK/kWh
- Radius net tariff: 0.29 (00-06), 0.55 (06-17, 21-24), 1.35 (17-21), same every day

Override with `SUPPLIER_MARKUP_DKK`, `VAT_RATE`, `ELAFGIFT_DKK`, `NET_TARIFF_LOW_DKK`, `NET_TARIFF_HIGH_DKK`, `NET_TARIFF_PEAK_DKK`. Net tariff hours are hardcoded for the current Radius schedule.

## Notes

- Energinet's `DayAheadPrices` dataset is used; prices are returned in DKK/kWh after converting from DKK/MWh.
- Prices are refreshed every 15 minutes by default.
- Day-ahead prices may not yet be published for tomorrow; in that case the tomorrow endpoint can return an empty list.
- The invoice average is not the marginal price. Use `/api/prices/current/all-in` for the live marginal price; it excludes fixed subscriptions.
- Persistent SQLite data is stored in `/data`.


## Configuring the port in Coolify

Set the environment variable `PORT` in the Coolify resource (for example `PORT=8081`) and redeploy. The container listener, exposed container port, and health check all use this value. Keep the Coolify domain/service target port in sync with `PORT` (for example, target port `8081`). This is the **container port**; it does not bind a host port, so it avoids conflicts with ports already used on the server.

## Coolify environment variables

The Compose file now uses variable interpolation. Add/edit these in the Coolify
resource's **Environment Variables** section; do not edit the Compose file for
normal configuration changes.

| Variable | Example | Meaning |
|---|---|---|
| `PRICE_AREA` | `DK2` | `DK1` or `DK2` |
| `POLL_SECONDS` | `900` | Refresh interval in seconds |
| `SUPPLIER_NAME` | `Andel Energi` | Supplier label |
| `SUPPLIER_MARKUP_DKK` | `0.1173` | Supplier markup, DKK/kWh excl. VAT |
| `VAT_RATE` | `0.25` | VAT rate |
| `ELAFGIFT_DKK` | `0.008` | Electricity tax, DKK/kWh excl. VAT |
| `NET_TARIFF_LOW_DKK` | `0.29` | Net tariff 00-06 |
| `NET_TARIFF_HIGH_DKK` | `0.55` | Net tariff 06-17 and 21-24 |
| `NET_TARIFF_PEAK_DKK` | `1.35` | Net tariff 17-21 |
| `INVOICE_TOTAL_DKK` | `463.21` | Total from latest invoice |
| `INVOICE_KWH` | `151` | Household kWh on that invoice |
| `INVOICE_PERIOD` | `2026-10` | Invoice period label |
| `LOG_LEVEL` | `INFO` | Application logging level |

All variables have defaults, so the service can still start if you leave a
variable unset. After changing environment variables in Coolify, redeploy the
resource so the container receives the new values.

The Compose file uses `expose: 8080`, not a host port mapping. In Coolify,
configure the domain/ proxy target to container port `8080`. The named volume
`electricity_data` keeps the SQLite database persistent across redeployments.
