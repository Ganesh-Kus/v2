import React from 'react';
import { IndicatorConfig, StrategyParams, SymbolInfo, Timeframe } from '../types';
import { ProviderMode, apiService } from '../services';
import {
  Search,
  Sliders,
  Play,
  FileUp,
  Settings,
  CandlestickChart,
  LineChart,
  AreaChart,
  Zap,
  TrendingUp,
  Activity,
  Maximize2,
  RefreshCw,
  Server,
} from 'lucide-react';

interface Props {
  symbolInfo: SymbolInfo;
  timeframe: Timeframe;
  onChangeTimeframe: (tf: Timeframe) => void;
  chartType: 'CANDLES' | 'LINE' | 'AREA';
  onChangeChartType: (ct: 'CANDLES' | 'LINE' | 'AREA') => void;
  indicatorConfig: IndicatorConfig;
  strategyParams: StrategyParams;
  onChangeStrategyParams: (sp: StrategyParams) => void;
  onOpenSymbolSearch: () => void;
  onOpenIndicatorsModal: () => void;
  onOpenStrategyModal: () => void;
  onOpenCsvModal: () => void;
  onRunBacktest: () => void;
  isBacktesting: boolean;
  onResetZoom: () => void;
  providerMode?: ProviderMode;
  onChangeProviderMode?: (mode: ProviderMode) => void;
}

