"""Синхронизированная панель «Три экрана Элдера» для JupyterLab.

Используется TradingView Lightweight Charts v5 (JavaScript), а не create_subchart()
Python-обёртки. Четыре свечных окна в одном iframe: M1 | W1 и W1 | D1.
Курсор и видимый временной диапазон синхронизируются между всеми четырьмя окнами.

Использование:
    from quant_tools.elder_panel import plot_elder_screens
    plot_elder_screens(data_M1, data_W1, data_D1)

Для загрузки JS через CDN при открытии графика требуется интернет.
"""

from __future__ import annotations

from html import escape
import json
from math import isfinite
from pathlib import Path
from typing import Any, Mapping
import warnings

import pandas as pd
from IPython.display import HTML, display

# Зафиксированная версия JS API (не требует обновления Python lightweight-charts).
_LIGHTWEIGHT_CHARTS_JS = (
    "https://cdn.jsdelivr.net/npm/lightweight-charts@5.0.9/dist/"
    "lightweight-charts.standalone.production.js"
)

_STYLES = {
    "solid": 0,
    "dotted": 1,
    "dashed": 2,
    "large_dashed": 3,
    "sparse_dotted": 4,
}
_POSITIONS = {
    "above": "aboveBar",
    "below": "belowBar",
    "inside": "inBar",
    "aboveBar": "aboveBar",
    "belowBar": "belowBar",
    "inBar": "inBar",
}
_SHAPES = {
    "arrow_up": "arrowUp",
    "arrow_down": "arrowDown",
    "arrowUp": "arrowUp",
    "arrowDown": "arrowDown",
    "circle": "circle",
    "square": "square",
}


def _date_str(value: Any) -> str:
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp):
        raise ValueError("Дата не может быть NaT")
    return timestamp.strftime("%Y-%m-%d")


def _as_price_rows(frame: pd.DataFrame, timeframe: str) -> tuple[list[dict[str, Any]], pd.DataFrame]:
    if not isinstance(frame, pd.DataFrame):
        raise TypeError(f"{timeframe}: ожидался pandas.DataFrame")
    if not isinstance(frame.index, pd.DatetimeIndex):
        raise TypeError(f"{timeframe}: индекс должен быть DatetimeIndex")
    missing = {"open", "high", "low", "close"}.difference(frame.columns)
    if missing:
        raise ValueError(f"{timeframe}: отсутствуют OHLC-колонки {sorted(missing)}")
    if frame.empty:
        raise ValueError(f"{timeframe}: DataFrame пуст")

    work = frame.sort_index().copy()
    if work.index.has_duplicates:
        raise ValueError(f"{timeframe}: есть повторяющиеся временные метки")

    # Для дневных, недельных и месячных свечей Lightweight Charts принимает ISO-даты.
    # Это также предотвращает старую проблему с отображением дат как 1970 года.
    for key in ("open", "high", "low", "close"):
        work[key] = pd.to_numeric(work[key], errors="coerce")
    work = work.dropna(subset=["open", "high", "low", "close"])
    if work.empty:
        raise ValueError(f"{timeframe}: нет корректных OHLC-свечей")

    dates = [_date_str(x) for x in work.index]
    if len(set(dates)) != len(dates):
        raise ValueError(f"{timeframe}: несколько свечей попадают на одну дату")

    result: list[dict[str, Any]] = []
    for date, (_, row) in zip(dates, work.iterrows()):
        values = {key: float(row[key]) for key in ("open", "high", "low", "close")}
        if not all(isfinite(x) for x in values.values()):
            raise ValueError(f"{timeframe}: бесконечные значения OHLC ({date})")
        result.append({"time": date, **values})
    return result, work


