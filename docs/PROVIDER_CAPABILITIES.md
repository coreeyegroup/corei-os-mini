# Provider capabilities

Generated from `backend/src/corei_os_mini/trading/adapters.py` (`python -m corei_os_mini.trading.adapters`). Each adapter
declares what it supports; the conformance kit (`backend/tests/test_adapter_contract.py`) runs every order adapter against
a scripted transport and fails if this file is out of date. A new provider joins by adding an adapter and passing the kit.

| | `MT5_BRIDGE` | `UPSTOX` | `BINANCE` | `BYBIT` | `IBKR` | `FIX_ORDERS` | `PAPER` | `FIX_READER` |
|---|---|---|---|---|---|---|---|---|
| Orders | broker | broker | broker | broker | broker | broker | internal | none |
| Market data | yes | yes | no | no | no | no | no | yes |
| Environments | DEMO, LIVE | LIVE | DEMO, LIVE | DEMO, LIVE | DEMO, LIVE | DEMO, LIVE | PAPER | DEMO, LIVE |
| Asset classes | FX, METAL, INDEX, COMMODITY, CRYPTO, EQUITY | EQUITY, FUTURE, OPTION, INDEX | CRYPTO | CRYPTO | EQUITY, OPTION, FUTURE, FX, INDEX, COMMODITY, BOND | FX, METAL, INDEX, COMMODITY, CRYPTO, EQUITY, FUTURE, OPTION | FX, METAL, INDEX, COMMODITY, CRYPTO, EQUITY, FUTURE, OPTION | FX, METAL, INDEX, COMMODITY, CRYPTO, EQUITY |
| Order types | MARKET, LIMIT, STOP | MARKET, LIMIT, STOP | MARKET, LIMIT, STOP | MARKET, LIMIT, STOP | MARKET, LIMIT, STOP | MARKET, LIMIT, STOP | MARKET, LIMIT, STOP | – |
| Time in force | GTC | DAY, IOC | GTC, IOC | GTC, IOC | DAY, GTC, IOC | DAY, GTC, IOC | GTC | – |
| Amend at the broker | limit price, stop price, stop loss, take profit | limit price, stop price | limit price | limit price, stop price, quantity | limit price, stop price, quantity | limit price, stop price, quantity | quantity, limit price, stop price, stop loss, take profit | no |
| Partial fills | yes | yes | yes | yes | yes | yes | no | no |
| Stops attached to the order | yes | no | no | no | no | no | yes | no |
| Position model | HEDGING or NETTING (per account, read from the broker) | NETTING (exchange) | spot balances; futures one-way NETTING | NETTING (one-way) per category | NETTING (per contract) | venue (drop copy) | NETTING per book | NONE |
| Order book depth | not streamed | not streamed | not streamed | not streamed | not streamed | not streamed | not streamed | not streamed |
| Found by client ID after a lost answer | order comment (20 characters) | order tag (20 characters) | newClientOrderId (36 characters) | orderLinkId (36 characters) | cOID / order_ref | ClOrdID 11 (OrderStatusRequest H) | no | no |
| Statements | deals history up to 90 days | current IST day orders and trades | trades per order (myTrades / userTrades) | executions per order | executions of the last 7 days | execution reports; positions from the venue statement | every fill (internal) | none |
| Order rate | per connection (setting) | per connection (setting, 10 by default) | per connection (setting); venue weight limits answered as uncertain | per connection (setting); venue limits answered as uncertain | per connection (setting) | per connection (setting) | none | none |
| Exchange rate | none | 10 per exchange per second by default (SEBI retail algo framework) | none | none | none | none | none | none |
| Regulatory | – | static IP registered with the broker; X-Algo-Name header (exchange-registered algo); daily login | API key restricted to this server IP; futures amend = limit price only; spot amend = cancel and place | API key restricted to this server IP | the person signs in to their own gateway (no IBKR password in COREI); warnings confirmed only for listed message IDs | session per action with ResetSeqNumFlag; venues that need one persistent session: see the gap register | – | – |

- `MT5_BRIDGE`: MT5 brokers (forex, metals, indices, commodities, crypto and share CFDs) through the COREI terminal bridge.
- `UPSTOX`: Indian equities, futures and options (NSE, BSE, MCX) through the Upstox API.
- `BINANCE`: Binance spot and USDⓈ-M futures (crypto) through the REST API with an IP-restricted key.
- `BYBIT`: Bybit v5 unified API (crypto spot, perpetuals, futures, options).
- `IBKR`: Interactive Brokers (stocks, options, futures, forex, bonds worldwide) through the Client Portal Web API.
- `FIX_ORDERS`: FIX 4.2 / 4.4 order routing (forex prime brokers, ECNs, exchanges).
- `PAPER`: Paper book: simulated fills on live prices, every asset class.
- `FIX_READER`: FIX market-data session (read only).
