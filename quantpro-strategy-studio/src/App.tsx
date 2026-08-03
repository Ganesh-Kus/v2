import React, { useEffect, useState, useCallback } from 'react';
import {
  Candle,
  IndicatorConfig,
  OrderBook,
  StrategyParams,
  SymbolInfo,
  Timeframe,
  WatchlistItem,
  BacktestResult,
} from './types';
import {
  INDIAN_SYMBOLS,
  generateInitialWatchlist,
  generateOrderBook,
} from './utils/mockMarketData';
import { runBacktest } from './utils/backtestEngine';
import { apiService, ProviderMode } from './services';
import { TopBar } from './components/TopBar';
import { ChartContainer } from './components/ChartContainer';
import { RightSidebar } from './components/RightSidebar';
import { StrategyPerformancePanel } from './components/StrategyPerformancePanel';
import { SymbolSearchModal } from './components/modals/SymbolSearchModal';
import { IndicatorsModal } from './components/modals/IndicatorsModal';
import { StrategyConfigModal } from './components/modals/StrategyConfigModal';
import { CsvUploadModal } from './components/modals/CsvUploadModal';

export default function App() {
  // 1. Symbol & Market State
  const [symbolInfo, setSymbolInfo] = useState<SymbolInfo>(INDIAN_SYMBOLS[0]);
  const [timeframe, setTimeframe] = useState<Timeframe>('5m');
  const [chartType, setChartType] = useState<'CANDLES' | 'LINE' | 'AREA'>('CANDLES');
  const [candles, setCandles] = useState<Candle[]>([]);

  // 2. Watchlist & Orderbook State
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>(generateInitialWatchlist());
  const [orderBook, setOrderBook] = useState<OrderBook>(
    generateOrderBook(symbolInfo.basePrice, symbolInfo.tickSize)
  );

  // 3. Technical Indicator Overlays Configuration
  const [indicatorConfig, setIndicatorConfig] = useState<IndicatorConfig>({
    alma: {
      enabled: true,
      window: 9,
      sigma: 6,
      offset: 0.85,
      color: '#f59e0b',
    },
    utBot: {
      enabled: true,
      keyValue: 2.0,
      atrPeriod: 10,
      colorBuy: '#089981',
      colorSell: '#f23645',
    },
    gainzAlgo: {
      enabled: false,
      period: 20,
      multiplier: 1.5,
      sensitivity: 1.0,
      bandColor: '#06b6d4',
    },
    supertrend: {
      enabled: false,
      period: 10,
      multiplier: 3.0,
    },
    ema: {
      enabled: false,
      fastPeriod: 9,
      slowPeriod: 21,
      fastColor: '#3b82f6',
      slowColor: '#ef4444',
    },
    rsi: {
      enabled: false,
      period: 14,
      overbought: 70,
      oversold: 30,
    },
    macd: {
      enabled: false,
      fastPeriod: 12,
      slowPeriod: 26,
      signalPeriod: 9,
    },
    volume: {
      enabled: true,
    },
  });

  // 4. Strategy Parameters State
  const [strategyParams, setStrategyParams] = useState<StrategyParams>({
    strategyType: 'UT_BOT',
    initialCapital: 1000000, // ₹10,000,000 (10 Lakhs)
    tradeMode: 'LOTS',
    tradeSize: 2, // 2 Lots
    direction: 'BOTH',
    stopLossType: 'PERCENT',
    stopLossValue: 1.5, // 1.5% Stop Loss
    takeProfitType: 'PERCENT',
    takeProfitValue: 3.0, // 3.0% Take Profit
    trailingStop: true,
    trailingStopPct: 1.0,
    commissionPerLot: 40, // ₹40 flat roundtrip
    slippagePoints: 0.5,
    indicatorParams: {
      utBotKeyValue: 2.0,
      utBotAtrPeriod: 10,
      almaWindow: 9,
      almaSigma: 6,
      gainzPeriod: 20,
      gainzMultiplier: 1.5,
    },
  });

  // 5. Backtest Results State
  const [backtestResult, setBacktestResult] = useState<BacktestResult>(() =>
    runBacktest([], strategyParams, symbolInfo)
  );
  const [isBacktesting, setIsBacktesting] = useState(false);

  // 6. Modals & Provider Mode State
  const [providerMode, setProviderMode] = useState<ProviderMode>(apiService.mode);
  const [isSymbolSearchOpen, setIsSymbolSearchOpen] = useState(false);
  const [isIndicatorsOpen, setIsIndicatorsOpen] = useState(false);
  const [isStrategyConfigOpen, setIsStrategyConfigOpen] = useState(false);
  const [isCsvUploadOpen, setIsCsvUploadOpen] = useState(false);

  // Load Historical Candles on Symbol or Timeframe change
  const loadMarketData = useCallback(async () => {
    setIsBacktesting(true);
    try {
      const data = await apiService.marketData.getMarketData(symbolInfo.symbol, timeframe, 350);
      setCandles(data.candles);
      const bt = await apiService.backtest.runBacktest(data.candles, strategyParams, symbolInfo);
      setBacktestResult(bt);
    } catch (err) {
      console.error('[App] Failed to load market data or run backtest via API:', err);
    } finally {
      setIsBacktesting(false);
    }
  }, [symbolInfo, timeframe, strategyParams]);

  const handleProviderModeChange = useCallback((mode: ProviderMode) => {
    apiService.setMode(mode);
    setProviderMode(mode);
    loadMarketData();
  }, [loadMarketData]);

  useEffect(() => {
    loadMarketData();
  }, [symbolInfo, timeframe]);

  // Run Backtest Trigger via API Service
  const handleExecuteBacktest = useCallback(async () => {
    setIsBacktesting(true);
    try {
      const result = await apiService.backtest.runBacktest(candles, strategyParams, symbolInfo);
      setBacktestResult(result);
    } catch (err) {
      console.error('[App] Failed to execute backtest via API service:', err);
    } finally {
      setIsBacktesting(false);
    }
  }, [candles, strategyParams, symbolInfo]);

  // Real-time tick simulation for Watchlist & OrderBook via API Service Protocol
  useEffect(() => {
    const interval = setInterval(async () => {
      setWatchlist((prev) =>
        prev.map((item) => {
          const delta = (Math.random() - 0.49) * (item.ltp * 0.001);
          const newLtp = parseFloat((item.ltp + delta).toFixed(2));
          const newChg = parseFloat((newLtp - item.ltp).toFixed(2));
          const newPChg = parseFloat(((newChg / item.ltp) * 100).toFixed(2));
          return {
            ...item,
            ltp: newLtp,
            pChange: newPChg,
          };
        })
      );

      try {
        const ob = await apiService.marketData.getOrderBook(symbolInfo.symbol);
        setOrderBook(ob);
      } catch {
        // Ignored
      }
    }, 3000);

    return () => clearInterval(interval);
  }, [symbolInfo]);

  // Handle Custom CSV Candles
  const handleUploadCsv = async (customCandles: Candle[], customSymbolName: string) => {
    const customSymInfo: SymbolInfo = {
      symbol: customSymbolName,
      name: `Custom CSV ${customSymbolName}`,
      type: 'INDEX_FUT',
      exchange: 'NSE',
      tickSize: 0.05,
      lotSize: 25,
      basePrice: customCandles[0]?.close || 1000,
      sector: 'Custom',
    };

    setSymbolInfo(customSymInfo);
    setCandles(customCandles);
    const bt = await apiService.backtest.runBacktest(customCandles, strategyParams, customSymInfo);
    setBacktestResult(bt);
  };

  return (
    <div className="flex flex-col h-screen w-screen bg-[#131722] text-gray-100 overflow-hidden font-sans select-none">
      {/* 1. Top Bar */}
      <TopBar
        symbolInfo={symbolInfo}
        timeframe={timeframe}
        onChangeTimeframe={(tf) => setTimeframe(tf)}
        chartType={chartType}
        onChangeChartType={(ct) => setChartType(ct)}
        indicatorConfig={indicatorConfig}
        strategyParams={strategyParams}
        onChangeStrategyParams={(sp) => setStrategyParams(sp)}
        onOpenSymbolSearch={() => setIsSymbolSearchOpen(true)}
        onOpenIndicatorsModal={() => setIsIndicatorsOpen(true)}
        onOpenStrategyModal={() => setIsStrategyConfigOpen(true)}
        onOpenCsvModal={() => setIsCsvUploadOpen(true)}
        onRunBacktest={handleExecuteBacktest}
        isBacktesting={isBacktesting}
        onResetZoom={loadMarketData}
        providerMode={providerMode}
        onChangeProviderMode={handleProviderModeChange}
      />

      {/* 2. Main Workspace (Chart Canvas + Right Sidebar) */}
      <div className="flex-1 flex overflow-hidden relative">
        {/* Chart View Area */}
        <main className="flex-1 h-full relative overflow-hidden bg-[#131722]">
          <ChartContainer
            candles={candles}
            indicatorConfig={indicatorConfig}
            chartType={chartType}
            trades={backtestResult.trades}
            symbolName={symbolInfo.symbol}
          />
        </main>

        {/* Right Sidebar */}
        <RightSidebar
          watchlist={watchlist}
          onSelectWatchlistSymbol={(sym) => {
            const found = INDIAN_SYMBOLS.find((s) => s.symbol === sym);
            if (found) setSymbolInfo(found);
          }}
          currentSymbol={symbolInfo.symbol}
          orderBook={orderBook}
          strategyParams={strategyParams}
          onChangeStrategyParams={(sp) => setStrategyParams(sp)}
          onRunBacktest={handleExecuteBacktest}
          recentTrades={backtestResult.trades}
        />
      </div>

      {/* 3. Bottom Strategy Performance Panel */}
      <StrategyPerformancePanel
        backtestResult={backtestResult}
        strategyParams={strategyParams}
        symbolInfo={symbolInfo}
        onOpenConfigModal={() => setIsStrategyConfigOpen(true)}
      />

      {/* Modals */}
      <SymbolSearchModal
        isOpen={isSymbolSearchOpen}
        onClose={() => setIsSymbolSearchOpen(false)}
        onSelectSymbol={(s) => setSymbolInfo(s)}
        currentSymbol={symbolInfo.symbol}
      />

      <IndicatorsModal
        isOpen={isIndicatorsOpen}
        onClose={() => setIsIndicatorsOpen(false)}
        config={indicatorConfig}
        onChangeConfig={(cfg) => setIndicatorConfig(cfg)}
      />

      <StrategyConfigModal
        isOpen={isStrategyConfigOpen}
        onClose={() => setIsStrategyConfigOpen(false)}
        params={strategyParams}
        onChangeParams={(sp) => setStrategyParams(sp)}
        symbolInfo={symbolInfo}
        onRunBacktest={handleExecuteBacktest}
      />

      <CsvUploadModal
        isOpen={isCsvUploadOpen}
        onClose={() => setIsCsvUploadOpen(false)}
        onUploadCsvCandles={handleUploadCsv}
      />
    </div>
  );
}