def _screen_payload(
    frame: pd.DataFrame,
    timeframe: str,
    config: Mapping[str, Any],
) -> dict[str, Any]:
    candles, clean = _as_price_rows(frame, timeframe)
    available = {bar["time"] for bar in candles}

    levels: list[dict[str, Any]] = []
    for entry in config.get("levels", []):
        value = float(entry["price"])
        if not isfinite(value):
            raise ValueError(f"{timeframe}: некорректная цена уровня")
        style = entry.get("style", "dashed")
        if style not in _STYLES:
            raise ValueError(f"{timeframe}: неизвестный стиль линии {style!r}")
        levels.append({
            "price": value,
            "color": str(entry.get("color", "#00897B")),
            "lineWidth": int(entry.get("width", 2)),
            "lineStyle": _STYLES[style],
            "axisLabelVisible": True,
            "title": str(entry.get("text", "")),
        })

    markers: list[dict[str, Any]] = []
    for entry in config.get("markers", []):
        dt = _date_str(entry["time"])
        if dt not in available:
            warnings.warn(
                f"{timeframe}: маркер {dt} пропущен — в данных нет такой свечи",
                stacklevel=2,
            )
            continue
        position = entry.get("position", "below")
        shape = entry.get("shape", "circle")
        if position not in _POSITIONS or shape not in _SHAPES:
            raise ValueError(f"{timeframe}: неизвестная форма/позиция маркера")
        markers.append({
            "time": dt,
            "position": _POSITIONS[position],
            "shape": _SHAPES[shape],
            "color": str(entry.get("color", "#1565C0")),
            "text": str(entry.get("text", "")),
        })
    markers.sort(key=lambda x: x["time"])

    indicators: list[dict[str, Any]] = []
    for entry in config.get("indicators", []):
        values = entry["values"]
        if not isinstance(values, pd.Series):
            raise TypeError(f"{timeframe}: values у {entry['name']!r} должен быть Series")
        if not isinstance(values.index, pd.DatetimeIndex):
            raise TypeError(f"{timeframe}: индекс индикатора должен быть DatetimeIndex")
        if values.index.has_duplicates:
            raise ValueError(f"{timeframe}: повторяющиеся даты индикатора {entry['name']!r}")
        aligned = pd.to_numeric(values.reindex(clean.index), errors="coerce")
        line_data: list[dict[str, Any]] = []
        for dt, value in aligned.items():
            if pd.notna(value) and isfinite(float(value)):
                line_data.append({"time": _date_str(dt), "value": float(value)})
        if line_data:
            indicators.append({
                "name": str(entry["name"]),
                "color": str(entry.get("color", "#E65100")),
                "width": int(entry.get("width", 2)),
                "data": line_data,
            })

    return {
        "timeframe": timeframe,
        "ticker": str(frame.attrs.get("ticker", "")),
        "candles": candles,
        "levels": levels,
        "markers": markers,
        "indicators": indicators,
    }


