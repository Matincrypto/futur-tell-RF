import requests
import pandas as pd
import sqlite3
import time
from datetime import datetime, timedelta

# --- 1. تنظیمات اصلی ---
# !!! مهم: کلید API خود را در اینجا قرار دهید
API_KEY = "YOUR_API_KEY_HERE" 
SYMBOLS_TO_ANALYZE = ["BTCUSDT", "ETHUSDT", "TRXUSDT"]
RESOLUTIONS_TO_ANALYZE = [15, 60] 
CANDLE_COUNT = 300 

# تنظیمات اندیکاتور Range Filter
RF_SETTINGS = {
    'f_type': "Type 1",
    'mov_src': "Close",
    'rng_qty': 2.618,
    'rng_scale': "Average Change",
    'rng_per': 14,
    'smooth_range': True,
    'smooth_per': 27,
    'av_vals': True,
    'av_samples': 2
}

DB_FILE = "wallex_analysis.db"

def fetch_wallex_data(symbol, resolution, start_ts, end_ts, api_key):
    """داده‌های کندل را از API والکس دریافت می‌کند."""
    url = "https://api.wallex.ir/v1/udf/history"
    headers = {'x-api-key': api_key}
    params = {
        'symbol': symbol,
        'resolution': str(resolution),
        'from': int(start_ts),
        'to': int(end_ts)
    }
    
    print(f"در حال دریافت داده‌ها برای {symbol} | تایم فریم: {resolution} دقیقه...")
    try:
        response = requests.get(url, headers=headers, params=params)
        response.raise_for_status()
        data = response.json()

        if data.get('s') != 'ok' or not data.get('t'):
            print(f"--> API برای {symbol} در تایم فریم {resolution} داده‌ای برنگرداند.")
            return None

        df = pd.DataFrame({
            'timestamp': pd.to_datetime(data['t'], unit='s'),
            'open': pd.to_numeric(data['o']),
            'high': pd.to_numeric(data['h']),
            'low': pd.to_numeric(data['l']),
            'close': pd.to_numeric(data['c']),
            'volume': pd.to_numeric(data['v'])
        })
        df.set_index('timestamp', inplace=True)
        return df

    except requests.exceptions.RequestException as e:
        print(f"--> خطا در ارتباط با API برای {symbol}: {e}")
        return None
    except Exception as e:
        print(f"--> خطای نامشخص برای {symbol}: {e}")
        return None

