import React, { useState } from 'react';
import {
  OrderBook,
  StrategyParams,
  SymbolInfo,
  Trade,
  WatchlistItem,
} from '../types';
import {
  List,
  SlidersHorizontal,
  Layers,
  Bell,
  ChevronRight,
  ChevronLeft,
  TrendingUp,
  TrendingDown,
  RefreshCw,
  Zap,
} from 'lucide-react';

interface Props {
  watchlist: WatchlistItem[];
  onSelectWatchlistSymbol: (symbol: string) => void;
  currentSymbol: string;
  orderBook: OrderBook;
  strategyParams: StrategyParams;
  onChangeStrategyParams: (newParams: StrategyParams) => void;
  onRunBacktest: () => void;
  recentTrades: Trade[];
}

export const RightSidebar: React.FC<Props> = ({
  watchlist,
  onSelectWatchlistSymbol,
  currentSymbol,
  orderBook,
  strategyParams,
  onChangeStrategyParams,
  onRunBacktest,
  recentTrades,
}) => {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [activeTab, setActiveTab] = useState<'WATCHLIST' | 'PARAMS' | 'DEPTH' | 'ALERTS'>('WATCHLIST');

  if (isCollapsed) {
    return (
      <div className="w-10 bg-[#131722] border-l border-[#2a2e39] flex flex-col items-center py-3 gap-3 text-gray-400 z-10 shrink-0">
        <button
          onClick={() => setIsCollapsed(false)}
          title="Expand Right Panel"
          className="p-1.5 hover:bg-[#2a2e39] hover:text-white rounded transition-colors"
        >
          <ChevronLeft className="w-5 h-5" />
        </button>

        <button
          onClick={() => {
            setIsCollapsed(false);
            setActiveTab('WATCHLIST');
          }}
          title="Watchlist"
          className="p-1.5 hover:bg-[#2a2e39] hover:text-white rounded"
        >
          <List className="w-4 h-4" />
        </button>

        <button
          onClick={() => {
            setIsCollapsed(false);
            setActiveTab('PARAMS');
          }}
          title="Strategy Parameters"
          className="p-1.5 hover:bg-[#2a2e39] hover:text-white rounded"
        >
          <SlidersHorizontal className="w-4 h-4" />
        </button>

        <button
          onClick={() => {
            setIsCollapsed(false);
            setActiveTab('DEPTH');
          }}
          title="Market Depth"
          className="p-1.5 hover:bg-[#2a2e39] hover:text-white rounded"
        >
          <Layers className="w-4 h-4" />
        </button>
      </div>
    );
  }

  const handleParamChange = (field: keyof StrategyParams, val: any) => {
    onChangeStrategyParams({ ...strategyParams, [field]: val });
  };

  return (
    <aside className="w-72 md:w-80 bg-[#131722] border-l border-[#2a2e39] text-gray-200 flex flex-col h-full shrink-0 select-none z-10">
      {/* Top Header & Tab Buttons */}
      <div className="h-10 bg-[#181c27] border-b border-[#2a2e39] flex items-center justify-between px-2 text-xs">
        <div className="flex items-center gap-1">
          <button
            onClick={() => setActiveTab('WATCHLIST')}
            className={`px-2.5 py-1 rounded font-medium transition-colors flex items-center gap-1 ${
              activeTab === 'WATCHLIST'
                ? 'bg-blue-600 text-white font-semibold'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <List className="w-3.5 h-3.5" />
            Watchlist
          </button>

          <button
            onClick={() => setActiveTab('PARAMS')}
            className={`px-2.5 py-1 rounded font-medium transition-colors flex items-center gap-1 ${
              activeTab === 'PARAMS'
                ? 'bg-blue-600 text-white font-semibold'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
            Params
          </button>

          <button
            onClick={() => setActiveTab('DEPTH')}
            className={`px-2.5 py-1 rounded font-medium transition-colors flex items-center gap-1 ${
              activeTab === 'DEPTH'
                ? 'bg-blue-600 text-white font-semibold'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            Depth
          </button>

          <button
            onClick={() => setActiveTab('ALERTS')}
            className={`px-2.5 py-1 rounded font-medium transition-colors flex items-center gap-1 ${
              activeTab === 'ALERTS'
                ? 'bg-blue-600 text-white font-semibold'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <Bell className="w-3.5 h-3.5" />
          </button>
        </div>

        <button
          onClick={() => setIsCollapsed(true)}
          className="text-gray-400 hover:text-white hover:bg-[#2a2e39] p-1 rounded transition-colors"
          title="Collapse Panel"
        >
          <ChevronRight className="w-4 h-4" />
        </button>
      </div>

      {/* Tab Content */}
      <div className="flex-1 overflow-y-auto">
        {/* 1. Watchlist Tab */}
        {activeTab === 'WATCHLIST' && (
          <div className="p-2 space-y-1">
            <div className="flex justify-between items-center px-2 py-1 text-[11px] font-semibold text-gray-400 uppercase tracking-wider border-b border-[#2a2e39]/50 mb-1">
              <span>Symbol</span>
              <div className="flex items-center gap-4">
                <span>LTP (₹)</span>
                <span>Chg %</span>
              </div>
            </div>

            {watchlist.map((item) => {
              const isSelected = item.symbol === currentSymbol;
              const isPositive = item.change >= 0;

              return (
                <div
                  key={item.symbol}
                  onClick={() => onSelectWatchlistSymbol(item.symbol)}
                  className={`flex items-center justify-between p-2 rounded-lg cursor-pointer transition-all ${
                    isSelected
                      ? 'bg-blue-600/20 border border-blue-500/50'
                      : 'hover:bg-[#1e222d] border border-transparent'
                  }`}
                >
                  <div>
                    <div className="font-semibold text-xs text-white flex items-center gap-1.5">
                      {item.symbol}
                      <span className="text-[9px] px-1 py-0.2 rounded bg-[#2a2e39] text-gray-400 font-mono">
                        {item.exchange}
                      </span>
                    </div>
                    <div className="text-[10px] text-gray-400">{item.name}</div>
                  </div>

                  <div className="text-right">
                    <div className="text-xs font-mono font-bold text-gray-100">
                      ₹{item.ltp.toLocaleString('en-IN')}
                    </div>
                    <div
                      className={`text-[11px] font-mono font-medium flex items-center justify-end gap-0.5 ${
                        isPositive ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      {isPositive ? (
                        <TrendingUp className="w-3 h-3" />
                      ) : (
                        <TrendingDown className="w-3 h-3" />
                      )}
                      <span>
                        {isPositive ? '+' : ''}
                        {item.pChange}%
                      </span>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* 2. Quick Strategy Parameters Tab */}
        {activeTab === 'PARAMS' && (
          <div className="p-3 space-y-4 text-xs">
            <div className="flex items-center justify-between border-b border-[#2a2e39] pb-2">
              <span className="font-bold text-white text-sm flex items-center gap-1.5">
                <Zap className="w-4 h-4 text-amber-400" />
                Strategy Parameters
              </span>
              <button
                onClick={onRunBacktest}
                className="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-2.5 py-1 rounded text-[11px] flex items-center gap-1 transition-all"
              >
                <RefreshCw className="w-3 h-3" />
                Apply & Run
              </button>
            </div>

            <div>
              <label className="text-gray-400 block mb-1">Initial Capital (₹)</label>
              <input
                type="number"
                value={strategyParams.initialCapital}
                onChange={(e) => handleParamChange('initialCapital', parseFloat(e.target.value) || 1000000)}
                className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2.5 py-1.5 text-white font-mono outline-none"
              />
            </div>

            <div>
              <label className="text-gray-400 block mb-1">Trade Size (Lots)</label>
              <input
                type="number"
                value={strategyParams.tradeSize}
                onChange={(e) => handleParamChange('tradeSize', parseFloat(e.target.value) || 1)}
                className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2.5 py-1.5 text-white font-mono outline-none"
              />
            </div>

            <div>
              <label className="text-gray-400 block mb-1">Stop Loss Value (%)</label>
              <input
                type="number"
                step="0.1"
                value={strategyParams.stopLossValue}
                onChange={(e) => handleParamChange('stopLossValue', parseFloat(e.target.value) || 1.5)}
                className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2.5 py-1.5 text-white font-mono outline-none"
              />
            </div>

            <div>
              <label className="text-gray-400 block mb-1">Take Profit Value (%)</label>
              <input
                type="number"
                step="0.1"
                value={strategyParams.takeProfitValue}
                onChange={(e) => handleParamChange('takeProfitValue', parseFloat(e.target.value) || 3.0)}
                className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2.5 py-1.5 text-white font-mono outline-none"
              />
            </div>

            <div className="pt-2 border-t border-[#2a2e39]">
              <label className="text-gray-400 block mb-1">UT Bot Key Value (ATR Multiplier)</label>
              <input
                type="number"
                step="0.5"
                value={strategyParams.indicatorParams.utBotKeyValue || 2}
                onChange={(e) =>
                  onChangeStrategyParams({
                    ...strategyParams,
                    indicatorParams: {
                      ...strategyParams.indicatorParams,
                      utBotKeyValue: parseFloat(e.target.value) || 2,
                    },
                  })
                }
                className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2.5 py-1.5 text-white font-mono outline-none"
              />
            </div>
          </div>
        )}

        {/* 3. Market Depth Tab */}
        {activeTab === 'DEPTH' && (
          <div className="p-3 space-y-3 text-xs font-mono">
            <div className="font-bold text-white text-sm border-b border-[#2a2e39] pb-2 flex items-center justify-between">
              <span>Level 2 Order Book</span>
              <span className="text-[10px] text-gray-400 font-normal">5-Depth Bids / Asks</span>
            </div>

            {/* Imbalance bar */}
            <div>
              <div className="flex justify-between text-[10px] text-gray-400 mb-1">
                <span className="text-emerald-400">
                  Bids: {((orderBook.totalBidQty / (orderBook.totalBidQty + orderBook.totalAskQty || 1)) * 100).toFixed(0)}%
                </span>
                <span className="text-rose-400">
                  Asks: {((orderBook.totalAskQty / (orderBook.totalBidQty + orderBook.totalAskQty || 1)) * 100).toFixed(0)}%
                </span>
              </div>
              <div className="h-2 w-full bg-rose-500/30 rounded-full overflow-hidden flex">
                <div
                  className="h-full bg-emerald-500 transition-all duration-300"
                  style={{
                    width: `${(orderBook.totalBidQty / (orderBook.totalBidQty + orderBook.totalAskQty || 1)) * 100}%`,
                  }}
                />
              </div>
            </div>

            {/* Asks Table */}
            <div className="space-y-1">
              <div className="text-[10px] text-rose-400 font-semibold uppercase tracking-wider">
                Asks (Sellers)
              </div>
              {orderBook.asks.map((ask, idx) => (
                <div
                  key={idx}
                  className="flex justify-between items-center p-1 bg-rose-500/5 hover:bg-rose-500/10 rounded"
                >
                  <span className="text-rose-400 font-bold">₹{ask.price.toFixed(2)}</span>
                  <span className="text-gray-300">{ask.qty} qty</span>
                  <span className="text-gray-500 text-[10px]">{ask.orders} ord</span>
                </div>
              ))}
            </div>

            {/* Bids Table */}
            <div className="space-y-1 pt-2">
              <div className="text-[10px] text-emerald-400 font-semibold uppercase tracking-wider">
                Bids (Buyers)
              </div>
              {orderBook.bids.map((bid, idx) => (
                <div
                  key={idx}
                  className="flex justify-between items-center p-1 bg-emerald-500/5 hover:bg-emerald-500/10 rounded"
                >
                  <span className="text-emerald-400 font-bold">₹{bid.price.toFixed(2)}</span>
                  <span className="text-gray-300">{bid.qty} qty</span>
                  <span className="text-gray-500 text-[10px]">{bid.orders} ord</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 4. Alerts & Live Signals */}
        {activeTab === 'ALERTS' && (
          <div className="p-3 space-y-2 text-xs">
            <div className="font-bold text-white text-sm border-b border-[#2a2e39] pb-2 flex items-center justify-between">
              <span>Strategy Signal Alerts</span>
              <span className="text-[10px] bg-blue-500/20 text-blue-400 px-1.5 py-0.5 rounded">
                Live Log
              </span>
            </div>

            {recentTrades.length === 0 ? (
              <div className="text-gray-500 text-center py-8">No trading signals generated yet.</div>
            ) : (
              recentTrades.slice(-10).reverse().map((trd) => (
                <div
                  key={trd.id}
                  className="p-2.5 bg-[#1e222d] border border-[#2a2e39] rounded-lg space-y-1"
                >
                  <div className="flex justify-between items-center">
                    <span
                      className={`font-bold text-xs px-1.5 py-0.2 rounded ${
                        trd.side === 'LONG'
                          ? 'bg-emerald-500/20 text-emerald-400'
                          : 'bg-rose-500/20 text-rose-400'
                      }`}
                    >
                      {trd.side} SIGNAL
                    </span>
                    <span className="text-[10px] text-gray-400 font-mono">{trd.entryTimeStr}</span>
                  </div>

                  <div className="flex justify-between items-center text-gray-300">
                    <span>Entry @ ₹{trd.entryPrice}</span>
                    <span
                      className={`font-mono font-bold ${
                        trd.netPnl >= 0 ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      ₹{Math.round(trd.netPnl)}
                    </span>
                  </div>
                </div>
              ))
            )}
          </div>
        )}
      </div>
    </aside>
  );
};
