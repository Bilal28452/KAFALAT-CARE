from dataclasses import dataclass
from math import ceil
from statistics import mean

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor

from .synthetic import calendar_flags, generate_synthetic_donations

MIN_REAL_SPAN_DAYS = 30
REAL_DATA_MAX_AGE_DAYS = 30
SYNTHETIC_HISTORY_DAYS = 730
REAL_HISTORY_DAYS = 365
FEATURE_LAG_DAYS = 7
CAMPAIGN_DROP_THRESHOLD_PERCENT = -10.0
OBSERVED_DROP_THRESHOLD_PERCENT = -10.0


@dataclass
class ForecastResult:
    mode: str
    confidence: str
    message: str
    history: pd.Series
    forecast: pd.Series
    campaign_alert: bool
    predicted_drop_alert: bool
    observed_drop_alert: bool
    observed_drop_percent: float | None
    change_percent: float | None
    model_mae: float | None
    baseline_mae: float | None
    model_validated: bool

    def to_payload(self):
        return {
            'mode': self.mode,
            'confidence': self.confidence,
            'message': self.message,
            'history': [
                {'date': date.strftime('%Y-%m-%d'), 'amount': round(float(amount), 2)}
                for date, amount in self.history.items()
            ],
            'forecast': [
                {'date': date.strftime('%Y-%m-%d'), 'amount': round(float(amount), 2)}
                for date, amount in self.forecast.items()
            ],
            'forecast_available': not self.forecast.empty,
            'campaign_alert': bool(self.campaign_alert),
            'predicted_drop_alert': bool(self.predicted_drop_alert),
            'observed_drop_alert': bool(self.observed_drop_alert),
            'observed_drop_percent': (
                round(float(self.observed_drop_percent), 1)
                if self.observed_drop_percent is not None else None
            ),
            'change_percent': (
                round(float(self.change_percent), 1)
                if self.change_percent is not None else None
            ),
            'drop_percent': (
                round(abs(float(self.change_percent)), 1)
                if self.change_percent is not None and self.change_percent < 0
                else None
            ),
            'model_mae': round(float(self.model_mae), 2) if self.model_mae is not None else None,
            'baseline_mae': (
                round(float(self.baseline_mae), 2) if self.baseline_mae is not None else None
            ),
            'model_validated': bool(self.model_validated),
        }


def _empty_history():
    return pd.Series(dtype=float, index=pd.DatetimeIndex([], name='date'), name='amount')


def _normalise_donations(donations, as_of):
    frame = donations.copy() if isinstance(donations, pd.DataFrame) else pd.DataFrame(donations)
    if frame.empty:
        return pd.Series(dtype=float, name='amount')
    if not {'date', 'amount'}.issubset(frame.columns):
        raise ValueError('Donation rows must include date and amount fields.')

    frame = frame[['date', 'amount']].copy()
    frame['date'] = pd.to_datetime(frame['date'], errors='coerce').dt.normalize()
    frame['amount'] = pd.to_numeric(frame['amount'], errors='coerce')
    frame = frame.dropna(subset=['date', 'amount'])
    frame = frame[np.isfinite(frame['amount']) & (frame['amount'] > 0)]
    frame = frame[frame['date'] <= as_of]
    if frame.empty:
        return pd.Series(dtype=float, name='amount')
    return frame.groupby('date', sort=True)['amount'].sum().astype(float)


def _daily_history(daily_totals, as_of, history_days):
    first_date = max(daily_totals.index.min(), as_of - pd.Timedelta(days=history_days - 1))
    index = pd.date_range(start=first_date, end=as_of, freq='D')
    return daily_totals.reindex(index, fill_value=0.0).astype(float).rename('amount')


def _feature_row(values, target_date):
    previous = values[-FEATURE_LAG_DAYS:]
    calendar = calendar_flags([target_date]).iloc[0].to_list()
    return [
        previous[-1],
        previous[-2],
        previous[-3],
        previous[-7],
        float(np.mean(previous)),
        *calendar,
    ]


def _new_model():
    return RandomForestRegressor(
        n_estimators=300,
        max_depth=4,
        min_samples_leaf=2,
        max_features=0.8,
        random_state=42,
        n_jobs=1,
    )