export const TopBar: React.FC<Props> = ({
  symbolInfo,
  timeframe,
  onChangeTimeframe,
  chartType,
  onChangeChartType,
  indicatorConfig,
  strategyParams,
  onChangeStrategyParams,
  onOpenSymbolSearch,
  onOpenIndicatorsModal,
  onOpenStrategyModal,
  onOpenCsvModal,
  onRunBacktest,
  isBacktesting,
  onResetZoom,
  providerMode,
  onChangeProviderMode,
}) => {
  const timeframes: Timeframe[] = ['1m', '3m', '5m', '15m', '1h', '1D'];

  const activeIndicatorCount = [
    indicatorConfig.alma.enabled,
    indicatorConfig.utBot.enabled,
    indicatorConfig.gainzAlgo.enabled,
    indicatorConfig.supertrend.enabled,
    indicatorConfig.ema.enabled,
    indicatorConfig.rsi.enabled,
    indicatorConfig.macd.enabled,
  ].filter(Boolean).length;

  return (
    <header className="h-12 bg-[#131722] border-b border-[#2a2e39] text-gray-200 px-3 flex items-center justify-between gap-2 select-none z-20 shrink-0 overflow-x-auto scrollbar-none">
      {/* Left: Symbol Selector & Timeframe */}
      <div className="flex items-center gap-2 shrink-0">
        {/* Symbol Button */}
        <button
          onClick={onOpenSymbolSearch}
          className="flex items-center gap-2 bg-[#1e222d] hover:bg-[#2a2e39] border border-[#2a2e39] px-2.5 py-1 rounded-md transition-colors text-xs font-semibold text-white"
        >
          <div className="w-5 h-5 rounded bg-blue-600/30 text-blue-400 flex items-center justify-center text-[10px] font-bold">
            {symbolInfo.exchange}
          </div>
          <span className="tracking-tight text-sm font-bold">{symbolInfo.symbol}</span>
          <span className="text-[10px] text-gray-400 font-normal hidden sm:inline">
            {symbolInfo.name}
          </span>
          <Search className="w-3.5 h-3.5 text-gray-400 ml-1" />
        </button>

        <div className="h-4 w-px bg-[#2a2e39]" />

        {/* Timeframe selector */}
        <div className="flex items-center gap-0.5 bg-[#1e222d] p-0.5 rounded-md border border-[#2a2e39] text-xs">
          {timeframes.map((tf) => (
            <button
              key={tf}
              onClick={() => onChangeTimeframe(tf)}
              className={`px-2 py-0.5 rounded font-medium transition-colors ${
                timeframe === tf
                  ? 'bg-blue-600 text-white shadow-xs font-semibold'
                  : 'text-gray-400 hover:text-white hover:bg-[#2a2e39]'
              }`}
            >
              {tf}
            </button>
          ))}
        </div>

        <div className="h-4 w-px bg-[#2a2e39]" />

        {/* Chart Style (Candles, Line, Area) */}
        <div className="flex items-center gap-0.5 bg-[#1e222d] p-0.5 rounded-md border border-[#2a2e39]">
          <button
            onClick={() => onChangeChartType('CANDLES')}
            title="Candlestick Chart"
            className={`p-1 rounded transition-colors ${
              chartType === 'CANDLES'
                ? 'bg-blue-600 text-white'
                : 'text-gray-400 hover:text-white hover:bg-[#2a2e39]'
            }`}
          >
            <CandlestickChart className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => onChangeChartType('LINE')}
            title="Line Chart"
            className={`p-1 rounded transition-colors ${
              chartType === 'LINE'
                ? 'bg-blue-600 text-white'
                : 'text-gray-400 hover:text-white hover:bg-[#2a2e39]'
            }`}
          >
            <LineChart className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => onChangeChartType('AREA')}
            title="Area Chart"
            className={`p-1 rounded transition-colors ${
              chartType === 'AREA'
                ? 'bg-blue-600 text-white'
                : 'text-gray-400 hover:text-white hover:bg-[#2a2e39]'
            }`}
          >
            <AreaChart className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Center: Indicators & Strategy Controls */}
      <div className="flex items-center gap-2 shrink-0">
        {/* Indicators Dropdown Button */}
        <button
          onClick={onOpenIndicatorsModal}
          className="flex items-center gap-1.5 bg-[#1e222d] hover:bg-[#2a2e39] border border-[#2a2e39] px-2.5 py-1 rounded-md transition-colors text-xs font-medium text-gray-200"
        >
          <Activity className="w-3.5 h-3.5 text-amber-400" />
          <span>Indicators</span>
          {activeIndicatorCount > 0 && (
            <span className="bg-amber-500 text-black text-[10px] font-bold px-1.5 py-0.2 rounded-full">
              {activeIndicatorCount}
            </span>
          )}
        </button>

        {/* Strategy Selector Quick Badge */}
        <div className="flex items-center gap-1 bg-[#1e222d] border border-[#2a2e39] px-2.5 py-1 rounded-md text-xs">
          <Zap className="w-3.5 h-3.5 text-cyan-400" />
          <span className="text-gray-400">Strategy:</span>
          <span className="font-semibold text-white">
            {strategyParams.strategyType === 'UT_BOT'
              ? 'UT Bot Follower'
              : strategyParams.strategyType === 'GAINZ_ALGO'
              ? 'GainzAlgo Breakout'
              : strategyParams.strategyType === 'ALMA_CROSS'
              ? 'ALMA Cross'
              : strategyParams.strategyType === 'SUPERTREND'
              ? 'Supertrend'
              : 'EMA Cross'}
          </span>
          <button
            onClick={onOpenStrategyModal}
            className="ml-1 text-gray-400 hover:text-white transition-colors"
            title="Configure Strategy & Risk Rules"
          >
            <Settings className="w-3.5 h-3.5" />
          </button>
        </div>

        {/* Run Backtest Trigger */}
        <button
          onClick={onRunBacktest}
          disabled={isBacktesting}
          className="flex items-center gap-1.5 bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-3 py-1 rounded-md transition-all text-xs shadow-md shadow-emerald-950/40 active:scale-95 disabled:opacity-50"
        >
          <Play className={`w-3.5 h-3.5 fill-current ${isBacktesting ? 'animate-spin' : ''}`} />
          <span>{isBacktesting ? 'Backtesting...' : 'Run Backtest'}</span>
        </button>
      </div>

      {/* Right: Actions */}
      <div className="flex items-center gap-1.5 shrink-0">
        {/* API Provider Mode Selector */}
        <div className="flex items-center gap-1 bg-[#1e222d] border border-[#2a2e39] px-2 py-1 rounded-md text-xs">
          <Server className="w-3.5 h-3.5 text-purple-400" />
          <span className="text-gray-400 hidden xl:inline">API Provider:</span>
          <select
            value={providerMode || apiService.mode}
            onChange={(e) => onChangeProviderMode?.(e.target.value as ProviderMode)}
            className="bg-transparent text-purple-300 font-semibold focus:outline-none cursor-pointer"
            title="Swap backend provider strategy dynamically"
          >
            <option value="REST" className="bg-[#1e222d] text-white">REST API</option>
            <option value="WEBSOCKET" className="bg-[#1e222d] text-white">WebSocket Stream</option>
            <option value="MOCK" className="bg-[#1e222d] text-white">Local Mock Engine</option>
          </select>
        </div>

        <button
          onClick={onOpenCsvModal}
          title="Upload Custom CSV Historical Data"
          className="flex items-center gap-1 bg-[#1e222d] hover:bg-[#2a2e39] border border-[#2a2e39] px-2 py-1 rounded-md text-xs text-gray-300 hover:text-white transition-colors"
        >
          <FileUp className="w-3.5 h-3.5 text-blue-400" />
          <span className="hidden md:inline">CSV Data</span>
        </button>

        <button
          onClick={onResetZoom}
          title="Reset Zoom & Scale"
          className="p-1 bg-[#1e222d] hover:bg-[#2a2e39] border border-[#2a2e39] rounded-md text-gray-400 hover:text-white transition-colors"
        >
          <RefreshCw className="w-3.5 h-3.5" />
        </button>
      </div>
    </header>
  );
};
