"""Generate 1 month of dummy historical stock data."""
import sqlite3
import random
from datetime import datetime, timedelta
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "stocks.db")

# Realistic base prices and volatility for each stock
STOCKS = {
    "AAPL": {"name": "Apple", "base_price": 185.0, "volatility": 0.02},
    "MSFT": {"name": "Microsoft", "base_price": 420.0, "volatility": 0.018},
    "GOOGL": {"name": "Alphabet (Google)", "base_price": 175.0, "volatility": 0.022},
    "AMZN": {"name": "Amazon", "base_price": 195.0, "volatility": 0.025},
    "META": {"name": "Meta", "base_price": 550.0, "volatility": 0.028},
    "NVDA": {"name": "Nvidia", "base_price": 140.0, "volatility": 0.035},
    "TSLA": {"name": "Tesla", "base_price": 250.0, "volatility": 0.04},
    "TSM": {"name": "TSMC", "base_price": 175.0, "volatility": 0.023},
}

def generate_price_series(base_price, volatility, num_points):
    """Generate a realistic price series using random walk with drift."""
    prices = [base_price]
    for _ in range(num_points - 1):
        # Random daily change with slight upward drift
        change_pct = random.gauss(0.0001, volatility)
        new_price = prices[-1] * (1 + change_pct)
        prices.append(round(new_price, 2))
    return prices

def seed_database():
    """Seed the database with 1 month of historical data."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Clear existing data
    cursor.execute("DELETE FROM stock_history")

    # Generate data for the past month
    # Data every 3 minutes during market hours (9:30 AM - 4:00 PM ET, ~130 points per day)
    # For simplicity, we'll generate data every 3 minutes for 30 days (24/7)
    # That's about 14,400 points per stock

    end_time = datetime.utcnow()
    start_time = end_time - timedelta(days=30)

    # Generate timestamps every 3 minutes
    timestamps = []
    current = start_time
    while current <= end_time:
        timestamps.append(current)
        current += timedelta(minutes=3)

    num_points = len(timestamps)
    print(f"Generating {num_points} data points per stock over 30 days...")

    total_records = 0
    for symbol, info in STOCKS.items():
        print(f"  Generating data for {symbol}...")
        prices = generate_price_series(info["base_price"], info["volatility"], num_points)

        records = []
        for i, (timestamp, price) in enumerate(zip(timestamps, prices)):
            # Calculate change from "previous close" (previous day's last price)
            if i > 0:
                prev_price = prices[i - 1]
                change = round(price - prev_price, 2)
                change_pct = round((change / prev_price) * 100, 2)
            else:
                change = 0
                change_pct = 0

            records.append((
                symbol,
                info["name"],
                price,
                change,
                change_pct,
                "N/A",
                timestamp.strftime("%Y-%m-%d %H:%M:%S")
            ))

        cursor.executemany("""
            INSERT INTO stock_history (symbol, name, price, change, change_pct, volume, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, records)
        total_records += len(records)

    conn.commit()
    conn.close()

    print(f"\nDone! Inserted {total_records:,} total records.")
    print(f"  - {num_points:,} records per stock")
    print(f"  - {len(STOCKS)} stocks")
    print(f"  - Date range: {start_time.strftime('%Y-%m-%d %H:%M')} to {end_time.strftime('%Y-%m-%d %H:%M')}")

if __name__ == "__main__":
    seed_database()