def _train_and_forecast(history, horizon):
    values = history.to_numpy(dtype=float)
    dates = pd.DatetimeIndex(history.index)
    features = []
    targets = []
    target_positions = []
    for target_position in range(FEATURE_LAG_DAYS, len(values)):
        features.append(_feature_row(values[:target_position], dates[target_position]))
        targets.append(float(values[target_position]))
        target_positions.append(target_position)

    validation_size = max(7, min(14, len(targets) // 4))
    split_at = len(targets) - validation_size
    if split_at < 12:
        raise ValueError('There is not enough daily history to train the forecast model.')

    validation_model = _new_model()
    validation_model.fit(features[:split_at], targets[:split_at])
    validation_predictions = validation_model.predict(features[split_at:])
    validation_actuals = targets[split_at:]
    baseline_predictions = [
        values[target_positions[index] - 7]
        for index in range(split_at, len(targets))
    ]
    model_mae = mean(
        abs(actual - float(prediction))
        for actual, prediction in zip(validation_actuals, validation_predictions)
    )
    baseline_mae = mean(
        abs(actual - baseline)
        for actual, baseline in zip(validation_actuals, baseline_predictions)
    )
    model_validated = model_mae <= baseline_mae

    model = _new_model()
    model.fit(features, targets)
    future_values = values.tolist()
    forecast_dates = pd.date_range(
        start=dates[-1] + pd.Timedelta(days=1),
        periods=horizon,
        freq='D',
    )
    predictions = []
    for forecast_date in forecast_dates:
        prediction = max(
            0.0,
            float(model.predict([_feature_row(future_values, forecast_date)])[0]),
        )
        predictions.append(prediction)
        future_values.append(prediction)
    return (
        pd.Series(predictions, index=forecast_dates, name='amount'),
        model_mae,
        baseline_mae,
        model_validated,
    )


def build_forecast(donations, horizon=30, as_of=None, source='auto'):
    if not isinstance(horizon, int) or isinstance(horizon, bool) or not 1 <= horizon <= 90:
        raise ValueError('Forecast horizon must be an integer between 1 and 90 days.')
    if source not in {'auto', 'demo', 'synthetic', 'real'}:
        raise ValueError('Forecast source must be auto, demo, or real.')
    as_of_date = pd.Timestamp(as_of or pd.Timestamp.today().date()).normalize()
    as_of_date = as_of_date - pd.Timedelta(days=1)

    actual_totals = _normalise_donations(donations, as_of_date)
    if actual_totals.empty:
        actual_span_days = 0
        latest_is_recent = False
    else:
        actual_span_days = (actual_totals.index.max() - actual_totals.index.min()).days
        latest_is_recent = (as_of_date - actual_totals.index.max()).days <= REAL_DATA_MAX_AGE_DAYS

    real_history_is_ready = actual_span_days >= MIN_REAL_SPAN_DAYS and latest_is_recent
    if source == 'real' or (source == 'auto' and real_history_is_ready):
        mode = 'real'
        history = (
            _daily_history(actual_totals, as_of_date, REAL_HISTORY_DAYS)
            if not actual_totals.empty else _empty_history()
        )
        if not real_history_is_ready:
            if actual_totals.empty:
                detail = 'There are no completed KafalatCare donations to chart yet.'
            elif actual_span_days < MIN_REAL_SPAN_DAYS:
                detail = (
                    f'Real donation history currently spans {actual_span_days} days; '
                    f'at least {MIN_REAL_SPAN_DAYS} days are needed before training a forecast.'
                )
            else:
                detail = 'The latest completed donation is too old for a current forecast.'
            return ForecastResult(
                mode=mode,
                confidence='insufficient',
                message=f'{detail} Real history is shown below without a forecast.',
                history=history.iloc[-30:].copy(),
                forecast=pd.Series(dtype=float, index=pd.DatetimeIndex([], name='date'), name='amount'),
                campaign_alert=False,
                predicted_drop_alert=False,
                observed_drop_alert=False,
                observed_drop_percent=None,
                change_percent=None,
                model_mae=None,
                baseline_mae=None,
                model_validated=False,
            )
    else:
        mode = 'synthetic'
        synthetic_donations = generate_synthetic_donations(
            as_of=as_of_date,
            days=SYNTHETIC_HISTORY_DAYS,
        )
        synthetic_totals = _normalise_donations(synthetic_donations, as_of_date)
        history = _daily_history(synthetic_totals, as_of_date, SYNTHETIC_HISTORY_DAYS)

    forecast, model_mae, baseline_mae, model_validated = _train_and_forecast(
        history,
        horizon,
    )
    comparison_days = min(30, len(history))
    recent_total = float(history.iloc[-comparison_days:].sum())
    forecast_total = float(forecast.sum())
    change_percent = (
        (forecast_total / recent_total - 1) * 100
        if recent_total > 0 else 0.0
    )
    predicted_drop_alert = (
        mode == 'real'
        and change_percent <= CAMPAIGN_DROP_THRESHOLD_PERCENT
    )
    observed_drop_percent = None
    observed_drop_alert = False
    if mode == 'real' and len(history) >= 60:
        previous_period_total = float(history.iloc[-60:-30].sum())
        if previous_period_total > 0:
            observed_drop_percent = (
                float(history.iloc[-30:].sum()) / previous_period_total - 1
            ) * 100
            observed_drop_alert = (
                observed_drop_percent <= OBSERVED_DROP_THRESHOLD_PERCENT
            )
    campaign_alert = (
        predicted_drop_alert and model_validated
    )

    relative_error = model_mae / max(mean(validation for validation in history.iloc[-30:]), 1.0)
    history_span_days = (history.index[-1] - history.index[0]).days + 1
    if history_span_days >= 180 and relative_error <= 0.25:
        confidence = 'high'
    elif history_span_days >= 90 and relative_error <= 0.45:
        confidence = 'medium'
    else:
        confidence = 'low'

    if mode == 'synthetic':
        message = (
            'This forecast uses synthetic demo data and is not a forecast of KafalatCare donations.'
        )
    elif not model_validated:
        message = (
            'The forecast uses completed KafalatCare donations, but its recent holdout '
            'error did not beat the same-weekday baseline. Treat it cautiously; the '
            'campaign flag is suppressed.'
        )
    elif campaign_alert:
        message = (
            f'The forecast is {abs(change_percent):.1f}% below the latest '
            '30-day donation total. Review recent records and consider a fundraising '
            'campaign; nothing is launched automatically.'
        )
    else:
        message = 'The forecast uses completed KafalatCare donations and passed its recent holdout check.'

    return ForecastResult(
        mode=mode,
        confidence=confidence,
        message=message,
        history=history.iloc[-30:].copy(),
        forecast=forecast,
        campaign_alert=campaign_alert,
        predicted_drop_alert=predicted_drop_alert,
        observed_drop_alert=observed_drop_alert,
        observed_drop_percent=observed_drop_percent,
        change_percent=change_percent,
        model_mae=model_mae,
        baseline_mae=baseline_mae,
        model_validated=model_validated,
    )
