import time
from neo_api_client import NeoAPI
import config
import pandas as pd
import pandas_ta as ta
import os
from datetime import datetime, timedelta
from charting import plot_chart

# Global variables
live_data_handler = None
strategy = None

class LiveDataHandler:
    def __init__(self):
        self.candles = {}
        self.last_cumulative_volume = {}

    def add_instrument(self, token):
        if token not in self.candles:
            self.candles[token] = pd.DataFrame(columns=['open', 'high', 'low', 'close', 'volume', 'timestamp'])
            self.candles[token].set_index('timestamp', inplace=True)
            self.last_cumulative_volume[token] = 0

    def update_with_tick(self, tick):
        token = str(tick.get('tk'))
        ltp = float(tick.get('ltp'))
        cumulative_volume = int(tick.get('v'))
        try:
            timestamp = datetime.strptime(tick.get('ltt'), '%d/%m/%Y %H:%M:%S')
        except (ValueError, TypeError):
            try:
                timestamp = datetime.fromtimestamp(int(tick.get('ltt')))
            except (ValueError, TypeError):
                return

        if token not in self.candles:
            self.add_instrument(token)

        df = self.candles[token]
        current_minute = timestamp.replace(second=0, microsecond=0)

        minute_volume = cumulative_volume - self.last_cumulative_volume.get(token, 0)
        self.last_cumulative_volume[token] = cumulative_volume

        if df.empty or df.index[-1] < current_minute:
            new_candle = pd.DataFrame({
                'open': [ltp], 'high': [ltp], 'low': [ltp], 'close': [ltp], 'volume': [minute_volume]
            }, index=[current_minute])
            new_candle.index.name = 'timestamp'
            self.candles[token] = pd.concat([df, new_candle])
            if strategy:
                strategy.run(token)
        else:
            last_candle_time = df.index[-1]
            df.loc[last_candle_time, 'high'] = max(df.loc[last_candle_time, 'high'], ltp)
            df.loc[last_candle_time, 'low'] = min(df.loc[last_candle_time, 'low'], ltp)
            df.loc[last_candle_time, 'close'] = ltp
            df.loc[last_candle_time, 'volume'] += minute_volume

        if strategy and strategy.position_open and token == strategy.option_token:
            strategy.check_exit_conditions_on_tick(ltp)


