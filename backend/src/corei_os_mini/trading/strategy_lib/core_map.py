"""Strategy library: where the 12 core signal formulas sit in the numbered list, with their markets and range reading.

Why it exists: the core formulas live in trading.signal_library (their maths is pinned by calculation-graph parity
tests); the library only adds what the catalogue shows about them. Must never: change their maths or parameters.
Consumers: strategy_lib._load. Architectural position: Stage 3 metadata.
"""
CORE = {
    'EMA_TREND': {'no': 1, 'family': 'Trend', 'markets': 'FX Idx Eq Cmd Crypto', 'price_lines': ['ema_fast', 'ema_slow'],
                  'range': '−100…+100 (gap ÷ ATR)', 'reading': '> 0 uptrend (long), < 0 downtrend (short); a cross through 0 is the entry; larger |score| = stronger trend'},
    'SMA_TREND': {'no': 2, 'family': 'Trend', 'markets': 'Idx Eq FX', 'price_lines': ['sma_fast', 'sma_slow'],
                  'range': '−100…+100 (gap ÷ ATR)', 'reading': 'fast SMA above slow = bull (golden cross on 50/200), below = bear (death cross)'},
    'MACD_MOMENTUM': {'no': 3, 'family': 'Trend', 'markets': 'FX Idx Eq Crypto',
                      'range': '−100…+100 (histogram ÷ ATR)', 'reading': 'MACD above its signal line and rising = bullish momentum; below = bearish'},
    'DONCHIAN_BREAKOUT': {'no': 11, 'family': 'Breakout', 'markets': 'FX Cmd Idx Crypto', 'price_lines': ['channel_high', 'channel_low'],
                          'range': '−100…+100 (position in channel)', 'reading': 'near +100 = at the channel high (breakout long); near −100 = at the low (short)'},
    'RSI_REVERSION': {'no': 21, 'family': 'Oscillator', 'markets': 'FX Idx Eq Crypto',
                      'range': 'RSI 0…100 → score −100…+100', 'reading': 'RSI < 30 oversold (score > +40, buy in a range); > 70 overbought (sell)'},
    'RSI_MOMENTUM': {'no': 22, 'family': 'Oscillator', 'markets': 'FX Idx Crypto',
                     'range': 'RSI 0…100 → score −100…+100', 'reading': 'RSI above 50 and rising = bullish momentum; below 50 = bearish'},
    'STOCHASTIC_REVERSION': {'no': 23, 'family': 'Oscillator', 'markets': 'FX Idx',
                             'range': '%K 0…100 → score −100…+100', 'reading': '%K < 20 oversold (buy), > 80 overbought (sell)'},
    'MOMENTUM_TSTAT': {'no': 28, 'family': 'Oscillator', 'markets': 'FX Idx Crypto',
                       'range': 't unbounded → score −100…+100', 'reading': '|t| > 2 = statistically significant drift in its direction; |t| < 1 = noise'},
    'ZSCORE_REVERSION': {'no': 31, 'family': 'Mean reversion', 'markets': 'FX Idx',
                         'range': 'z unbounded → score −100…+100', 'reading': 'z < −2 cheap (buy), z > +2 rich (sell); exit near z = 0'},
    'BOLLINGER_REVERSION': {'no': 32, 'family': 'Mean reversion', 'markets': 'FX Idx Eq', 'price_lines': ['middle', 'upper', 'lower'],
                            'range': '−100…+100 (z ÷ deviations)', 'reading': 'below the lower band = buy back to the middle; above the upper band = sell'},
    'VWAP_REVERSION': {'no': 33, 'family': 'Mean reversion', 'markets': 'Idx Eq F&O', 'price_lines': ['vwap'],
                       'range': '−100…+100 (distance ÷ ATR)', 'reading': 'far below VWAP = buy back toward it; far above = sell'},
    'ADX_DIRECTION': {'no': 41, 'family': 'Volatility & regime', 'markets': 'FX Idx Cmd',
                      'range': 'ADX 0…100; score −100…+100', 'reading': 'ADX > 25 = trend in the +DI/−DI direction (score sign); ADX < 20 = no trend (score near 0)'},
}
