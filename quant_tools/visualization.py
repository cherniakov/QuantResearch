"""Конфигурируемый график OHLCV для JupyterLab / TradingView Lightweight Charts."""

from __future__ import annotations

from typing import Any

import pandas as pd
from lightweight_charts import JupyterChart


def plot_ohlcv(data: pd.DataFrame, config: dict[str, Any] | None = None) -> None:
    """Показать свечной график с уровнями, маркерами и индикаторами.

    ``data``: DataFrame с DatetimeIndex и столбцами open/high/low/close,
    необязательным Volume; attrs содержит ticker и timeframe.

    ``config``: необязательный словарь с ключами theme, levels, markers,
    indicators, width, height. Индикаторы передаются как pandas.Series.
    Все настройки задаются до вызова JupyterChart.load().
    """

    if not isinstance(data.index, pd.DatetimeIndex):
        raise TypeError("Ожидается DataFrame с DatetimeIndex")

    required = {"open", "high", "low", "close"}
    missing = required.difference(data.columns)
    if missing:
        raise ValueError(f"Отсутствуют колонки OHLC: {sorted(missing)}")

    if data.empty:
        print("Нет данных для построения графика")
        return

    cfg = config or {}
    theme = cfg.get("theme", "light")
    if theme not in ("light", "dark"):
        raise ValueError("theme должен быть 'light' или 'dark'")

    # Исходный DataFrame не изменяется.
    prices = data.sort_index().copy()
    if prices.index.has_duplicates:
        raise ValueError("В данных есть повторяющиеся временные метки")

    frame = prices.rename_axis("time").reset_index()
    frame = frame.rename(columns={"Volume": "volume"})
    
    # Для совместимости с версиями lightweight-charts, ожидающими datetime64[ns].
    frame["time"] = pd.to_datetime(frame["time"]).astype("datetime64[ns]")

    ticker = str(data.attrs.get("ticker", ""))
    timeframe = str(data.attrs.get("timeframe", ""))

    chart = JupyterChart(
        width=int(cfg.get("width", 800)),
        height=int(cfg.get("height", 400)),
    )

    is_light = theme == "light"
    chart.layout(
        background_color="#FFFFFF" if is_light else "#151923",
        text_color="#222222" if is_light else "#E3E6EB",
    )
    chart.grid(color="#EAEAEA" if is_light else "#2A3040")
    chart.legend(
        visible=True,
        lines=True,
        text=f"{ticker} | {timeframe}".strip(" |"),
        color="#1565C0" if is_light else "#90CAF9",
        font_size=10,
        font_family="Arial Black",
    )
    chart.set(frame)

    # Горизонтальные уровни: поддержка, сопротивление и др.
    for level in cfg.get("levels", []):
        chart.horizontal_line(
            price=float(level["price"]),
            color=level.get("color", "#00897B"),
            width=int(level.get("width", 2)),
            style=level.get("style", "dashed"),
            text=level.get("text", ""),
            text_position=level.get("text_position", "above"),
        )

    # Отметки конкретных свечей.
    markers = cfg.get("markers", [])
    if markers:
        prepared = []
        for marker in markers:
            prepared.append({
                "time": pd.Timestamp(marker["time"]).strftime("%Y-%m-%d"),
                "position": marker.get("position", "below"),
                "shape": marker.get("shape", "circle"),
                "color": marker.get("color", "#1565C0"),
                "text": marker.get("text", ""),
            })
        chart.marker_list(sorted(prepared, key=lambda x: x["time"]))

    # Произвольные ранее рассчитанные индикаторы (например, SMA/EMA).
    for indicator in cfg.get("indicators", []):
        name = indicator["name"]
        values = indicator["values"]
        if not isinstance(values, pd.Series):
            raise TypeError(f"Индикатор {name!r}: values должен быть pd.Series")
        if not isinstance(values.index, pd.DatetimeIndex):
            raise TypeError(f"Индикатор {name!r}: индекс должен быть DatetimeIndex")
        series = pd.to_numeric(values.reindex(prices.index), errors="coerce").dropna()
        if series.empty:
            continue
        line_frame = pd.DataFrame({
            "time": pd.DatetimeIndex(series.index).astype("datetime64[ns]"),
            name: series.to_numpy(),
        })
        line = chart.create_line(
            name=name,
            color=indicator.get("color", "#E65100"),
            width=int(indicator.get("width", 2)),
            price_line=False,
            price_label=False,
        )
        line.set(line_frame)

    chart.load()
