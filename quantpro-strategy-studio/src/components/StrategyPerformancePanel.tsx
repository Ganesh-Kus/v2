import React, { useState } from 'react';
import { InteractiveEquityChart } from './InteractiveEquityChart';
import { MonthlyReturnsHeatmap } from './MonthlyReturnsHeatmap';
import {
  BacktestResult,
  PerformanceMetrics,
  StrategyParams,
  SymbolInfo,
  Trade,
} from '../types';
import {
  TrendingUp,
  TrendingDown,
  BarChart2,
  ListFilter,
  Activity,
  Download,
  Maximize2,
  Minimize2,
  ChevronUp,
  ChevronDown,
  ShieldCheck,
  Calendar,
  IndianRupee,
  PieChart as PieIcon,
  Search,
} from 'lucide-react';
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  BarChart,
  Bar,
  Cell,
} from 'recharts';

interface Props {
  backtestResult: BacktestResult;
  strategyParams: StrategyParams;
  symbolInfo: SymbolInfo;
  onOpenConfigModal: () => void;
}

export const StrategyPerformancePanel: React.FC<Props> = ({
  backtestResult,
  strategyParams,
  symbolInfo,
  onOpenConfigModal,
}) => {
  const [activeTab, setActiveTab] = useState<
    'OVERVIEW' | 'PERFORMANCE' | 'TRADES' | 'DRAWDOWN' | 'ANALYSIS' | 'HEATMAP'
  >('OVERVIEW');

  const [isExpanded, setIsExpanded] = useState(false);
  const [isMinimized, setIsMinimized] = useState(false);

  // Trades filter state
  const [tradeFilter, setTradeFilter] = useState<'ALL' | 'LONG' | 'SHORT' | 'WIN' | 'LOSS'>('ALL');
  const [tradeSearch, setTradeSearch] = useState('');

  const { trades, equityCurve, metrics, monthlyReturns, pnlDistribution, hourlyPerformance, dailyPerformance } =
    backtestResult;

  // Filter trades list
  const filteredTrades = trades.filter((t) => {
    const matchesFilter =
      tradeFilter === 'ALL' ||
      (tradeFilter === 'LONG' && t.side === 'LONG') ||
      (tradeFilter === 'SHORT' && t.side === 'SHORT') ||
      (tradeFilter === 'WIN' && t.netPnl > 0) ||
      (tradeFilter === 'LOSS' && t.netPnl < 0);

    const matchesSearch =
      t.id.toLowerCase().includes(tradeSearch.toLowerCase()) ||
      t.entryTimeStr.toLowerCase().includes(tradeSearch.toLowerCase()) ||
      t.exitReason.toLowerCase().includes(tradeSearch.toLowerCase());

    return matchesFilter && matchesSearch;
  });

  // Export CSV
  const handleExportCsv = () => {
    if (trades.length === 0) return;

    const headers = [
      'Trade #',
      'Symbol',
      'Side',
      'Entry Time',
      'Entry Price',
      'Exit Time',
      'Exit Price',
      'Lots',
      'Qty',
      'Gross PnL (INR)',
      'Charges (INR)',
      'Net PnL (INR)',
      'PnL %',
      'Exit Reason',
      'MFE (INR)',
      'MAE (INR)',
      'Cumulative PnL (INR)',
    ].join(',');

    const rows = trades.map((t) =>
      [
        t.id,
        t.symbol,
        t.side,
        t.entryTimeStr,
        t.entryPrice,
        t.exitTimeStr,
        t.exitPrice,
        t.lots,
        t.qty,
        t.grossPnl,
        t.charges,
        t.netPnl,
        t.pnlPct,
        t.exitReason,
        t.mfe,
        t.mae,
        t.cumulativePnl,
      ].join(',')
    );

    const csvContent = 'data:text/csv;charset=utf-8,' + [headers, ...rows].join('\n');
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement('a');
    link.setAttribute('href', encodedUri);
    link.setAttribute('download', `${symbolInfo.symbol}_strategy_backtest_trades.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  if (isMinimized) {
    return (
      <div className="h-9 bg-[#181c27] border-t border-[#2a2e39] text-gray-300 px-4 flex items-center justify-between text-xs font-semibold z-20 shrink-0">
        <div className="flex items-center gap-3">
          <span className="text-white font-bold flex items-center gap-1.5">
            <Activity className="w-4 h-4 text-emerald-400" />
            Strategy Performance Panel
          </span>
          <span
            className={`font-mono text-xs px-2 py-0.5 rounded ${
              metrics.totalPnL >= 0 ? 'bg-emerald-500/20 text-emerald-400' : 'bg-rose-500/20 text-rose-400'
            }`}
          >
            Net PnL: ₹{metrics.totalPnL.toLocaleString('en-IN')} ({metrics.totalReturnPct}%)
          </span>
          <span className="text-gray-400 text-[11px] hidden md:inline">
            Win Rate: {metrics.winRate}% | Trades: {metrics.totalTrades}
          </span>
        </div>

        <button
          onClick={() => setIsMinimized(false)}
          className="p-1 hover:bg-[#2a2e39] rounded text-gray-400 hover:text-white transition-colors"
        >
          <ChevronUp className="w-4 h-4" />
        </button>
      </div>
    );
  }

  return (
    <div
      className={`bg-[#181c27] border-t border-[#2a2e39] text-gray-200 flex flex-col transition-all z-20 shrink-0 ${
        isExpanded ? 'h-[75vh]' : 'h-72 md:h-80'
      }`}
    >
      {/* Panel Top Header Navigation */}
      <div className="h-10 border-b border-[#2a2e39] bg-[#131722] flex items-center justify-between px-3 shrink-0 overflow-x-auto scrollbar-none">
        <div className="flex items-center gap-1 text-xs">
          <span className="font-bold text-white pr-2 border-r border-[#2a2e39] flex items-center gap-1.5">
            <BarChart2 className="w-4 h-4 text-blue-400" />
            Strategy Tester
          </span>

          <button
            onClick={() => setActiveTab('OVERVIEW')}
            className={`px-3 py-1 rounded font-medium transition-colors ${
              activeTab === 'OVERVIEW'
                ? 'bg-blue-600 text-white font-semibold shadow-xs'
                : 'text-gray-400 hover:text-white hover:bg-[#2a2e39]'
            }`}
          >
            Overview
          </button>

          <button
            onClick={() => setActiveTab('PERFORMANCE')}
            className={`px-3 py-1 rounded font-medium transition-colors ${
              activeTab === 'PERFORMANCE'
                ? 'bg-blue-600 text-white font-semibold shadow-xs'
                : 'text-gray-400 hover:text-white hover:bg-[#2a2e39]'
            }`}
          >
            Performance Summary
          </button>

          <button
            onClick={() => setActiveTab('TRADES')}
            className={`px-3 py-1 rounded font-medium transition-colors flex items-center gap-1 ${
              activeTab === 'TRADES'
                ? 'bg-blue-600 text-white font-semibold shadow-xs'
                : 'text-gray-400 hover:text-white hover:bg-[#2a2e39]'
            }`}
          >
            <span>Trades List</span>
            <span className="text-[10px] bg-[#2a2e39] px-1.5 py-0.2 rounded-full font-mono text-gray-300">
              {metrics.totalTrades}
            </span>
          </button>

          <button
            onClick={() => setActiveTab('DRAWDOWN')}
            className={`px-3 py-1 rounded font-medium transition-colors ${
              activeTab === 'DRAWDOWN'
                ? 'bg-blue-600 text-white font-semibold shadow-xs'
                : 'text-gray-400 hover:text-white hover:bg-[#2a2e39]'
            }`}
          >
            Run-ups & Drawdowns
          </button>

          <button
            onClick={() => setActiveTab('ANALYSIS')}
            className={`px-3 py-1 rounded font-medium transition-colors ${
              activeTab === 'ANALYSIS'
                ? 'bg-blue-600 text-white font-semibold shadow-xs'
                : 'text-gray-400 hover:text-white hover:bg-[#2a2e39]'
            }`}
          >
            Trades Analysis
          </button>

          <button
            onClick={() => setActiveTab('HEATMAP')}
            className={`px-3 py-1 rounded font-medium transition-colors ${
              activeTab === 'HEATMAP'
                ? 'bg-blue-600 text-white font-semibold shadow-xs'
                : 'text-gray-400 hover:text-white hover:bg-[#2a2e39]'
            }`}
          >
            Capital & Monthly Matrix
          </button>
        </div>

        {/* Header Right Actions */}
        <div className="flex items-center gap-1">
          <button
            onClick={handleExportCsv}
            className="p-1 hover:bg-[#2a2e39] rounded text-gray-400 hover:text-white transition-colors flex items-center gap-1 text-xs px-2"
            title="Export Trades CSV"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden sm:inline text-[11px]">CSV</span>
          </button>

          <button
            onClick={() => setIsExpanded(!isExpanded)}
            className="p-1 hover:bg-[#2a2e39] rounded text-gray-400 hover:text-white transition-colors"
            title={isExpanded ? 'Restore Panel Height' : 'Expand Panel'}
          >
            {isExpanded ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
          </button>

          <button
            onClick={() => setIsMinimized(true)}
            className="p-1 hover:bg-[#2a2e39] rounded text-gray-400 hover:text-white transition-colors"
            title="Minimize Panel"
          >
            <ChevronDown className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Panel Main Content Area */}
      <div className="flex-1 overflow-y-auto p-4">
        {/* TAB 1: OVERVIEW */}
        {activeTab === 'OVERVIEW' && (
          <div className="space-y-4">
            {/* Top Stat Cards Grid */}
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
              {/* Total PnL Card */}
              <div className="p-3 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-1">
                <span className="text-[11px] text-gray-400 font-medium">Net Profit (₹)</span>
                <div
                  className={`text-base font-bold font-mono ${
                    metrics.totalPnL >= 0 ? 'text-emerald-400' : 'text-rose-400'
                  }`}
                >
                  ₹{metrics.totalPnL.toLocaleString('en-IN')}
                </div>
                <div
                  className={`text-[11px] font-semibold flex items-center gap-1 ${
                    metrics.totalReturnPct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                  }`}
                >
                  {metrics.totalReturnPct >= 0 ? '+' : ''}
                  {metrics.totalReturnPct}% Return
                </div>
              </div>

              {/* Win Rate Card */}
              <div className="p-3 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-1">
                <span className="text-[11px] text-gray-400 font-medium">Win Rate</span>
                <div className="text-base font-bold font-mono text-white">{metrics.winRate}%</div>
                <div className="text-[11px] text-gray-400">
                  {metrics.winningTrades} W / {metrics.losingTrades} L
                </div>
              </div>

              {/* Profit Factor Card */}
              <div className="p-3 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-1">
                <span className="text-[11px] text-gray-400 font-medium">Profit Factor</span>
                <div className="text-base font-bold font-mono text-cyan-400">
                  {metrics.profitFactor}
                </div>
                <div className="text-[11px] text-gray-400">
                  Gross: ₹{Math.round(metrics.grossProfit / 1000)}k
                </div>
              </div>

              {/* Max Drawdown Card */}
              <div className="p-3 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-1">
                <span className="text-[11px] text-gray-400 font-medium">Max Drawdown</span>
                <div className="text-base font-bold font-mono text-rose-400">
                  -{metrics.maxDrawdownPct}%
                </div>
                <div className="text-[11px] text-gray-400">
                  -₹{metrics.maxDrawdown.toLocaleString('en-IN')}
                </div>
              </div>

              {/* Sharpe Ratio Card */}
              <div className="p-3 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-1">
                <span className="text-[11px] text-gray-400 font-medium">Sharpe Ratio</span>
                <div className="text-base font-bold font-mono text-purple-400">
                  {metrics.sharpeRatio}
                </div>
                <div className="text-[11px] text-gray-400">Annualized</div>
              </div>

              {/* Buy & Hold Benchmark */}
              <div className="p-3 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-1">
                <span className="text-[11px] text-gray-400 font-medium">Buy & Hold Return</span>
                <div
                  className={`text-base font-bold font-mono ${
                    metrics.buyAndHoldReturnPct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                  }`}
                >
                  {metrics.buyAndHoldReturnPct}%
                </div>
                <div className="text-[11px] text-gray-400">Benchmark</div>
              </div>
            </div>

            {/* Interactive Equity & Drawdown Analyzer Chart */}
            <InteractiveEquityChart
              equityCurve={equityCurve}
              strategyParams={strategyParams}
              maxDrawdownPct={metrics.maxDrawdownPct}
            />
          </div>
        )}

        {/* TAB 2: PERFORMANCE SUMMARY */}
        {activeTab === 'PERFORMANCE' && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 text-xs font-mono">
              {/* Profitability Matrix */}
              <div className="p-4 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-3">
                <h3 className="font-bold text-white text-sm border-b border-[#2a2e39] pb-2 font-sans flex items-center gap-2">
                  <IndianRupee className="w-4 h-4 text-emerald-400" />
                  Profitability Overview
                </h3>

                <div className="space-y-2">
                  <div className="flex justify-between">
                    <span className="text-gray-400">Net Profit</span>
                    <span className={metrics.totalPnL >= 0 ? 'text-emerald-400 font-bold' : 'text-rose-400 font-bold'}>
                      ₹{metrics.totalPnL.toLocaleString('en-IN')} ({metrics.totalReturnPct}%)
                    </span>
                  </div>

                  <div className="flex justify-between">
                    <span className="text-gray-400">Gross Profit</span>
                    <span className="text-emerald-400">₹{metrics.grossProfit.toLocaleString('en-IN')}</span>
                  </div>

                  <div className="flex justify-between">
                    <span className="text-gray-400">Gross Loss</span>
                    <span className="text-rose-400">-₹{metrics.grossLoss.toLocaleString('en-IN')}</span>
                  </div>

                  <div className="flex justify-between border-t border-[#2a2e39]/50 pt-2">
                    <span className="text-gray-400">Profit Factor</span>
                    <span className="text-cyan-400 font-bold">{metrics.profitFactor}</span>
                  </div>

                  <div className="flex justify-between">
                    <span className="text-gray-400">Commissions & Friction Paid</span>
                    <span className="text-amber-400">₹{metrics.totalCommission.toLocaleString('en-IN')}</span>
                  </div>
                </div>
              </div>

              {/* Risk & Ratios Matrix */}
              <div className="p-4 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-3">
                <h3 className="font-bold text-white text-sm border-b border-[#2a2e39] pb-2 font-sans flex items-center gap-2">
                  <ShieldCheck className="w-4 h-4 text-purple-400" />
                  Risk & Return Ratios
                </h3>

                <div className="space-y-2">
                  <div className="flex justify-between">
                    <span className="text-gray-400">Max Equity Drawdown</span>
                    <span className="text-rose-400 font-bold">
                      -{metrics.maxDrawdownPct}% (₹{metrics.maxDrawdown.toLocaleString('en-IN')})
                    </span>
                  </div>

                  <div className="flex justify-between">
                    <span className="text-gray-400">Max Equity Run-up</span>
                    <span className="text-emerald-400 font-bold">
                      +{metrics.maxEquityRunupPct}% (₹{metrics.maxEquityRunup.toLocaleString('en-IN')})
                    </span>
                  </div>

                  <div className="flex justify-between border-t border-[#2a2e39]/50 pt-2">
                    <span className="text-gray-400">Sharpe Ratio</span>
                    <span className="text-purple-400 font-bold">{metrics.sharpeRatio}</span>
                  </div>

                  <div className="flex justify-between">
                    <span className="text-gray-400" title="Annualized Return / Downside Volatility">Sortino Ratio</span>
                    <span className="text-purple-400">{metrics.sortinoRatio}</span>
                  </div>

                  <div className="flex justify-between" title="Total Return % / Max Drawdown %">
                    <span className="text-gray-400 flex items-center gap-1">
                      Calmar Ratio
                      <span className="text-[10px] text-gray-500 font-sans">(Return/DD)</span>
                    </span>
                    <span className={`font-bold ${metrics.calmarRatio >= 1 ? 'text-emerald-400' : 'text-purple-400'}`}>
                      {metrics.calmarRatio}
                    </span>
                  </div>

                  <div className="flex justify-between" title="Probability-weighted ratio of gains vs losses (MAR = 0)">
                    <span className="text-gray-400 flex items-center gap-1">
                      Omega Ratio
                      <span className="text-[10px] text-gray-500 font-sans">(Gain/Loss)</span>
                    </span>
                    <span className={`font-bold ${metrics.omegaRatio >= 1.5 ? 'text-cyan-400' : 'text-purple-400'}`}>
                      {metrics.omegaRatio}
                    </span>
                  </div>
                </div>
              </div>

              {/* Trade Statistics */}
              <div className="p-4 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-3">
                <h3 className="font-bold text-white text-sm border-b border-[#2a2e39] pb-2 font-sans flex items-center gap-2">
                  <ListFilter className="w-4 h-4 text-amber-400" />
                  Trade Statistics
                </h3>

                <div className="space-y-2">
                  <div className="flex justify-between">
                    <span className="text-gray-400">Total Trades Executed</span>
                    <span className="text-white font-bold">{metrics.totalTrades}</span>
                  </div>

                  <div className="flex justify-between">
                    <span className="text-gray-400">Winning / Losing Trades</span>
                    <span className="text-gray-200">
                      <span className="text-emerald-400">{metrics.winningTrades}</span> /{' '}
                      <span className="text-rose-400">{metrics.losingTrades}</span>
                    </span>
                  </div>

                  <div className="flex justify-between">
                    <span className="text-gray-400">Average Trade PnL</span>
                    <span className={metrics.avgTradePnL >= 0 ? 'text-emerald-400' : 'text-rose-400'}>
                      ₹{metrics.avgTradePnL}
                    </span>
                  </div>

                  <div className="flex justify-between">
                    <span className="text-gray-400">Average Win / Avg Loss</span>
                    <span className="text-gray-200">
                      ₹{metrics.avgWin} / ₹{metrics.avgLoss}
                    </span>
                  </div>

                  <div className="flex justify-between border-t border-[#2a2e39]/50 pt-2">
                    <span className="text-gray-400">Largest Win / Largest Loss</span>
                    <span className="text-gray-200">
                      <span className="text-emerald-400">₹{metrics.largestWin}</span> /{' '}
                      <span className="text-rose-400">₹{metrics.largestLoss}</span>
                    </span>
                  </div>
                </div>
              </div>
            </div>

            {/* Integrated Monthly Returns Heatmap */}
            <MonthlyReturnsHeatmap
              monthlyReturns={monthlyReturns}
              strategyParams={strategyParams}
            />
          </div>
        )}

        {/* TAB 3: TRADES LIST */}
        {activeTab === 'TRADES' && (
          <div className="space-y-3">
            {/* Filters Bar */}
            <div className="flex flex-wrap items-center justify-between gap-3 bg-[#131722] p-2.5 rounded-xl border border-[#2a2e39]">
              <div className="flex items-center gap-1.5 text-xs">
                <button
                  onClick={() => setTradeFilter('ALL')}
                  className={`px-2.5 py-1 rounded font-medium ${
                    tradeFilter === 'ALL'
                      ? 'bg-blue-600 text-white'
                      : 'bg-[#1e222d] text-gray-400 hover:text-white'
                  }`}
                >
                  All Trades
                </button>
                <button
                  onClick={() => setTradeFilter('LONG')}
                  className={`px-2.5 py-1 rounded font-medium ${
                    tradeFilter === 'LONG'
                      ? 'bg-emerald-600 text-white'
                      : 'bg-[#1e222d] text-gray-400 hover:text-white'
                  }`}
                >
                  Longs
                </button>
                <button
                  onClick={() => setTradeFilter('SHORT')}
                  className={`px-2.5 py-1 rounded font-medium ${
                    tradeFilter === 'SHORT'
                      ? 'bg-rose-600 text-white'
                      : 'bg-[#1e222d] text-gray-400 hover:text-white'
                  }`}
                >
                  Shorts
                </button>
                <button
                  onClick={() => setTradeFilter('WIN')}
                  className={`px-2.5 py-1 rounded font-medium ${
                    tradeFilter === 'WIN'
                      ? 'bg-emerald-600/30 text-emerald-400 border border-emerald-500/40'
                      : 'bg-[#1e222d] text-gray-400 hover:text-white'
                  }`}
                >
                  Winners
                </button>
                <button
                  onClick={() => setTradeFilter('LOSS')}
                  className={`px-2.5 py-1 rounded font-medium ${
                    tradeFilter === 'LOSS'
                      ? 'bg-rose-600/30 text-rose-400 border border-rose-500/40'
                      : 'bg-[#1e222d] text-gray-400 hover:text-white'
                  }`}
                >
                  Losers
                </button>
              </div>

              {/* Search */}
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-gray-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  placeholder="Search trade ID, reason, date..."
                  value={tradeSearch}
                  onChange={(e) => setTradeSearch(e.target.value)}
                  className="bg-[#1e222d] border border-[#2a2e39] focus:border-blue-500 rounded-lg pl-8 pr-3 py-1 text-xs text-white placeholder-gray-500 outline-none w-48"
                />
              </div>
            </div>

            {/* Trades Table */}
            <div className="overflow-x-auto border border-[#2a2e39] rounded-xl bg-[#131722]">
              <table className="w-full text-left text-xs font-mono">
                <thead className="bg-[#181c27] text-gray-400 text-[11px] uppercase border-b border-[#2a2e39] sticky top-0">
                  <tr>
                    <th className="p-2.5">Trade #</th>
                    <th className="p-2.5">Side</th>
                    <th className="p-2.5">Entry Time</th>
                    <th className="p-2.5">Entry (₹)</th>
                    <th className="p-2.5">Exit Time</th>
                    <th className="p-2.5">Exit (₹)</th>
                    <th className="p-2.5">Lots</th>
                    <th className="p-2.5">Gross PnL</th>
                    <th className="p-2.5">Charges</th>
                    <th className="p-2.5">Net PnL (₹)</th>
                    <th className="p-2.5">Exit Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#2a2e39]/50">
                  {filteredTrades.length === 0 ? (
                    <tr>
                      <td colSpan={11} className="p-6 text-center text-gray-500">
                        No trades found matching criteria.
                      </td>
                    </tr>
                  ) : (
                    filteredTrades.map((t) => (
                      <tr key={t.id} className="hover:bg-[#1e222d]/60 transition-colors">
                        <td className="p-2.5 font-bold text-gray-300">{t.id}</td>
                        <td className="p-2.5">
                          <span
                            className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
                              t.side === 'LONG'
                                ? 'bg-emerald-500/20 text-emerald-400'
                                : 'bg-rose-500/20 text-rose-400'
                            }`}
                          >
                            {t.side}
                          </span>
                        </td>
                        <td className="p-2.5 text-gray-400 text-[11px]">{t.entryTimeStr}</td>
                        <td className="p-2.5 text-gray-200">₹{t.entryPrice}</td>
                        <td className="p-2.5 text-gray-400 text-[11px]">{t.exitTimeStr}</td>
                        <td className="p-2.5 text-gray-200">₹{t.exitPrice}</td>
                        <td className="p-2.5 text-gray-400">{t.lots}</td>
                        <td className="p-2.5 text-gray-300">₹{t.grossPnl}</td>
                        <td className="p-2.5 text-amber-400/80">₹{t.charges}</td>
                        <td
                          className={`p-2.5 font-bold ${
                            t.netPnl >= 0 ? 'text-emerald-400' : 'text-rose-400'
                          }`}
                        >
                          ₹{t.netPnl.toLocaleString('en-IN')}
                        </td>
                        <td className="p-2.5 text-[10px]">
                          <span className="bg-[#2a2e39] text-gray-300 px-1.5 py-0.5 rounded">
                            {t.exitReason}
                          </span>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* TAB 4: RUN-UPS & DRAWDOWNS */}
        {activeTab === 'DRAWDOWN' && (
          <div className="space-y-4">
            <InteractiveEquityChart
              equityCurve={equityCurve}
              strategyParams={strategyParams}
              maxDrawdownPct={metrics.maxDrawdownPct}
            />
          </div>
        )}

        {/* TAB 5: TRADES ANALYSIS */}
        {activeTab === 'ANALYSIS' && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* PnL Distribution */}
            <div className="p-4 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-2">
              <h3 className="font-bold text-white text-xs">Trade Return Size Distribution</h3>
              <div className="h-44 w-full pt-2 min-h-[170px]">
                <ResponsiveContainer width="100%" height="100%" minHeight={160} debounce={50}>
                  <BarChart data={pnlDistribution}>
                    <XAxis dataKey="bin" stroke="#758696" fontSize={9} />
                    <YAxis stroke="#758696" fontSize={10} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#1e222d',
                        borderColor: '#2a2e39',
                        fontSize: '11px',
                        color: '#fff',
                      }}
                    />
                    <Bar dataKey="count">
                      {pnlDistribution.map((entry, index) => (
                        <Cell key={`cell-${index}`} fill={entry.isProfit ? '#089981' : '#f23645'} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* Performance by Hour of Day */}
            <div className="p-4 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-2">
              <h3 className="font-bold text-white text-xs">PnL by Hour of Trading Day (₹)</h3>
              <div className="h-44 w-full pt-2 min-h-[170px]">
                <ResponsiveContainer width="100%" height="100%" minHeight={160} debounce={50}>
                  <BarChart data={hourlyPerformance}>
                    <XAxis dataKey="hour" stroke="#758696" fontSize={10} />
                    <YAxis stroke="#758696" fontSize={10} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#1e222d',
                        borderColor: '#2a2e39',
                        fontSize: '11px',
                        color: '#fff',
                      }}
                      formatter={(val: any) => [`₹${val}`, 'Hourly Net PnL']}
                    />
                    <Bar dataKey="pnl">
                      {hourlyPerformance.map((entry, index) => (
                        <Cell key={`cell-hr-${index}`} fill={entry.pnl >= 0 ? '#089981' : '#f23645'} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>
        )}

        {/* TAB 6: CAPITAL & MONTHLY MATRIX */}
        {activeTab === 'HEATMAP' && (
          <MonthlyReturnsHeatmap
            monthlyReturns={monthlyReturns}
            strategyParams={strategyParams}
          />
        )}
      </div>
    </div>
  );
};
