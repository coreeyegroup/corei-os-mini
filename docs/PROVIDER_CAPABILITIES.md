# Provider capabilities

Generated from `backend/src/corei_os_mini/trading/adapters.py` (`python -m corei_os_mini.trading.adapters`). Each adapter
declares what it supports; the conformance kit (`backend/tests/test_adapter_contract.py`) runs every order adapter against
a scripted transport and fails if this file is out of date. A new provider joins by adding an adapter and passing the kit.

| | `MT5_BRIDGE` | `UPSTOX` | `PAPER` | `FIX_READER` |
|---|---|---|---|---|
| Orders | broker | broker | internal | none |
| Market data | yes | yes | no | yes |
| Environments | DEMO, LIVE | LIVE | PAPER | DEMO, LIVE |
| Asset classes | FX, METAL, INDEX, COMMODITY, CRYPTO, EQUITY | EQUITY, FUTURE, OPTION, INDEX | FX, METAL, INDEX, COMMODITY, CRYPTO, EQUITY, FUTURE, OPTION | FX, METAL, INDEX, COMMODITY, CRYPTO, EQUITY |
| Order types | MARKET, LIMIT, STOP | MARKET, LIMIT, STOP | MARKET, LIMIT, STOP | – |
| Time in force | GTC | DAY, IOC | GTC | – |
| Amend at the broker | limit price, stop price, stop loss, take profit | limit price, stop price | quantity, limit price, stop price, stop loss, take profit | no |
| Partial fills | yes | yes | no | no |
| Stops attached to the order | yes | no | yes | no |
| Position model | HEDGING or NETTING (per account, read from the broker) | NETTING (exchange) | NETTING per book | NONE |
| Order book depth | not streamed | not streamed | not streamed | not streamed |
| Found by client ID after a lost answer | order comment (20 characters) | order tag (20 characters) | no | no |
| Statements | deals history up to 90 days | current IST day orders and trades | every fill (internal) | none |
| Order rate | per connection (setting) | per connection (setting, 10 by default) | none | none |
| Exchange rate | none | 10 per exchange per second by default (SEBI retail algo framework) | none | none |
| Regulatory | – | static IP registered with the broker; X-Algo-Name header (exchange-registered algo); daily login | – | – |

- `MT5_BRIDGE`: MT5 brokers (forex, metals, indices, commodities, crypto and share CFDs) through the COREI terminal bridge.
- `UPSTOX`: Indian equities, futures and options (NSE, BSE, MCX) through the Upstox API.
- `PAPER`: Paper book: simulated fills on live prices, every asset class.
- `FIX_READER`: FIX market-data session (read only).
