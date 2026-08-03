import React from 'react';
import { StrategyParams, StrategyType, SymbolInfo } from '../../types';
import { Settings, X, ShieldAlert, Cpu, IndianRupee } from 'lucide-react';

interface Props {
  isOpen: boolean;
  onClose: () => void;
  params: StrategyParams;
  onChangeParams: (newParams: StrategyParams) => void;
  symbolInfo: SymbolInfo;
  onRunBacktest: () => void;
}

export const StrategyConfigModal: React.FC<Props> = ({
  isOpen,
  onClose,
  params,
  onChangeParams,
  symbolInfo,
  onRunBacktest,
}) => {
  if (!isOpen) return null;

  const handleChange = (field: keyof StrategyParams, value: any) => {
    onChangeParams({ ...params, [field]: value });
  };

  const handleIndicatorParamChange = (field: string, value: number) => {
    onChangeParams({
      ...params,
      indicatorParams: { ...params.indicatorParams, [field]: value },
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4">
      <div className="w-full max-w-2xl bg-[#1e222d] text-gray-200 rounded-xl border border-[#2a2e39] shadow-2xl overflow-hidden flex flex-col max-h-[88vh]">
        {/* Header */}
        <div className="p-4 border-b border-[#2a2e39] bg-[#181c27] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Cpu className="w-5 h-5 text-blue-400" />
            <h2 className="text-lg font-semibold text-white">Strategy & Backtest Tester Settings</h2>
          </div>
          <button
            onClick={onClose}
            className="text-gray-400 hover:text-white hover:bg-[#2a2e39] p-1.5 rounded-lg transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-5 text-xs">
          {/* 1. Strategy Algorithm Selector */}
          <div className="p-3.5 bg-[#131722] border border-[#2a2e39] rounded-lg space-y-2">
            <label className="text-gray-300 font-semibold text-sm block">Quantitative Algorithm</label>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => handleChange('strategyType', 'UT_BOT')}
                className={`p-2.5 rounded-lg border text-left flex flex-col gap-1 transition-colors ${
                  params.strategyType === 'UT_BOT'
                    ? 'border-blue-500 bg-blue-500/10 text-white'
                    : 'border-[#2a2e39] text-gray-400 hover:bg-[#2a2e39]'
                }`}
              >
                <span className="font-semibold text-xs text-emerald-400">UT Bot Trailing Follower</span>
                <span className="text-[10px] text-gray-400">ATR trailing stop trend continuation</span>
              </button>

              <button
                type="button"
                onClick={() => handleChange('strategyType', 'GAINZ_ALGO')}
                className={`p-2.5 rounded-lg border text-left flex flex-col gap-1 transition-colors ${
                  params.strategyType === 'GAINZ_ALGO'
                    ? 'border-blue-500 bg-blue-500/10 text-white'
                    : 'border-[#2a2e39] text-gray-400 hover:bg-[#2a2e39]'
                }`}
              >
                <span className="font-semibold text-xs text-cyan-400">GainzAlgo Volatility Breakout</span>
                <span className="text-[10px] text-gray-400">Band breakout with momentum filter</span>
              </button>

              <button
                type="button"
                onClick={() => handleChange('strategyType', 'ALMA_CROSS')}
                className={`p-2.5 rounded-lg border text-left flex flex-col gap-1 transition-colors ${
                  params.strategyType === 'ALMA_CROSS'
                    ? 'border-blue-500 bg-blue-500/10 text-white'
                    : 'border-[#2a2e39] text-gray-400 hover:bg-[#2a2e39]'
                }`}
              >
                <span className="font-semibold text-xs text-amber-400">ALMA Gaussian Cross</span>
                <span className="text-[10px] text-gray-400">Smooth Arnaud Legoux price cross</span>
              </button>

              <button
                type="button"
                onClick={() => handleChange('strategyType', 'SUPERTREND')}
                className={`p-2.5 rounded-lg border text-left flex flex-col gap-1 transition-colors ${
                  params.strategyType === 'SUPERTREND'
                    ? 'border-blue-500 bg-blue-500/10 text-white'
                    : 'border-[#2a2e39] text-gray-400 hover:bg-[#2a2e39]'
                }`}
              >
                <span className="font-semibold text-xs text-purple-400">Supertrend Trend Cloud</span>
                <span className="text-[10px] text-gray-400">Classic ATR supertrend flip</span>
              </button>
            </div>
          </div>

          {/* 2. Capital & Position Sizing */}
          <div className="p-3.5 bg-[#131722] border border-[#2a2e39] rounded-lg space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-white">
              <IndianRupee className="w-4 h-4 text-emerald-400" />
              Capital & Position Sizing
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-gray-400 block mb-1">Initial Capital (₹)</label>
                <input
                  type="number"
                  value={params.initialCapital}
                  onChange={(e) => handleChange('initialCapital', parseFloat(e.target.value) || 1000000)}
                  className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-3 py-1.5 text-white font-mono text-xs outline-none"
                />
              </div>

              <div>
                <label className="text-gray-400 block mb-1">Direction Mode</label>
                <select
                  value={params.direction}
                  onChange={(e) => handleChange('direction', e.target.value)}
                  className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-3 py-1.5 text-white text-xs outline-none"
                >
                  <option value="BOTH">Long & Short Both</option>
                  <option value="LONG_ONLY">Long Only</option>
                  <option value="SHORT_ONLY">Short Only</option>
                </select>
              </div>

              <div>
                <label className="text-gray-400 block mb-1">Position Sizing Method</label>
                <select
                  value={params.tradeMode}
                  onChange={(e) => handleChange('tradeMode', e.target.value)}
                  className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-3 py-1.5 text-white text-xs outline-none"
                >
                  <option value="LOTS">Fixed Derivative Lots</option>
                  <option value="FIXED_AMOUNT">Fixed INR Value</option>
                  <option value="PERCENT_CAPITAL">% of Portfolio Equity</option>
                </select>
              </div>

              <div>
                <label className="text-gray-400 block mb-1">
                  {params.tradeMode === 'LOTS'
                    ? `Trade Size (Lots - 1 Lot = ${symbolInfo.lotSize} qty)`
                    : params.tradeMode === 'FIXED_AMOUNT'
                    ? 'Amount per Trade (₹)'
                    : '% Capital per Trade'}
                </label>
                <input
                  type="number"
                  value={params.tradeSize}
                  onChange={(e) => handleChange('tradeSize', parseFloat(e.target.value) || 1)}
                  className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-3 py-1.5 text-white font-mono text-xs outline-none"
                />
              </div>
            </div>
          </div>

          {/* 3. Risk Management & Exits */}
          <div className="p-3.5 bg-[#131722] border border-[#2a2e39] rounded-lg space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-white">
              <ShieldAlert className="w-4 h-4 text-rose-400" />
              Risk Rules (Stop Loss & Take Profit)
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-gray-400 block mb-1">Stop Loss Type</label>
                <select
                  value={params.stopLossType}
                  onChange={(e) => handleChange('stopLossType', e.target.value)}
                  className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-3 py-1.5 text-white text-xs outline-none"
                >
                  <option value="NONE">None / Signal Exit</option>
                  <option value="PERCENT">Percentage (%)</option>
                  <option value="FIXED_POINTS">Fixed Points (₹)</option>
                </select>
              </div>

              {params.stopLossType !== 'NONE' && (
                <div>
                  <label className="text-gray-400 block mb-1">
                    Stop Loss Value ({params.stopLossType === 'PERCENT' ? '%' : 'Points'})
                  </label>
                  <input
                    type="number"
                    step="0.1"
                    value={params.stopLossValue}
                    onChange={(e) => handleChange('stopLossValue', parseFloat(e.target.value) || 1.5)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-3 py-1.5 text-white font-mono text-xs outline-none"
                  />
                </div>
              )}

              <div>
                <label className="text-gray-400 block mb-1">Take Profit Type</label>
                <select
                  value={params.takeProfitType}
                  onChange={(e) => handleChange('takeProfitType', e.target.value)}
                  className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-3 py-1.5 text-white text-xs outline-none"
                >
                  <option value="NONE">None / Signal Exit</option>
                  <option value="PERCENT">Percentage (%)</option>
                  <option value="FIXED_POINTS">Fixed Points (₹)</option>
                  <option value="RR_RATIO">Risk:Reward Multiple (1:X)</option>
                </select>
              </div>

              {params.takeProfitType !== 'NONE' && (
                <div>
                  <label className="text-gray-400 block mb-1">
                    Take Profit Value ({params.takeProfitType === 'PERCENT' ? '%' : params.takeProfitType === 'RR_RATIO' ? 'Ratio' : 'Points'})
                  </label>
                  <input
                    type="number"
                    step="0.1"
                    value={params.takeProfitValue}
                    onChange={(e) => handleChange('takeProfitValue', parseFloat(e.target.value) || 3.0)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-3 py-1.5 text-white font-mono text-xs outline-none"
                  />
                </div>
              )}
            </div>

            <div className="pt-2 border-t border-[#2a2e39]/60 flex items-center justify-between">
              <label className="flex items-center gap-2 cursor-pointer text-gray-300 font-medium">
                <input
                  type="checkbox"
                  checked={params.trailingStop}
                  onChange={(e) => handleChange('trailingStop', e.target.checked)}
                  className="w-4 h-4 rounded bg-[#2a2e39] text-blue-500"
                />
                Enable Trailing Stop Loss
              </label>

              {params.trailingStop && (
                <div className="flex items-center gap-2">
                  <span className="text-gray-400">Trail Distance %:</span>
                  <input
                    type="number"
                    step="0.1"
                    value={params.trailingStopPct}
                    onChange={(e) => handleChange('trailingStopPct', parseFloat(e.target.value) || 1.0)}
                    className="w-20 bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white font-mono text-xs outline-none"
                  />
                </div>
              )}
            </div>
          </div>

          {/* 4. Friction (Commission, STT & Slippage) */}
          <div className="p-3.5 bg-[#131722] border border-[#2a2e39] rounded-lg space-y-3">
            <div className="text-sm font-semibold text-white">Execution Costs & Friction</div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-gray-400 block mb-1">Brokerage per Lot (₹ roundtrip)</label>
                <input
                  type="number"
                  value={params.commissionPerLot}
                  onChange={(e) => handleChange('commissionPerLot', parseFloat(e.target.value) || 40)}
                  className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-3 py-1.5 text-white font-mono text-xs outline-none"
                />
              </div>

              <div>
                <label className="text-gray-400 block mb-1">Slippage Tolerance (Points)</label>
                <input
                  type="number"
                  step="0.25"
                  value={params.slippagePoints}
                  onChange={(e) => handleChange('slippagePoints', parseFloat(e.target.value) || 0.5)}
                  className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-3 py-1.5 text-white font-mono text-xs outline-none"
                />
              </div>
            </div>
            <p className="text-[10px] text-gray-500">
              * Note: Indian STT, Exchange Turnover tax, SEBI fees & GST (18%) are automatically calculated bar-by-bar.
            </p>
          </div>
        </div>

        {/* Footer */}
        <div className="p-3 border-t border-[#2a2e39] bg-[#181c27] flex justify-between items-center">
          <button
            onClick={onClose}
            className="px-4 py-2 rounded-lg bg-[#2a2e39] text-gray-300 hover:text-white text-xs font-medium transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={() => {
              onRunBacktest();
              onClose();
            }}
            className="px-6 py-2 rounded-lg bg-emerald-600 text-white hover:bg-emerald-500 text-xs font-bold transition-all shadow-lg shadow-emerald-900/30 flex items-center gap-2"
          >
            <Cpu className="w-4 h-4" />
            Run Backtest Engine
          </button>
        </div>
      </div>
    </div>
  );
};