def calculate_range_filter(df, settings):
    """منطق اندیکاتور Range Filter را روی DataFrame پیاده‌سازی می‌کند."""
    h_val = df['high'] if settings['mov_src'] == 'Wicks' else df['close']
    l_val = df['low'] if settings['mov_src'] == 'Wicks' else df['close']
    avg_price = (h_val + l_val) / 2
    
    rng = pd.Series(0.0, index=df.index)
    if settings['rng_scale'] == "Average Change":
        ac = abs(avg_price - avg_price.shift(1)).ewm(span=settings['rng_per'], adjust=False).mean()
        rng = settings['rng_qty'] * ac
    elif settings['rng_scale'] == "ATR":
        h_minus_l = df['high'] - df['low']
        h_minus_pc = abs(df['high'] - df['close'].shift(1))
        l_minus_pc = abs(df['low'] - df['close'].shift(1))
        tr = pd.concat([h_minus_l, h_minus_pc, l_minus_pc], axis=1).max(axis=1)
        atr = tr.ewm(span=settings['rng_per'], adjust=False).mean()
        rng = settings['rng_qty'] * atr

    if settings['smooth_range']:
        rng = rng.ewm(span=settings['smooth_per'], adjust=False).mean()

    filt = pd.Series(index=df.index, dtype='float64')
    if filt.empty: return df
    filt.iloc[0] = avg_price.iloc[0]
    
    for i in range(1, len(df)):
        prev_filt = filt.iloc[i-1]
        r = rng.iloc[i]
        
        if settings['f_type'] == "Type 1":
            if h_val.iloc[i] - r > prev_filt:
                filt.iloc[i] = h_val.iloc[i] - r
            elif l_val.iloc[i] + r < prev_filt:
                filt.iloc[i] = l_val.iloc[i] + r
            else:
                filt.iloc[i] = prev_filt
        elif settings['f_type'] == "Type 2":
            new_filt = prev_filt
            if h_val.iloc[i] >= prev_filt + r:
                new_filt = prev_filt + ((h_val.iloc[i] - prev_filt) // r) * r
            elif l_val.iloc[i] <= prev_filt - r:
                new_filt = prev_filt - ((prev_filt - l_val.iloc[i]) // r) * r
            filt.iloc[i] = new_filt
            
    df['filter'] = filt
    df['high_band'] = filt + rng
    df['low_band'] = filt - rng

    df['fdir'] = pd.NA 
    df.loc[df['filter'] > df['filter'].shift(1), 'fdir'] = 1
    df.loc[df['filter'] < df['filter'].shift(1), 'fdir'] = -1
    df['fdir'] = df['fdir'].ffill()
    
    upward = (df['fdir'] == 1)
    downward = (df['fdir'] == -1)
    
    long_cond = (df['close'] > df['filter']) & upward
    short_cond = (df['close'] < df['filter']) & downward

    cond_ini = pd.Series(0, index=df.index)
    for i in range(1, len(df)):
        if long_cond.iloc[i]:
            cond_ini.iloc[i] = 1
        elif short_cond.iloc[i]:
            cond_ini.iloc[i] = -1
        else:
            cond_ini.iloc[i] = cond_ini.iloc[i-1]
    
    long_condition = long_cond & (cond_ini.shift(1) == -1)
    short_condition = short_cond & (cond_ini.shift(1) == 1)

    df['signal'] = "NO_SIGNAL"
    df.loc[long_condition, 'signal'] = "BUY"
    df.loc[short_condition, 'signal'] = "SELL"
    
    return df.drop(columns=['fdir'])

def store_in_db(df, table_name, db_file):
    """DataFrame را در یک جدول دیتابیس SQLite ذخیره می‌کند."""
    try:
        with sqlite3.connect(db_file) as conn:
            df.to_sql(table_name, conn, if_exists='replace', index=True)
        print(f"--> نتایج در جدول '{table_name}' ذخیره شد.")
    except Exception as e:
        print(f"--> خطا در ذخیره‌سازی دیتابیس: {e}")

# --- بخش اصلی برنامه با حلقه تکرار ---
if __name__ == "__main__":
    while True: # حلقه بی‌نهایت برای اجرای مداوم
        print(f"\n🚀 === شروع چرخه جدید تحلیل در ساعت: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} === 🚀")
        
        for symbol in SYMBOLS_TO_ANALYZE:
            print(f"\n{'='*20} شروع پردازش برای {symbol} {'='*20}")
            
            for resolution in RESOLUTIONS_TO_ANALYZE:
                to_timestamp = int(datetime.now().timestamp())
                from_timestamp = int((datetime.now() - timedelta(minutes=resolution * CANDLE_COUNT)).timestamp())

                ohlc_df = fetch_wallex_data(symbol, resolution, from_timestamp, to_timestamp, API_KEY)

                if ohlc_df is not None and not ohlc_df.empty:
                    analysis_df = calculate_range_filter(ohlc_df, RF_SETTINGS)
                    table_name = f"{symbol}_{resolution}m_analysis"
                    store_in_db(analysis_df, table_name, DB_FILE)
                    
                    last_signal = analysis_df['signal'].iloc[-1]
                    last_candle_time = analysis_df.index[-1]

                    if last_signal in ["BUY", "SELL"]:
                        print("\n" + "!"*10 + f" 🚨 سیگنال جدید 🚨 " + "!"*10)
                        print(f"     نماد: {symbol}")
                        print(f"     تایم فریم: {resolution} دقیقه")
                        print(f"     نوع سیگنال: {last_signal}")
                        print(f"     قیمت: {analysis_df['close'].iloc[-1]}")
                        print(f"     زمان کندل: {last_candle_time}")
                        print("!"*38 + "\n")
            
            # وقفه کوتاه بین بررسی نمادهای مختلف
            time.sleep(2)

        # منتظر ماندن برای چرخه بعدی
        sleep_duration_minutes = 15
        sleep_duration_seconds = sleep_duration_minutes * 60
        
        print(f"\n✅ چرخه تحلیل تمام شد. در حال استراحت به مدت {sleep_duration_minutes} دقیقه...")
        print(f"   اجرای بعدی در ساعت: {(datetime.now() + timedelta(seconds=sleep_duration_seconds)).strftime('%H:%M:%S')}")
        
        time.sleep(sleep_duration_seconds)