# Не требует запуска JS в контексте JupyterLab: iframe живёт в собственном документе.
# Локальная библиотека Python lightweight_charts не используется и не модифицируется.
_TEMPLATE = r'''<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font: 13px/1.35 -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif;
           color: var(--fg); background: var(--bg); }
    body.light { --bg:#f4f6f9; --surface:#fff; --fg:#142339; --muted:#60748a; --border:#dfe6ef; }
    body.dark { --bg:#111827; --surface:#182231; --fg:#e4e9f1; --muted:#9baac0; --border:#344054; }
    /* Две пары рядом: первая строка M1 | W1, вторая W1 | D1. */
    .panel { display: grid; grid-template-columns: repeat(2, minmax(0,1fr));
             grid-template-rows: auto repeat(2,minmax(0,1fr)) auto;
             gap: 8px; padding: 10px; height: 100vh; min-height: 560px; }
    .heading, .footer { grid-column: 1 / -1; }
    /* На небольшом экране не складывать окна в столбец, а дать прокрутку. */
    @media (max-width: 760px) { .panel { min-width: 760px; } }
    .heading { display:flex; align-items:center; justify-content:space-between; gap:12px; min-height:30px; }
    .heading strong { font-size:15px; }
    .heading label { display:flex; align-items:center; gap:5px; font-size:12px; cursor:pointer; }
    .heading .tools { display:flex; align-items:center; gap:12px; }
    .heading button { font:inherit; border: 1px solid var(--border); color:var(--fg);
                      background: var(--surface); padding: 5px 9px; border-radius: 6px; cursor:pointer; }
    .screen { min-width:0; min-height:0; background:var(--surface); border:1px solid var(--border);
              border-radius:8px; overflow:hidden; display:flex; flex-direction:column; }
    .screen-head { padding:7px 10px 0; flex:0 0 auto; display:flex; align-items:center;
                   flex-wrap:wrap; gap:4px 10px; color:var(--fg); font-weight:700; }
    .screen-head small { font-size:11px; color:var(--muted); font-weight:400; }
    .screen-head .ohlc { margin-left:auto; color:var(--muted); font-size:11px;
                         font-weight:400; min-width:0; }
    .chart { flex:1 1 auto; min-height:80px; position:relative; }
    /* Резервный курсор: отображается поверх canvas даже при сбое программного crosshair. */
    .sync-cursor { position:absolute; top:0; bottom:0; left:0; width:0;
                   border-left:1px dashed #1565c0; pointer-events:none;
                   z-index:9999; display:none; }
    body.dark .sync-cursor { border-color:#90caf9; }
    .footer { display:flex; justify-content:space-between; align-items:center;
              color:var(--muted); font-size:11px; padding:0 4px; }
    a { color:inherit; }
    .error { white-space: pre-wrap; background: #fee2e2; color:#7f1d1d;
             border:1px solid #fca5a5; padding:12px; border-radius:8px; margin:10px; }
  </style>
  <script src="__SCRIPT_URL__"></script>
</head>
<body class="__THEME__">
  <div class="panel">
    <header class="heading"><strong>Три экрана Элдера · <span id="ticker"></span> · M1/W1 и W1/D1</strong>
      <div class="tools"><label><input id="sync" type="checkbox" checked> Синхронизация</label>
      <button id="fit" type="button">Весь диапазон</button></div></header>
    <!-- Первая пара: месяцы + недели -->
    <section class="screen"><div class="screen-head"><span id="label-m1">M1</span><small>Месяц · тренд</small><span id="ohlc-m1" class="ohlc"></span></div><div id="m1" class="chart"></div></section>
    <section class="screen"><div class="screen-head"><span id="label-w1-top">W1</span><small>Неделя · тренд</small><span id="ohlc-w1-top" class="ohlc"></span></div><div id="w1-top" class="chart"></div></section>
    <!-- Вторая пара: недели + дни (W1 используется повторно, с независимым масштабом). -->
    <section class="screen"><div class="screen-head"><span id="label-w1-bottom">W1</span><small>Неделя · движение</small><span id="ohlc-w1-bottom" class="ohlc"></span></div><div id="w1-bottom" class="chart"></div></section>
    <section class="screen"><div class="screen-head"><span id="label-d1">D1</span><small>День · детализация</small><span id="ohlc-d1" class="ohlc"></span></div><div id="d1" class="chart"></div></section>
    <footer class="footer"><span>Синхронизация 4 окон v4 · Курсор + диапазон по датам · Масштабирование: колесо мыши</span>
      <span>Графики: <a href="https://www.tradingview.com/" target="_blank" rel="noopener">TradingView</a> Lightweight Charts™</span></footer>
  </div>
  <script id="panel-data" type="application/json">__JSON_DATA__</script>
  <script>
    (() => {
      const payload = JSON.parse(document.getElementById('panel-data').textContent);
      const ticker = payload.screens.D1.ticker || payload.screens.W1.ticker || payload.screens.M1.ticker || 'Инструмент';
      document.getElementById('ticker').textContent = ticker;
      if (!window.LightweightCharts || !LightweightCharts.CandlestickSeries) {
        const msg = document.createElement('div');
        msg.className = 'error';
        msg.textContent = 'Не удалось загрузить TradingView Lightweight Charts. Проверьте подключение к интернету и доступность CDN.';
        document.body.prepend(msg);
        return;
      }
      const L = window.LightweightCharts;
      const light = payload.theme === 'light';
      const colors = light
        ? { bg:'#ffffff', fg:'#24334b', grid:'#e9eef5', up:'#16866e', down:'#d34d55' }
        : { bg:'#182231', fg:'#dbe3ee', grid:'#2c3849', up:'#38b89f', down:'#e66d78' };
      // Два независимых окна W1 используют один и тот же набор свечей.
      const views = [
        {id:'m1', tf:'M1'},
        {id:'w1-top', tf:'W1'},
        {id:'w1-bottom', tf:'W1'},
        {id:'d1', tf:'D1'},
      ];
      const chartObjects = [];
      const entries = [];
      const syncToggle = document.getElementById('sync');
      let updatingTimeRange = true;
      let updatingCrosshair = false;
      let releaseRangeTimer = null;
      let hoverSource = null;
      let hoverDate = null;
      let pointerSource = null;

      // Временная метка Lightweight Charts может быть ISO-строкой или BusinessDay.
      const dateKey = time => {
        if (typeof time === 'string') return time.slice(0, 10);
        if (typeof time === 'number') return new Date(time * 1000).toISOString().slice(0, 10);
        if (time && typeof time === 'object' && 'year' in time)
          return `${time.year}-${String(time.month).padStart(2, '0')}-${String(time.day).padStart(2, '0')}`;
        return null;
      };

      // Бинарный поиск нужной свечи по календарю, независимо от номера бара.
      const lowerBound = (bars, date) => {
        let lo = 0, hi = bars.length;
        while (lo < hi) {
          const mid = (lo + hi) >>> 1;
          if (bars[mid].time < date) lo = mid + 1;
          else hi = mid;
        }
        return lo;
      };
      const weekKey = date => {
        const d = new Date(date + 'T00:00:00Z');
        const offset = (d.getUTCDay() + 6) % 7; // понедельник = 0
        d.setUTCDate(d.getUTCDate() - offset);
        return d.toISOString().slice(0, 10);
      };
      const correspondingBar = (target, date) => {
        const bars = target.candles;
        if (!bars.length) return null;
        const i = lowerBound(bars, date);
        const next = i < bars.length ? bars[i] : null;
        const prev = i > 0 ? bars[i - 1] : null;
        if (target.tf === 'M1') {
          const ym = date.slice(0, 7);
          if (next && next.time.slice(0, 7) === ym) return next;
          if (prev && prev.time.slice(0, 7) === ym) return prev;
          return prev || next;
        }
        if (target.tf === 'W1') {
          const wk = weekKey(date);
          if (next && weekKey(next.time) === wk) return next;
          if (prev && weekKey(prev.time) === wk) return prev;
          return prev || next;
        }
        // На D1 отмечаем последнюю доступную свечу не позднее выбранной даты.
        if (next && next.time === date) return next;
        return prev || next;
      };

      // Два способа отображения: штатный API + DOM-оверлей.
      // Оверлей виден даже когда chart.setCrosshairPosition() не отрисует линию.
      const hideSyncCursor = entry => {
        entry.activeBar = null;
        entry.overlay.style.display = 'none';
        if (typeof entry.chart.clearCrosshairPosition === 'function') {
          entry.chart.clearCrosshairPosition();
        }
      };
      const showSyncCursor = (entry, bar) => {
        if (!bar) return;
        entry.showOhlc(bar);
        if (!entry.activeBar || entry.activeBar.time !== bar.time) {
          if (typeof entry.chart.setCrosshairPosition === 'function') {
            entry.chart.setCrosshairPosition(bar.close, bar.time, entry.series);
          }
        }
        entry.activeBar = bar;
        // В отличие от координаты курсора источника, координата целевой свечи
        // определяется по СОБСТВЕННОМУ временному масштабу W1/M1/D1.
        const scale = entry.chart.timeScale();
        const x = scale.timeToCoordinate(bar.time);
        const plotWidth = (typeof scale.width === 'function') ? scale.width() : entry.root.clientWidth;
        if (x === null || !Number.isFinite(x) || x < 0 || x >= plotWidth) {
          entry.overlay.style.display = 'none';
          return;
        }
        entry.overlay.style.left = `${Math.round(x)}px`;
        entry.overlay.style.display = 'block';
      };
      const refreshSyncCursors = () => {
        if (!syncToggle.checked || !hoverDate || !hoverSource) return;
        updatingCrosshair = true;
        try {
          for (const entry of entries) {
            if (entry === hoverSource) continue;
            const bar = correspondingBar(entry, hoverDate);
            if (bar) showSyncCursor(entry, bar);
          }
        } finally {
          updatingCrosshair = false;
        }
      };
      const clearOtherCursors = source => {
        updatingCrosshair = true;
        try {
          for (const entry of entries) {
            if (entry === source) continue;
            hideSyncCursor(entry);
            entry.showOhlc(entry.candles[entry.candles.length - 1]);
          }
        } finally {
          updatingCrosshair = false;
        }
      };

      const syncRangeFrom = source => {
        if (!syncToggle.checked || updatingTimeRange) return;
        const range = source.chart.timeScale().getVisibleRange();
        if (!range) return;
        const from = dateKey(range.from), to = dateKey(range.to);
        if (!from || !to || from >= to) return;
        updatingTimeRange = true;
        for (const target of entries) {
          if (target === source) continue;
          try {
            // Для M1 и W1 даты исходного окна часто попадают в одну свечу.
            // Расширяем окно до соседних свечей, чтобы диапазон был допустим
            // и перекрестие не пропадало при узком масштабе дневного графика.
            const bars = target.candles;
            const firstBar = correspondingBar(target, from);
            const lastBar = correspondingBar(target, to);
            let first = lowerBound(bars, firstBar.time);
            let last = lowerBound(bars, lastBar.time);
            if (first === last) {
              first = Math.max(0, first - 1);
              last = Math.min(bars.length - 1, last + 1);
            }
            if (first === last) {
              // Даже если загружена всего одна свеча, сохраняем видимый диапазон.
              target.chart.timeScale().setVisibleLogicalRange({from:first-1, to:last+1});
            } else {
              target.chart.timeScale().setVisibleRange({from:bars[first].time, to:bars[last].time});
            }
          } catch (error) {
            console.debug('Диапазон нельзя применить к', target.tf, error);
          }
        }
        clearTimeout(releaseRangeTimer);
        releaseRangeTimer = setTimeout(() => {
          updatingTimeRange = false;
          refreshSyncCursors();
        }, 80);
      };

      const syncCrosshairFrom = (source, param) => {
        // Программное изменение перекрестия тоже может вызвать событие.
        // Реагируем только на график, над которым находится мышь.
        if (!syncToggle.checked || updatingCrosshair || pointerSource !== source) return;
        updatingCrosshair = true;
        try {
          // Если до этого окно было целевым, убираем старую внешнюю линию:
          // теперь это окно управляется настоящим положением мыши.
          source.overlay.style.display = 'none';
          source.activeBar = null;
          const date = dateKey(param.time);
          hoverDate = date;
          hoverSource = date ? source : null;
          for (const target of entries) {
            if (target === source) continue;
            if (!date) {
              hideSyncCursor(target);
              target.showOhlc(target.candles[target.candles.length - 1]);
            } else {
              const bar = correspondingBar(target, date);
              if (bar) showSyncCursor(target, bar);
            }
          }
        } finally {
          updatingCrosshair = false;
        }
      };
      for (const view of views) {
        const tf = view.tf;
        const root = document.getElementById(view.id);
        const screen = payload.screens[tf];
        document.getElementById('label-' + view.id).textContent = ticker + ' | ' + tf;
        const ohlcLabel = document.getElementById('ohlc-' + view.id);
        const fmt = value => Number(value).toLocaleString('ru-RU', {maximumFractionDigits:2});
        const showOhlc = bar => { if (bar) ohlcLabel.textContent = bar.time + '  ·  O ' + fmt(bar.open) + '  H ' + fmt(bar.high) + '  L ' + fmt(bar.low) + '  C ' + fmt(bar.close); };
        showOhlc(screen.candles[screen.candles.length - 1]);
        const chart = L.createChart(root, {
          autoSize: true,
          layout: { background: { type:'solid', color: colors.bg }, textColor:colors.fg,
                    fontFamily:'Arial, sans-serif', fontSize:12 },
          grid: { vertLines: { color:colors.grid }, horzLines: { color:colors.grid } },
          localization: { locale:'ru-RU' },
          timeScale: { timeVisible:false, secondsVisible:false, rightOffset:5,
                       borderColor:colors.grid, fixLeftEdge:false },
          rightPriceScale: { borderColor:colors.grid, scaleMargins:{ top:0.1, bottom:0.1 } },
          crosshair: { mode:L.CrosshairMode.Normal },
          handleScale: true, handleScroll: true,
        });
        const candles = chart.addSeries(L.CandlestickSeries, {
          upColor: colors.up, downColor: colors.down,
          borderUpColor:colors.up, borderDownColor:colors.down,
          wickUpColor:colors.up, wickDownColor:colors.down,
          priceLineVisible:false,
        });
        candles.setData(screen.candles);
        const overlay = document.createElement('div');
        overlay.className = 'sync-cursor';
        overlay.setAttribute('aria-hidden', 'true');
        root.appendChild(overlay);
        const entry = {tf, chart, series:candles, candles:screen.candles,
                       showOhlc, root, overlay, activeBar:null};
        entries.push(entry);
        // В некоторых комбинациях JupyterLab/браузера событие crosshairMove
        // может приходить без ожидаемого pointerenter. Обрабатываем движение
        // непосредственно в контейнере; capture позволяет отработать даже при
        // остановке всплытия внутри Lightweight Charts.
        root.addEventListener('pointermove', ev => {
          pointerSource = entry;
          if (!syncToggle.checked || updatingCrosshair) return;
          const bounds = root.getBoundingClientRect();
          const x = ev.clientX - bounds.left;
          const scale = chart.timeScale();
          const plotWidth = (typeof scale.width === 'function') ? scale.width() : root.clientWidth;
          if (x < 0 || x >= plotWidth) {
            syncCrosshairFrom(entry, {time:null});
            return;
          }
          // coordinateToTime возвращает ближайшую реальную свечу для данного TF.
          let time = scale.coordinateToTime(x);
          if (time === null || time === undefined) {
            const logical = (typeof scale.coordinateToLogical === 'function')
              ? scale.coordinateToLogical(x) : null;
            const i = (logical === null || !Number.isFinite(logical)) ? -1 : Math.round(logical);
            if (i >= 0 && i < entry.candles.length) time = entry.candles[i].time;
          }
          const date = dateKey(time);
          if (date) {
            const bar = correspondingBar(entry, date);
            if (bar) showOhlc(bar);
          }
          syncCrosshairFrom(entry, {time});
        }, {capture:true, passive:true});
        root.addEventListener('pointerenter', () => { pointerSource = entry; });
        root.addEventListener('pointerleave', () => {
          if (pointerSource !== entry) return;
          pointerSource = null;
          hoverDate = null;
          hoverSource = null;
          clearOtherCursors(entry);
        });
        chart.subscribeCrosshairMove(param => {
          if (updatingCrosshair || pointerSource !== entry) return;
          const hovered = param.seriesData.get(candles) ||
            (dateKey(param.time) ? correspondingBar(entry, dateKey(param.time)) : null);
          showOhlc(hovered || screen.candles[screen.candles.length - 1]);
          syncCrosshairFrom(entry, param);
        });
        chart.timeScale().subscribeVisibleTimeRangeChange(() => {
          syncRangeFrom(entry);
          refreshSyncCursors();
        });
        for (const level of screen.levels) candles.createPriceLine(level);
        if (screen.markers.length) L.createSeriesMarkers(candles, screen.markers);
        chart.timeScale().fitContent();
        chartObjects.push(chart);
      }
      // Инициализация завершена: каждый экран показал собственный полный диапазон.
      setTimeout(() => { updatingTimeRange = false; }, 150);
      document.getElementById('fit').addEventListener('click', () => {
        updatingTimeRange = true;
        for (const chart of chartObjects) chart.timeScale().fitContent();
        clearTimeout(releaseRangeTimer);
        releaseRangeTimer = setTimeout(() => {
          updatingTimeRange = false;
          refreshSyncCursors();
        }, 80);
      });
      syncToggle.addEventListener('change', () => {
        if (!syncToggle.checked) {
          hoverSource = null;
          hoverDate = null;
          clearOtherCursors(null);
          for (const entry of entries) {
            entry.showOhlc(entry.candles[entry.candles.length - 1]);
          }
        } else {
          // При включении синхронизации берём календарный диапазон D1.
          syncRangeFrom(entries.find(entry => entry.tf === 'D1'));
        }
      });
      window.addEventListener('beforeunload', () => chartObjects.forEach(c => c.remove()));
    })();
  </script>
</body>
</html>'''


