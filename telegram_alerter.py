import sqlite3
import pandas as pd
import time
from datetime import datetime
import telegram
import asyncio

# --- 1. تنظیمات اصلی ---
DB_FILE = "wallex_analysis.db"
TELEGRAM_BOT_TOKEN = "7435237309:AAEAXXkce1VU8Wk-NqxX1v6VKnSMaydbErs"
TELEGRAM_CHAT_ID = -1002684336789
TELEGRAM_TOPIC_ID = 18079

# ✅ تغییر: دیکشنری را برای ذخیره اطلاعات کامل آخرین سیگنال (شامل شناسه پیام) به‌روز می‌کنیم
# کلید: نام جدول, مقدار: دیکشنری {'timestamp': ..., 'message_id': ...}
last_sent_signals = {}

# ✅ تغییر: تابع ارسال پیام حالا شناسه پیام برای ریپلای را قبول می‌کند و شیء پیام را برمی‌گرداند
async def send_telegram_message(message, reply_to_id=None):
    """
    یک پیام متنی به تاپیک مشخص شده ارسال می‌کند و در صورت نیاز به یک پیام دیگر ریپلای می‌کند.
    در صورت موفقیت، شیء پیام ارسال شده را برمی‌گرداند.
    """
    try:
        bot = telegram.Bot(token=TELEGRAM_BOT_TOKEN)
        sent_message = await bot.send_message(
            chat_id=TELEGRAM_CHAT_ID,
            text=message,
            message_thread_id=TELEGRAM_TOPIC_ID,
            parse_mode='HTML',
            reply_to_message_id=reply_to_id  # شناسه پیام برای ریپلای
        )
        print("✅ پیام با موفقیت به تلگرام ارسال شد.")
        return sent_message  # شیء کامل پیام را برمی‌گردانیم
    except Exception as e:
        print(f"❌ خطا در ارسال پیام به تلگرام: {e}")
        return None

async def check_database_for_signals():
    """
    آخرین کندل دیتابیس را بررسی کرده و در صورت وجود سیگنال جدید،
    با ریپلای روی پیام قبلی، آن را ارسال می‌کند.
    """
    print(f"[{datetime.now().strftime('%H:%M:%S')}] در حال بررسی آخرین کندل برای سیگنال‌های جدید...")
    try:
        with sqlite3.connect(DB_FILE) as conn:
            # ... (بقیه کد این تابع بدون تغییر است)
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = cursor.fetchall()

            for table_name_tuple in tables:
                table_name = table_name_tuple[0]
                df = pd.read_sql_query(
                    f"SELECT * FROM {table_name} ORDER BY timestamp DESC LIMIT 1",
                    conn
                )

                if not df.empty:
                    latest_candle = df.iloc[0]
                    if latest_candle['signal'] in ["BUY", "SELL"]:
                        signal_time = pd.to_datetime(latest_candle['timestamp'])
                        signal_key = table_name
                        
                        last_signal_info = last_sent_signals.get(signal_key)
                        
                        # بررسی اینکه آیا سیگنال جدید است یا خیر
                        if not last_signal_info or last_signal_info['timestamp'] < signal_time:
                            print(f"🔥 سیگنال جدید پیدا شد: {signal_key}")
                            
                            # ✅ تغییر: شناسه پیام قبلی را برای ریپلای استخراج می‌کنیم
                            reply_id = last_signal_info.get('message_id') if last_signal_info else None
                            
                            # ... (آماده‌سازی متن پیام بدون تغییر)
                            parts = table_name.split('_')
                            symbol, timeframe, signal_type, price = parts[0], parts[1].replace('m', ''), latest_candle['signal'], latest_candle['close']
                            icon = "🟢" if signal_type == "BUY" else "🔴"
                            message = (
                                f"<b>{icon} سیگنال جدید {icon}</b>\n\n"
                                f"<b>ارز:</b> #{symbol}\n"
                                f"<b>تایم فریم:</b> {timeframe} دقیقه\n"
                                f"<b>نوع سیگنال:</b> {signal_type}\n"
                                f"<b>قیمت:</b> <code>{price}</code>\n"
                                f"<b>زمان:</b> {signal_time.strftime('%Y-%m-%d %H:%M:%S')}"
                            )
                            
                            # ✅ تغییر: ارسال پیام با قابلیت ریپلای
                            sent_message = await send_telegram_message(message, reply_to_id=reply_id)
                            
                            # ✅ تغییر: اگر پیام با موفقیت ارسال شد، اطلاعات کامل آن را ذخیره می‌کنیم
                            if sent_message:
                                last_sent_signals[signal_key] = {
                                    'timestamp': signal_time,
                                    'message_id': sent_message.message_id
                                }
                                
    except Exception as e:
        print(f"خطا هنگام بررسی دیتابیس: {e}")

async def main():
    """حلقه اصلی برنامه برای اجرای مداوم."""
    print("🤖 ربات هشداردهنده تلگرام (نسخه ریپلای) شروع به کار کرد...")
    print("آخرین کندل دیتابیس هر ۱۵ دقیقه برای یافتن سیگنال‌های جدید بررسی می‌شود.")
    
    while True:
        await check_database_for_signals()
        
        sleep_duration_minutes = 15
        sleep_duration_seconds = sleep_duration_minutes * 60
        
        print(f"--- بررسی تمام شد. استراحت به مدت {sleep_duration_minutes} دقیقه تا اجرای بعدی ---")
        await asyncio.sleep(sleep_duration_seconds)

if __name__ == "__main__":
    asyncio.run(main())