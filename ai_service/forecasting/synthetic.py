from math import pi

import numpy as np
import pandas as pd


def calendar_flags(dates):
    date_index = pd.DatetimeIndex(pd.to_datetime(dates)).normalize()
    weekday = date_index.dayofweek.to_numpy()
    day_of_year = date_index.dayofyear.to_numpy()
    month_position = date_index.month.to_numpy() - 1
    return pd.DataFrame(
        {
            'weekday_sin': np.sin(2 * pi * weekday / 7),
            'weekday_cos': np.cos(2 * pi * weekday / 7),
            'annual_sin': np.sin(2 * pi * day_of_year / 365.25),
            'annual_cos': np.cos(2 * pi * day_of_year / 365.25),
            'month_sin': np.sin(2 * pi * month_position / 12),
            'month_cos': np.cos(2 * pi * month_position / 12),
            'is_weekend': (weekday >= 5).astype(float),
            'is_month_start': date_index.is_month_start.astype(float),
            'is_month_end': date_index.is_month_end.astype(float),
        },
        index=date_index,
    )


def generate_synthetic_donations(as_of=None, days=730, seed=42):
    """Generate fictional donation transactions for the cold-start demo only."""
    end_date = pd.Timestamp(as_of or pd.Timestamp.today().date()).normalize()
    date_index = pd.date_range(end=end_date, periods=days, freq='D')
    flags = calendar_flags(date_index)
    rng = np.random.default_rng(seed)

    growth = np.linspace(0.85, 1.2, days)
    annual_pattern = 1 + 0.18 * flags['annual_sin'].to_numpy()
    weekday_pattern = np.where(flags['is_weekend'].to_numpy() > 0, 0.75, 1.0)
    expected_donations = np.maximum(1, 13 * growth * annual_pattern * weekday_pattern)
    daily_counts = rng.poisson(expected_donations)

    transaction_dates = np.repeat(date_index.to_numpy(), daily_counts)
    transaction_count = len(transaction_dates)
    amounts = rng.lognormal(
        mean=np.log(2400) - (0.55 ** 2 / 2),
        sigma=0.55,
        size=transaction_count,
    )
    return pd.DataFrame({
        'date': pd.to_datetime(transaction_dates),
        'amount': np.round(amounts, 2),
    })