def render_elder_html(
    data_M1: pd.DataFrame,
    data_W1: pd.DataFrame,
    data_D1: pd.DataFrame,
    config: Mapping[str, Any] | None = None,
) -> str:
    """Сформировать HTML с четырьмя синхронизированными окнами (M1|W1 / W1|D1)."""
    cfg = dict(config or {})
    theme = cfg.get("theme", "light")
    if theme not in ("light", "dark"):
        raise ValueError("theme должен быть 'light' или 'dark'")
    configs = cfg.get("screens", {})
    payload = {
        "theme": theme,
        "screens": {
            "M1": _screen_payload(data_M1, "M1", configs.get("M1", {})),
            "W1": _screen_payload(data_W1, "W1", configs.get("W1", {})),
            "D1": _screen_payload(data_D1, "D1", configs.get("D1", {})),
        },
    }
    # Экранируем текст для безопасного включения в <script type=application/json>.
    data_json = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    data_json = data_json.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (_TEMPLATE
            .replace("__SCRIPT_URL__", _LIGHTWEIGHT_CHARTS_JS)
            .replace("__THEME__", theme)
            .replace("__JSON_DATA__", data_json))


def plot_elder_screens(
    data_M1: pd.DataFrame,
    data_W1: pd.DataFrame,
    data_D1: pd.DataFrame,
    config: Mapping[str, Any] | None = None,
    height: int = 700,
) -> None:
    """Показать панель 2×2 с синхронизацией четырёх графиков в JupyterLab."""
    if height < 560:
        raise ValueError("height должен быть не меньше 750 пикселей")
    html_document = render_elder_html(data_M1, data_W1, data_D1, config)
    iframe_html = (
        '<iframe title="Три экрана Элдера · пары M1-W1 и W1-D1" '
        'sandbox="allow-scripts allow-popups" '
        'referrerpolicy="no-referrer" '
        f'srcdoc="{escape(html_document, quote=True)}" '
        f'style="width:100%;height:{int(height)}px;border:0;display:block;" '
        'loading="eager"></iframe>'
    )
    display(HTML(iframe_html))


def save_elder_panel(
    output_path: str | Path,
    data_M1: pd.DataFrame,
    data_W1: pd.DataFrame,
    data_D1: pd.DataFrame,
    config: Mapping[str, Any] | None = None,
) -> Path:
    """Записать тот же HTML в файл для просмотра в отдельной вкладке браузера."""
    destination = Path(output_path)
    destination.write_text(render_elder_html(data_M1, data_W1, data_D1, config), encoding="utf-8")
    return destination