class Strategy:
    def __init__(self, live_data_handler, bank_nifty_token, option_token, option_symbol, client, quantity):
        self.live_data_handler = live_data_handler
        self.bank_nifty_token = bank_nifty_token
        self.option_token = option_token
        self.option_symbol = option_symbol
        self.client = client
        self.quantity = quantity
        self.position_open = False
        self.entry_price = 0
        self.entry_time = None
        self.stop_loss_price = 0
        self.profit_target_price = 0
        self.signals = []

    def run(self, token):
        if token == self.bank_nifty_token:
            self.calculate_indicators()
            self.check_entry_conditions()

    def calculate_indicators(self):
        df = self.live_data_handler.candles[self.bank_nifty_token]
        if len(df) < 4:
            return
        df['vwap'] = (df['close'] * df['volume']).cumsum() / df['volume'].cumsum()
        df.ta.rsi(length=4, append=True)

    def check_entry_conditions(self):
        if self.position_open:
            return
        df = self.live_data_handler.candles[self.bank_nifty_token]
        if len(df) < 4:
            return
        if not (df['close'].iloc[-1] > df['vwap'].iloc[-1] and
                df['close'].iloc[-2] > df['vwap'].iloc[-2] and
                df['close'].iloc[-3] > df['vwap'].iloc[-3]):
            return
        if not (df['RSI_4'].iloc[-2] < 50 and df['RSI_4'].iloc[-1] > 50):
            return
        is_bullish = df['close'].iloc[-1] > df['open'].iloc[-1]
        if not is_bullish:
            return
        current_body = abs(df['close'].iloc[-1] - df['open'].iloc[-1])
        previous_body = abs(df['close'].iloc[-2] - df['open'].iloc[-2])
        if not (current_body >= previous_body):
            return

        print("All entry conditions met. Placing a buy order.")
        self.place_buy_order()

    def place_buy_order(self):
        option_df = self.live_data_handler.candles[self.option_token]
        if option_df.empty:
            print("Cannot place order, option price not available.")
            return

        self.entry_price = option_df['close'].iloc[-1]
        self.stop_loss_price = self.entry_price - 3
        self.profit_target_price = self.entry_price + 5
        self.entry_time = datetime.now()

        print(f"Buying {self.quantity} of {self.option_symbol} at market price.")

        order_response = self.client.place_order(
            exchange_segment='nse_fo', product='MIS', price='0', order_type='MKT',
            quantity=str(self.quantity), validity='DAY', trading_symbol=self.option_symbol,
            transaction_type='B'
        )

        print(f"Order response: {order_response}")
        if order_response and 'data' in order_response and order_response['data'].get('nOrdNo'):
            print("Order placed successfully.")
            self.position_open = True
            signal_time = self.live_data_handler.candles[self.bank_nifty_token].index[-1]
            self.signals.append((signal_time, 'buy', self.entry_price))
        else:
            print("Failed to place order.")

    def check_exit_conditions_on_tick(self, ltp):
        if not self.position_open:
            return
        if ltp >= self.profit_target_price:
            print(f"Profit target hit at {ltp}. Selling.")
            self.close_position(ltp)
        elif ltp <= self.stop_loss_price:
            print(f"Stop loss hit at {ltp}. Selling.")
            self.close_position(ltp)
        elif datetime.now() >= self.entry_time + timedelta(minutes=5):
            print("Time-based exit. Selling.")
            self.close_position(ltp)

    def close_position(self, exit_price):
        print(f"Selling {self.quantity} of {self.option_symbol} at market price.")
        order_response = self.client.place_order(
            exchange_segment='nse_fo', product='MIS', price='0', order_type='MKT',
            quantity=str(self.quantity), validity='DAY', trading_symbol=self.option_symbol,
            transaction_type='S'
        )
        print(f"Order response: {order_response}")
        signal_time = self.live_data_handler.candles[self.bank_nifty_token].index[-1]
        self.signals.append((signal_time, 'sell', exit_price))

        self.position_open = False
        self.entry_price = 0
        self.entry_time = None
        self.stop_loss_price = 0
        self.profit_target_price = 0

def login():
    global live_data_handler
    live_data_handler = LiveDataHandler()
    client = NeoAPI(
        consumer_key=config.consumer_key,
        consumer_secret=config.consumer_secret,
        environment='uat',
        on_message=on_message, on_error=on_error,
        on_close=on_close, on_open=on_open
    )
    client.login(mobilenumber=config.mobilenumber, password=config.password)
    client.session_2fa(config.otp)
    print("Logged in successfully!")
    return client

def on_message(message):
    if live_data_handler:
        if isinstance(message, list):
            for tick in message:
                live_data_handler.update_with_tick(tick)
        elif isinstance(message, dict):
            live_data_handler.update_with_tick(message)

def on_error(error_message): print(f"Error: {error_message}")
def on_close(message): print(f"Connection closed: {message}")
def on_open(message): print(f"Connection opened: {message}")

def download_scrip_master(client):
    print("Downloading scrip master file for NFO segment...")
    try:
        scrip_list = client.scrip_master(exchange_segment='nse_fo')
        if isinstance(scrip_list, dict) and 'Error' in scrip_list:
            print(f"Error downloading scrip master: {scrip_list}")
            return False
        if isinstance(scrip_list, list) and len(scrip_list) > 0:
            df = pd.DataFrame(scrip_list)
            df.to_csv('scrip_master_nfo.csv', index=False)
            print("Scrip master file for NFO downloaded successfully.")
            return True
        else:
            print("Scrip master list is empty.")
            return False
    except Exception as e:
        print(f"Exception when calling scrip_master: {e}")
        return False

