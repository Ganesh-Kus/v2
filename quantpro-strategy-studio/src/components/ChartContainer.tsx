import React, { useEffect, useRef, useState } from 'react';
import {
  createChart,
  IChartApi,
  ISeriesApi,
  SeriesMarker,
  Time,
  CandlestickSeries,
  LineSeries,
  AreaSeries,
  HistogramSeries,
  createSeriesMarkers,
} from 'lightweight-charts';
import { Candle, IndicatorConfig, Trade } from '../types';
import {
  calculateALMA,
  calculateEMA,
  calculateGainzAlgo,
  calculateMACD,
  calculateRSI,
  calculateSupertrend,
  calculateUTBot,
} from '../utils/technicalIndicators';
import {
  MousePointer,
  TrendingUp,
  Minus,
  Ruler,
  Trash2,
  Crosshair,
  BarChart2,
} from 'lucide-react';

interface Props {
  candles: Candle[];
  indicatorConfig: IndicatorConfig;
  chartType: 'CANDLES' | 'LINE' | 'AREA';
  trades: Trade[];
  symbolName: string;
}

export const ChartContainer: React.FC<Props> = ({
  candles,
  indicatorConfig,
  chartType,
  trades,
  symbolName,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  // Series refs
  const mainSeriesRef = useRef<ISeriesApi<any> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<any> | null>(null);

  // Indicator series refs
  const almaSeriesRef = useRef<ISeriesApi<any> | null>(null);
  const utBotStopSeriesRef = useRef<ISeriesApi<any> | null>(null);
  const gainzUpperRef = useRef<ISeriesApi<any> | null>(null);
  const gainzLowerRef = useRef<ISeriesApi<any> | null>(null);
  const gainzBasisRef = useRef<ISeriesApi<any> | null>(null);
  const supertrendRef = useRef<ISeriesApi<any> | null>(null);
  const emaFastRef = useRef<ISeriesApi<any> | null>(null);
  const emaSlowRef = useRef<ISeriesApi<any> | null>(null);

  // Drawing Tools State
  const [activeDrawingTool, setActiveDrawingTool] = useState<
    'CROSSHAIR' | 'TRENDLINE' | 'HORIZON' | 'MEASURE' | 'NONE'
  >('CROSSHAIR');

  // Tooltip & Crosshair State
  const [hoverData, setHoverData] = useState<{
    timeStr: string;
    open: number;
    high: number;
    low: number;
    close: number;
    volume: number;
    alma?: number;
    utBotStop?: number;
  } | null>(null);

  useEffect(() => {
    if (!containerRef.current || candles.length === 0) return;

    // 1. Initialize TradingView Chart Canvas
    const chart = createChart(containerRef.current, {
      width: containerRef.current.clientWidth,
      height: containerRef.current.clientHeight || 520,
      layout: {
        background: { color: '#131722' },
        textColor: '#9b9ef3',
        fontSize: 11,
        fontFamily: "'Inter', system-ui, -apple-system, sans-serif",
      },
      grid: {
        vertLines: { color: '#1e222d' },
        horzLines: { color: '#1e222d' },
      },
      crosshair: {
        mode: 1, // Magnet crosshair
        vertLine: {
          color: '#758696',
          width: 1,
          style: 3,
          labelBackgroundColor: '#2a2e39',
        },
        horzLine: {
          color: '#758696',
          width: 1,
          style: 3,
          labelBackgroundColor: '#2a2e39',
        },
      },
      rightPriceScale: {
        borderColor: '#2a2e39',
        scaleMargins: {
          top: 0.1,
          bottom: 0.25, // Leave room for volume subchart
        },
      },
      timeScale: {
        borderColor: '#2a2e39',
        timeVisible: true,
        secondsVisible: false,
      },
    });

    chartRef.current = chart;

    // 2. Add Main Series (Candles / Line / Area)
    if (chartType === 'CANDLES') {
      const candlestickSeries = chart.addSeries(CandlestickSeries, {
        upColor: '#089981',
        downColor: '#f23645',
        borderVisible: false,
        wickUpColor: '#089981',
        wickDownColor: '#f23645',
      });
      candlestickSeries.setData(
        candles.map((c) => ({
          time: c.time as Time,
          open: c.open,
          high: c.high,
          low: c.low,
          close: c.close,
        }))
      );
      mainSeriesRef.current = candlestickSeries;
    } else if (chartType === 'LINE') {
      const lineSeries = chart.addSeries(LineSeries, {
        color: '#2962FF',
        lineWidth: 2,
      });
      lineSeries.setData(
        candles.map((c) => ({
          time: c.time as Time,
          value: c.close,
        }))
      );
      mainSeriesRef.current = lineSeries;
    } else {
      const areaSeries = chart.addSeries(AreaSeries, {
        topColor: 'rgba(41, 98, 255, 0.4)',
        bottomColor: 'rgba(41, 98, 255, 0.0)',
        lineColor: '#2962FF',
        lineWidth: 2,
      });
      areaSeries.setData(
        candles.map((c) => ({
          time: c.time as Time,
          value: c.close,
        }))
      );
      mainSeriesRef.current = areaSeries;
    }

    // 3. Add Volume Histogram Series
    const volumeSeries = chart.addSeries(HistogramSeries, {
      color: '#26a69a',
      priceFormat: { type: 'volume' },
      priceScaleId: '', // Overlay on main chart
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: {
        top: 0.8, // Position volume at bottom 20%
        bottom: 0,
      },
    });
    volumeSeries.setData(
      candles.map((c) => ({
        time: c.time as Time,
        value: c.volume,
        color: c.close >= c.open ? 'rgba(8, 153, 129, 0.35)' : 'rgba(242, 54, 69, 0.35)',
      }))
    );
    volumeSeriesRef.current = volumeSeries;

    // 4. Calculate & Render Indicators
    // ALMA
    if (indicatorConfig.alma.enabled) {
      const almaData = calculateALMA(
        candles,
        indicatorConfig.alma.window,
        indicatorConfig.alma.sigma,
        indicatorConfig.alma.offset
      );
      const almaSeries = chart.addSeries(LineSeries, {
        color: indicatorConfig.alma.color || '#f59e0b',
        lineWidth: 2,
        title: 'ALMA',
      });
      almaSeries.setData(almaData.map((a) => ({ time: a.time as Time, value: a.value })));
      almaSeriesRef.current = almaSeries;
    }

    // UT Bot Trailing Stop Line
    if (indicatorConfig.utBot.enabled) {
      const utData = calculateUTBot(
        candles,
        indicatorConfig.utBot.keyValue,
        indicatorConfig.utBot.atrPeriod
      );
      const utSeries = chart.addSeries(LineSeries, {
        color: '#10b981',
        lineWidth: 1,
        lineStyle: 2, // Dashed
        title: 'UT Bot Stop',
      });
      utSeries.setData(utData.map((u) => ({ time: u.time as Time, value: u.stop })));
      utBotStopSeriesRef.current = utSeries;
    }

    // GainzAlgo Volatility Bands
    if (indicatorConfig.gainzAlgo.enabled) {
      const gData = calculateGainzAlgo(
        candles,
        indicatorConfig.gainzAlgo.period,
        indicatorConfig.gainzAlgo.multiplier
      );
      const basisSeries = chart.addSeries(LineSeries, {
        color: '#06b6d4',
        lineWidth: 1,
        title: 'Gainz Basis',
      });
      const upperSeries = chart.addSeries(LineSeries, {
        color: '#06b6d4',
        lineWidth: 1,
        lineStyle: 2,
        title: 'Gainz Upper',
      });
      const lowerSeries = chart.addSeries(LineSeries, {
        color: '#a855f7',
        lineWidth: 1,
        lineStyle: 2,
        title: 'Gainz Lower',
      });

      basisSeries.setData(gData.map((g) => ({ time: g.time as Time, value: g.basis })));
      upperSeries.setData(gData.map((g) => ({ time: g.time as Time, value: g.upper })));
      lowerSeries.setData(gData.map((g) => ({ time: g.time as Time, value: g.lower })));

      gainzBasisRef.current = basisSeries;
      gainzUpperRef.current = upperSeries;
      gainzLowerRef.current = lowerSeries;
    }

    // Supertrend
    if (indicatorConfig.supertrend.enabled) {
      const stData = calculateSupertrend(
        candles,
        indicatorConfig.supertrend.period,
        indicatorConfig.supertrend.multiplier
      );
      const stSeries = chart.addSeries(LineSeries, {
        color: '#a855f7',
        lineWidth: 2,
        title: 'Supertrend',
      });
      stSeries.setData(stData.map((s) => ({ time: s.time as Time, value: s.value })));
      supertrendRef.current = stSeries;
    }

    // EMA
    if (indicatorConfig.ema.enabled) {
      const fastEma = calculateEMA(candles, indicatorConfig.ema.fastPeriod);
      const slowEma = calculateEMA(candles, indicatorConfig.ema.slowPeriod);

      const fastSeries = chart.addSeries(LineSeries, {
        color: indicatorConfig.ema.fastColor || '#3b82f6',
        lineWidth: 1,
        title: `EMA ${indicatorConfig.ema.fastPeriod}`,
      });
      const slowSeries = chart.addSeries(LineSeries, {
        color: indicatorConfig.ema.slowColor || '#ef4444',
        lineWidth: 1,
        title: `EMA ${indicatorConfig.ema.slowPeriod}`,
      });

      fastSeries.setData(fastEma.map((f) => ({ time: f.time as Time, value: f.value })));
      slowSeries.setData(slowEma.map((s) => ({ time: s.time as Time, value: s.value })));

      emaFastRef.current = fastSeries;
      emaSlowRef.current = slowSeries;
    }

    // 5. Draw Strategy Trade Entry & Exit Markers on Chart
    if (trades && trades.length > 0 && mainSeriesRef.current) {
      const markers: SeriesMarker<Time>[] = [];

      trades.forEach((trd, idx) => {
        // Entry Marker
        markers.push({
          time: trd.entryTime as Time,
          position: trd.side === 'LONG' ? 'belowBar' : 'aboveBar',
          color: trd.side === 'LONG' ? '#089981' : '#f23645',
          shape: trd.side === 'LONG' ? 'arrowUp' : 'arrowDown',
          text: `${trd.side} #${idx + 1}`,
        });

        // Exit Marker
        markers.push({
          time: trd.exitTime as Time,
          position: trd.side === 'LONG' ? 'aboveBar' : 'belowBar',
          color: trd.netPnl >= 0 ? '#3b82f6' : '#f97316',
          shape: 'circle',
          text: `EXIT ₹${Math.round(trd.netPnl)}`,
        });
      });

      // Sort markers chronologically required by lightweight-charts
      markers.sort((a, b) => (a.time as number) - (b.time as number));
      createSeriesMarkers(mainSeriesRef.current, markers);
    }

    // 6. Crosshair Move Handler for Tooltips
    let crosshairAnimationFrame: number | null = null;
    chart.subscribeCrosshairMove((param) => {
      if (crosshairAnimationFrame) {
        cancelAnimationFrame(crosshairAnimationFrame);
      }
      crosshairAnimationFrame = requestAnimationFrame(() => {
        if (
          !containerRef.current ||
          param.point === undefined ||
          !param.time ||
          param.point.x < 0 ||
          param.point.x > containerRef.current.clientWidth ||
          param.point.y < 0 ||
          param.point.y > containerRef.current.clientHeight
        ) {
          setHoverData(null);
          return;
        }

        const timeVal = param.time as number;
        const candle = candles.find((c) => c.time === timeVal);
        if (candle) {
          const dateObj = new Date(timeVal * 1000);
          setHoverData({
            timeStr: dateObj.toLocaleString('en-IN'),
            open: candle.open,
            high: candle.high,
            low: candle.low,
            close: candle.close,
            volume: candle.volume,
          });
        }
      });
    });

    // Fit content bounds
    chart.timeScale().fitContent();

    // Resize Observer with rAF throttling
    let resizeAnimationFrame: number | null = null;
    const handleResize = () => {
      if (resizeAnimationFrame) cancelAnimationFrame(resizeAnimationFrame);
      resizeAnimationFrame = requestAnimationFrame(() => {
        if (containerRef.current && chartRef.current) {
          chartRef.current.applyOptions({
            width: containerRef.current.clientWidth,
            height: containerRef.current.clientHeight,
          });
        }
      });
    };

    const resizeObserver = new ResizeObserver(() => handleResize());
    resizeObserver.observe(containerRef.current);

    return () => {
      if (crosshairAnimationFrame) cancelAnimationFrame(crosshairAnimationFrame);
      if (resizeAnimationFrame) cancelAnimationFrame(resizeAnimationFrame);
      resizeObserver.disconnect();
      chart.remove();
    };
  }, [candles, indicatorConfig, chartType, trades]);

  return (
    <div className="relative w-full h-full bg-[#131722] overflow-hidden flex">
      {/* Left Vertical Drawing Toolbar */}
      <div className="w-10 bg-[#131722] border-r border-[#2a2e39] flex flex-col items-center py-2 gap-1.5 z-10 shrink-0 text-gray-400">
        <button
          onClick={() => setActiveDrawingTool('CROSSHAIR')}
          title="Crosshair Tool"
          className={`p-1.5 rounded hover:text-white transition-colors ${
            activeDrawingTool === 'CROSSHAIR' ? 'bg-blue-600/30 text-blue-400' : 'hover:bg-[#2a2e39]'
          }`}
        >
          <Crosshair className="w-4 h-4" />
        </button>

        <button
          onClick={() => setActiveDrawingTool('TRENDLINE')}
          title="Trend Line"
          className={`p-1.5 rounded hover:text-white transition-colors ${
            activeDrawingTool === 'TRENDLINE' ? 'bg-blue-600/30 text-blue-400' : 'hover:bg-[#2a2e39]'
          }`}
        >
          <TrendingUp className="w-4 h-4" />
        </button>

        <button
          onClick={() => setActiveDrawingTool('HORIZON')}
          title="Horizontal Level Line"
          className={`p-1.5 rounded hover:text-white transition-colors ${
            activeDrawingTool === 'HORIZON' ? 'bg-blue-600/30 text-blue-400' : 'hover:bg-[#2a2e39]'
          }`}
        >
          <Minus className="w-4 h-4" />
        </button>

        <button
          onClick={() => setActiveDrawingTool('MEASURE')}
          title="Price & Time Measurement"
          className={`p-1.5 rounded hover:text-white transition-colors ${
            activeDrawingTool === 'MEASURE' ? 'bg-blue-600/30 text-blue-400' : 'hover:bg-[#2a2e39]'
          }`}
        >
          <Ruler className="w-4 h-4" />
        </button>

        <div className="w-6 h-px bg-[#2a2e39] my-1" />

        <button
          onClick={() => setActiveDrawingTool('NONE')}
          title="Clear Active Drawing"
          className="p-1.5 rounded hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
        >
          <Trash2 className="w-4 h-4" />
        </button>
      </div>

      {/* Main Chart Canvas */}
      <div className="relative flex-1 h-full">
        {/* Top Floating Info Bar (OHLCV + Symbol Details) */}
        <div className="absolute top-2 left-3 z-10 flex items-center gap-3 bg-[#131722]/90 backdrop-blur-xs px-3 py-1.5 rounded border border-[#2a2e39] text-xs font-mono pointer-events-none shadow-lg">
          <div className="flex items-center gap-2">
            <span className="font-bold text-white text-sm">{symbolName}</span>
          </div>

          {hoverData ? (
            <div className="flex items-center gap-3 text-gray-300">
              <span>
                O: <strong className="text-gray-100">{hoverData.open.toFixed(2)}</strong>
              </span>
              <span>
                H: <strong className="text-emerald-400">{hoverData.high.toFixed(2)}</strong>
              </span>
              <span>
                L: <strong className="text-rose-400">{hoverData.low.toFixed(2)}</strong>
              </span>
              <span>
                C:{' '}
                <strong
                  className={
                    hoverData.close >= hoverData.open ? 'text-emerald-400' : 'text-rose-400'
                  }
                >
                  {hoverData.close.toFixed(2)}
                </strong>
              </span>
              <span className="hidden lg:inline text-gray-400">
                Vol: {hoverData.volume.toLocaleString('en-IN')}
              </span>
            </div>
          ) : candles.length > 0 ? (
            <div className="flex items-center gap-3 text-gray-300">
              <span>
                O: <strong className="text-gray-100">{candles[candles.length - 1].open}</strong>
              </span>
              <span>
                H: <strong className="text-emerald-400">{candles[candles.length - 1].high}</strong>
              </span>
              <span>
                L: <strong className="text-rose-400">{candles[candles.length - 1].low}</strong>
              </span>
              <span>
                C: <strong className="text-emerald-400">{candles[candles.length - 1].close}</strong>
              </span>
            </div>
          ) : null}
        </div>

        {/* Lightweight Chart Container */}
        <div ref={containerRef} className="w-full h-full" />
      </div>
    </div>
  );
};
