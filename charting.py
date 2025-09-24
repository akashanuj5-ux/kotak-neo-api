import matplotlib.pyplot as plt
import mplfinance as mpf
import pandas as pd

def plot_chart(df, signals):
    """
    Plots the chart with candles, VWAP, RSI, and buy/sell signals.

    Args:
        df (pd.DataFrame): DataFrame with OHLCV data and indicator columns (vwap, RSI_4).
        signals (list): List of tuples with (timestamp, 'buy'/'sell', price).
    """
    if df.empty:
        print("Cannot plot chart, DataFrame is empty.")
        return

    # Create scatter plot data for signals
    buy_signals = pd.Series([float('nan')] * len(df), index=df.index)
    sell_signals = pd.Series([float('nan')] * len(df), index=df.index)

    for timestamp, signal_type, price in signals:
        # Find the closest index in the DataFrame to the signal timestamp
        # This is needed because the signal time might not exactly match a candle's start time.
        closest_index = df.index[df.index.get_loc(timestamp, method='nearest')]

        if signal_type == 'buy':
            buy_signals[closest_index] = df.loc[closest_index, 'low'] * 0.98 # Plot slightly below the low
        elif signal_type == 'sell':
            sell_signals[closest_index] = df.loc[closest_index, 'high'] * 1.02 # Plot slightly above the high

    # Create addplots for indicators and signals
    ap = [
        mpf.make_addplot(df['vwap'], color='purple', width=0.7),
        mpf.make_addplot(df['RSI_4'], panel=1, color='orange', ylabel='RSI (4)'),
        mpf.make_addplot(buy_signals, type='scatter', marker='^', color='g', markersize=100),
        mpf.make_addplot(sell_signals, type='scatter', marker='v', color='r', markersize=100)
    ]

    # Plot the chart
    mpf.plot(df, type='candle', addplot=ap, volume=True, style='yahoo',
             figsize=(15, 8), title="Bank Nifty Scalping Strategy",
             panel_ratios=(3, 1),
             main_panel=0,
             volume_panel=2,
             num_panels=3
            )
    plt.show()

if __name__ == '__main__':
    # Example usage (for testing)
    data = {
        'open': [100, 102, 101, 103, 104, 103, 105, 106, 105, 107],
        'high': [103, 104, 103, 105, 106, 105, 107, 108, 107, 109],
        'low': [99, 101, 100, 102, 103, 102, 104, 105, 104, 106],
        'close': [102, 103, 102, 104, 105, 104, 106, 107, 106, 108],
        'volume': [1000, 1200, 1100, 1300, 1400, 1200, 1500, 1600, 1400, 1700]
    }
    df = pd.DataFrame(data, index=pd.to_datetime(pd.date_range('2023-01-01 09:15', periods=10, freq='1min')))
    df.index.name = 'timestamp'

    # Add dummy indicator data
    df['vwap'] = pd.Series([101.5, 102.5, 101.8, 103.2, 104.5, 103.8, 105.5, 106.5, 105.8, 107.5], index=df.index)
    df['RSI_4'] = pd.Series([50, 60, 55, 65, 70, 65, 75, 80, 75, 85], index=df.index)

    signals = [
        (df.index[2], 'buy', df['low'][2]),
        (df.index[5], 'sell', df['high'][5]),
        (df.index[8], 'buy', df['low'][8])
    ]

    plot_chart(df, signals)