def get_bank_nifty_ltp(client):
    print("Getting Bank Nifty LTP...")
    try:
        quote = client.quotes(instrument_tokens=[{"instrument_token": "Nifty Bank", "exchange_segment": "nse_cm"}],
                              quote_type='ltp', isIndex=True)
        if quote and 'data' in quote and quote['data']:
            ltp = float(quote['data'][0]['last_traded_price'])
            print(f"Bank Nifty LTP: {ltp}")
            return ltp
        return None
    except Exception as e:
        print(f"Exception getting Bank Nifty LTP: {e}")
        return None

def find_atm_strike(ltp):
    if ltp is None: return None
    return round(ltp / 100) * 100

def find_option_instrument(strike_price, option_type='CE'):
    if strike_price is None: return None, None
    try:
        df = pd.read_csv('scrip_master_nfo.csv')
        df_banknifty = df[(df['name'] == 'BANKNIFTY') & (df['optionType'] == option_type) & (df['strike'] == strike_price)]
        df_banknifty['expiry_date'] = pd.to_datetime(df_banknifty['expiryDate'])
        df_banknifty = df_banknifty[df_banknifty['expiry_date'] >= datetime.today()]
        nearest_expiry = df_banknifty.sort_values('expiry_date').iloc[0]
        return str(nearest_expiry['instrumentToken']), nearest_expiry['tradingSymbol']
    except Exception as e:
        print(f"Error finding option instrument: {e}")
        return None, None

def get_atm_instrument_token(client):
    ltp = get_bank_nifty_ltp(client)
    atm_strike = find_atm_strike(ltp)
    return find_option_instrument(atm_strike)

if __name__ == "__main__":
    print("Trading bot starting...")
    if "your_" in config.consumer_key:
        print("Please fill in your credentials in config.py")
    else:
        client = login()
        if client:
            if not os.path.exists('scrip_master_nfo.csv'):
                download_scrip_master(client)

            option_token, option_symbol = get_atm_instrument_token(client)

            try:
                scrip_master = pd.read_csv('scrip_master_nfo.csv', low_memory=False)
                nifty_bank_scrip = scrip_master[scrip_master['name'].str.contains('NIFTY BANK', case=False, na=False)]
                bank_nifty_token = str(nifty_bank_scrip.iloc[0]['instrumentToken']) if not nifty_bank_scrip.empty else "26009"
            except Exception:
                bank_nifty_token = "26009"

            if option_token and bank_nifty_token:
                quantity = 15
                strategy = Strategy(live_data_handler, bank_nifty_token, option_token, option_symbol, client, quantity)

                print(f"Subscribing to {option_symbol} ({option_token}) and Nifty Bank ({bank_nifty_token})")
                live_data_handler.add_instrument(bank_nifty_token)
                live_data_handler.add_instrument(option_token)

                client.subscribe(instrument_tokens=[
                    {"instrument_token": option_token, "exchange_segment": "nse_fo"},
                    {"instrument_token": bank_nifty_token, "exchange_segment": "nse_cm", "isIndex": True}
                ])

                print("Listening for live data... Press Ctrl+C to stop.")
                try:
                    time.sleep(900)
                except KeyboardInterrupt:
                    print("Stopping bot...")
                finally:
                    client.un_subscribe(instrument_tokens=[
                        {"instrument_token": option_token, "exchange_segment": "nse_fo"},
                        {"instrument_token": bank_nifty_token, "exchange_segment": "nse_cm", "isIndex": True}
                    ])
                    print("Unsubscribed.")

                    bank_nifty_candles = live_data_handler.candles.get(bank_nifty_token)
                    if bank_nifty_candles is not None and not bank_nifty_candles.empty:
                        plot_chart(bank_nifty_candles, strategy.signals)
                    else:
                        print("No data collected for Bank Nifty to plot the chart.")

            else:
                print("Could not find instrument tokens.")

            client.logout()
            print("Logged out.")
