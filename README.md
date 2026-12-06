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

## Notes

- Energinet's `DayAheadPrices` dataset is used; prices are returned in DKK/kWh after converting from DKK/MWh.
- Prices are refreshed every 15 minutes by default.
- Day-ahead prices may not yet be published for tomorrow; in that case the tomorrow endpoint can return an empty list.
- The API currently provides spot prices separately from the invoice-based all-in average. It does not claim that the invoice average is the exact marginal price for each quarter-hour.
- Persistent SQLite data is stored in `/data`.
