import pandas as pd


def prepare_ohlcv(data: pd.DataFrame, ticker: str, timeframe: str,) -> pd.DataFrame:
    """
    Подготавливает исторические данные OHLCV для анализа.

    Преобразует временные метки, удаляет лишние столбцы,
    устанавливает индекс даты, сортирует данные и сохраняет
    метаданные торгового инструмента.

    Args:
        data (pd.DataFrame):
            Исходные исторические данные со столбцами
            time, open, high, low, close, Volume.
        ticker (str):
            Тикер торгового инструмента.
        timeframe (str):
            Таймфрейм исторических данных (D1, W1, MN1).

    Returns:
        pd.DataFrame:
            Подготовленные данные OHLCV:
            - Индекс date типа datetime64[ns] без временной зоны.
            - Столбцы open, high, low, close, Volume.
            - Метаданные ticker и timeframe в атрибуте attrs.

    Notes:
        - Исходный DataFrame не изменяется.
        - Временные метки преобразуются в UTC.
        - При удалении временной зоны часы UTC сохраняются.
        - Данные сортируются по возрастанию даты.
        - Отсутствие обязательных столбцов вызывает KeyError.
    """
    
    # 1. Создаём копию исходных данных
    result = data.copy()

    # 2. Преобразуем time в datetime
    result["time"] = pd.to_datetime(result["time"], utc=True)

    # 3. Оставляем только OHLCV
    columns = ["time", "open", "high", "low", "close", "Volume"]
    result = result[columns].copy()

    # 4. Устанавливаем дату в качестве индекса
    result = result.set_index("time")
    result = result.sort_index()

    # 5. Убираем временную зону, сохраняя исходные часы UTC
    result.index = result.index.tz_localize(None)
    result.index.name = "date"

    # 6. Записываем метаданные
    result.attrs = {
        "ticker": ticker,
        "timeframe": timeframe,
    }

    return result


def get_ohlcv_info(data: pd.DataFrame) -> pd.Series:
    """Возвращает информацию об исторических данных OHLCV."""

    ticker = data.attrs.get("ticker", "Не указан")
    timeframe = data.attrs.get("timeframe", "Не указан")

    if data.empty:
        raise ValueError("Исторические данные отсутствуют")

    return pd.Series({
        "Инструмент": ticker,
        "Таймфрейм": timeframe,
        "Начальная дата": data.index.min().strftime("%d.%m.%Y"),
        "Конечная дата": data.index.max().strftime("%d.%m.%Y"),
        "Количество свечей": len(data),
    })


def resample_ohlcv(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Преобразование OHLCV в заданный таймфрейм."""

    rules = {
        "D1": None,
        "W1": "W-FRI",
        "W2": "2W-FRI",
        "M1": "ME",
    }

    if timeframe not in rules:
        raise ValueError(f"Неподдерживаемый таймфрейм: {timeframe}")

    aggregation = {
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "Volume": "sum",
    }

    if timeframe == "D1":
        result = df.copy()
    else:
        result = (
            df.resample(rules[timeframe])
            .agg(aggregation)
            .dropna(subset=["open", "high", "low", "close"])
        )

    # Копируем метаданные и обновляем таймфрейм
    result.attrs = df.attrs.copy()
    result.attrs["timeframe"] = timeframe

    return result
