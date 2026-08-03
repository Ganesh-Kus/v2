import React from 'react';
import { IndicatorConfig } from '../../types';
import { Sliders, X, Check, Eye } from 'lucide-react';

interface Props {
  isOpen: boolean;
  onClose: () => void;
  config: IndicatorConfig;
  onChangeConfig: (newConfig: IndicatorConfig) => void;
}

export const IndicatorsModal: React.FC<Props> = ({
  isOpen,
  onClose,
  config,
  onChangeConfig,
}) => {
  if (!isOpen) return null;

  const updateAlma = (field: string, val: any) => {
    onChangeConfig({
      ...config,
      alma: { ...config.alma, [field]: val },
    });
  };

  const updateUTBot = (field: string, val: any) => {
    onChangeConfig({
      ...config,
      utBot: { ...config.utBot, [field]: val },
    });
  };

  const updateGainzAlgo = (field: string, val: any) => {
    onChangeConfig({
      ...config,
      gainzAlgo: { ...config.gainzAlgo, [field]: val },
    });
  };

  const updateSupertrend = (field: string, val: any) => {
    onChangeConfig({
      ...config,
      supertrend: { ...config.supertrend, [field]: val },
    });
  };

  const updateEma = (field: string, val: any) => {
    onChangeConfig({
      ...config,
      ema: { ...config.ema, [field]: val },
    });
  };

  const updateRsi = (field: string, val: any) => {
    onChangeConfig({
      ...config,
      rsi: { ...config.rsi, [field]: val },
    });
  };

  const updateMacd = (field: string, val: any) => {
    onChangeConfig({
      ...config,
      macd: { ...config.macd, [field]: val },
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4">
      <div className="w-full max-w-2xl bg-[#1e222d] text-gray-200 rounded-xl border border-[#2a2e39] shadow-2xl overflow-hidden flex flex-col max-h-[85vh]">
        {/* Header */}
        <div className="p-4 border-b border-[#2a2e39] bg-[#181c27] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Sliders className="w-5 h-5 text-amber-400" />
            <h2 className="text-lg font-semibold text-white">Indicators & Technical Overlays</h2>
          </div>
          <button
            onClick={onClose}
            className="text-gray-400 hover:text-white hover:bg-[#2a2e39] p-1.5 rounded-lg transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Indicators List & Settings */}
        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {/* 1. ALMA Indicator */}
          <div className="p-3.5 bg-[#131722] border border-[#2a2e39] rounded-lg">
            <div className="flex items-center justify-between mb-3">
              <label className="flex items-center gap-2 cursor-pointer font-semibold text-amber-400 text-sm">
                <input
                  type="checkbox"
                  checked={config.alma.enabled}
                  onChange={(e) => updateAlma('enabled', e.target.checked)}
                  className="w-4 h-4 rounded bg-[#2a2e39] border-gray-600 text-amber-500 focus:ring-0"
                />
                ALMA (Arnaud Legoux Moving Average)
              </label>
              <span className="text-[11px] text-gray-400 bg-[#2a2e39] px-2 py-0.5 rounded">
                Gaussian Smooth Filter
              </span>
            </div>

            {config.alma.enabled && (
              <div className="grid grid-cols-3 gap-3 text-xs pt-1">
                <div>
                  <label className="text-gray-400 block mb-1">Window Size</label>
                  <input
                    type="number"
                    value={config.alma.window}
                    onChange={(e) => updateAlma('window', parseInt(e.target.value) || 9)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
                <div>
                  <label className="text-gray-400 block mb-1">Sigma</label>
                  <input
                    type="number"
                    value={config.alma.sigma}
                    onChange={(e) => updateAlma('sigma', parseFloat(e.target.value) || 6)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
                <div>
                  <label className="text-gray-400 block mb-1">Offset</label>
                  <input
                    type="number"
                    step="0.05"
                    value={config.alma.offset}
                    onChange={(e) => updateAlma('offset', parseFloat(e.target.value) || 0.85)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
              </div>
            )}
          </div>

          {/* 2. UT Bot Indicator */}
          <div className="p-3.5 bg-[#131722] border border-[#2a2e39] rounded-lg">
            <div className="flex items-center justify-between mb-3">
              <label className="flex items-center gap-2 cursor-pointer font-semibold text-emerald-400 text-sm">
                <input
                  type="checkbox"
                  checked={config.utBot.enabled}
                  onChange={(e) => updateUTBot('enabled', e.target.checked)}
                  className="w-4 h-4 rounded bg-[#2a2e39] border-gray-600 text-emerald-500 focus:ring-0"
                />
                UT Bot Trailing Stop & Signals
              </label>
              <span className="text-[11px] text-gray-400 bg-[#2a2e39] px-2 py-0.5 rounded">
                ATR Trailing Stop
              </span>
            </div>

            {config.utBot.enabled && (
              <div className="grid grid-cols-2 gap-3 text-xs pt-1">
                <div>
                  <label className="text-gray-400 block mb-1">Key Value (ATR Multiplier)</label>
                  <input
                    type="number"
                    step="0.5"
                    value={config.utBot.keyValue}
                    onChange={(e) => updateUTBot('keyValue', parseFloat(e.target.value) || 2)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
                <div>
                  <label className="text-gray-400 block mb-1">ATR Period</label>
                  <input
                    type="number"
                    value={config.utBot.atrPeriod}
                    onChange={(e) => updateUTBot('atrPeriod', parseInt(e.target.value) || 10)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
              </div>
            )}
          </div>

          {/* 3. GainzAlgo Custom Overlay */}
          <div className="p-3.5 bg-[#131722] border border-[#2a2e39] rounded-lg">
            <div className="flex items-center justify-between mb-3">
              <label className="flex items-center gap-2 cursor-pointer font-semibold text-cyan-400 text-sm">
                <input
                  type="checkbox"
                  checked={config.gainzAlgo.enabled}
                  onChange={(e) => updateGainzAlgo('enabled', e.target.checked)}
                  className="w-4 h-4 rounded bg-[#2a2e39] border-gray-600 text-cyan-500 focus:ring-0"
                />
                GainzAlgo Volatility Overlay
              </label>
              <span className="text-[11px] text-gray-400 bg-[#2a2e39] px-2 py-0.5 rounded">
                Quant Volatility Bands
              </span>
            </div>

            {config.gainzAlgo.enabled && (
              <div className="grid grid-cols-2 gap-3 text-xs pt-1">
                <div>
                  <label className="text-gray-400 block mb-1">Band Period</label>
                  <input
                    type="number"
                    value={config.gainzAlgo.period}
                    onChange={(e) => updateGainzAlgo('period', parseInt(e.target.value) || 20)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
                <div>
                  <label className="text-gray-400 block mb-1">ATR Multiplier</label>
                  <input
                    type="number"
                    step="0.1"
                    value={config.gainzAlgo.multiplier}
                    onChange={(e) => updateGainzAlgo('multiplier', parseFloat(e.target.value) || 1.5)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
              </div>
            )}
          </div>

          {/* 4. Supertrend */}
          <div className="p-3.5 bg-[#131722] border border-[#2a2e39] rounded-lg">
            <div className="flex items-center justify-between mb-3">
              <label className="flex items-center gap-2 cursor-pointer font-semibold text-purple-400 text-sm">
                <input
                  type="checkbox"
                  checked={config.supertrend.enabled}
                  onChange={(e) => updateSupertrend('enabled', e.target.checked)}
                  className="w-4 h-4 rounded bg-[#2a2e39] border-gray-600 text-purple-500 focus:ring-0"
                />
                Supertrend Indicator
              </label>
              <span className="text-[11px] text-gray-400 bg-[#2a2e39] px-2 py-0.5 rounded">
                Trend Cloud
              </span>
            </div>

            {config.supertrend.enabled && (
              <div className="grid grid-cols-2 gap-3 text-xs pt-1">
                <div>
                  <label className="text-gray-400 block mb-1">Period</label>
                  <input
                    type="number"
                    value={config.supertrend.period}
                    onChange={(e) => updateSupertrend('period', parseInt(e.target.value) || 10)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
                <div>
                  <label className="text-gray-400 block mb-1">Multiplier</label>
                  <input
                    type="number"
                    step="0.5"
                    value={config.supertrend.multiplier}
                    onChange={(e) => updateSupertrend('multiplier', parseFloat(e.target.value) || 3.0)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
              </div>
            )}
          </div>

          {/* 5. EMA Crossover */}
          <div className="p-3.5 bg-[#131722] border border-[#2a2e39] rounded-lg">
            <div className="flex items-center justify-between mb-3">
              <label className="flex items-center gap-2 cursor-pointer font-semibold text-blue-400 text-sm">
                <input
                  type="checkbox"
                  checked={config.ema.enabled}
                  onChange={(e) => updateEma('enabled', e.target.checked)}
                  className="w-4 h-4 rounded bg-[#2a2e39] border-gray-600 text-blue-500 focus:ring-0"
                />
                Exponential Moving Averages (Fast / Slow)
              </label>
            </div>

            {config.ema.enabled && (
              <div className="grid grid-cols-2 gap-3 text-xs pt-1">
                <div>
                  <label className="text-gray-400 block mb-1">Fast EMA Period</label>
                  <input
                    type="number"
                    value={config.ema.fastPeriod}
                    onChange={(e) => updateEma('fastPeriod', parseInt(e.target.value) || 9)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
                <div>
                  <label className="text-gray-400 block mb-1">Slow EMA Period</label>
                  <input
                    type="number"
                    value={config.ema.slowPeriod}
                    onChange={(e) => updateEma('slowPeriod', parseInt(e.target.value) || 21)}
                    className="w-full bg-[#1e222d] border border-[#2a2e39] rounded px-2 py-1 text-white outline-none"
                  />
                </div>
              </div>
            )}
          </div>

          {/* 6. RSI & MACD Subcharts */}
          <div className="grid grid-cols-2 gap-3">
            <div className="p-3 bg-[#131722] border border-[#2a2e39] rounded-lg flex items-center justify-between">
              <label className="flex items-center gap-2 cursor-pointer text-xs font-semibold text-gray-200">
                <input
                  type="checkbox"
                  checked={config.rsi.enabled}
                  onChange={(e) => updateRsi('enabled', e.target.checked)}
                  className="w-4 h-4 rounded bg-[#2a2e39] border-gray-600 text-blue-500"
                />
                RSI Oscillator (14)
              </label>
            </div>
            <div className="p-3 bg-[#131722] border border-[#2a2e39] rounded-lg flex items-center justify-between">
              <label className="flex items-center gap-2 cursor-pointer text-xs font-semibold text-gray-200">
                <input
                  type="checkbox"
                  checked={config.macd.enabled}
                  onChange={(e) => updateMacd('enabled', e.target.checked)}
                  className="w-4 h-4 rounded bg-[#2a2e39] border-gray-600 text-blue-500"
                />
                MACD (12, 26, 9)
              </label>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="p-3 border-t border-[#2a2e39] bg-[#181c27] flex justify-end">
          <button
            onClick={onClose}
            className="px-5 py-2 rounded-lg bg-blue-600 text-white hover:bg-blue-500 text-sm font-medium transition-colors"
          >
            Apply Overlay Settings
          </button>
        </div>
      </div>
    </div>
  );
};
