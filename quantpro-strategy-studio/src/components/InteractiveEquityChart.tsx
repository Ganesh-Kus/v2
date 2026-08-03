import React, { useState, useMemo } from 'react';
import { EquityPoint, StrategyParams } from '../types';
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  ReferenceArea,
  ReferenceLine,
  Brush,
} from 'recharts';
import { ZoomIn, RotateCcw, AlertTriangle, TrendingUp, TrendingDown, Layers } from 'lucide-react';

interface Props {
  equityCurve: EquityPoint[];
  strategyParams: StrategyParams;
  maxDrawdownPct: number;
}

export const InteractiveEquityChart: React.FC<Props> = ({
  equityCurve,
  strategyParams,
  maxDrawdownPct,
}) => {
  // Drag selection zoom states
  const [refAreaLeft, setRefAreaLeft] = useState<string | null>(null);
  const [refAreaRight, setRefAreaRight] = useState<string | null>(null);
  const [isSelecting, setIsSelecting] = useState(false);

  // Zoomed slice indices
  const [zoomRange, setZoomRange] = useState<{ leftIndex: number; rightIndex: number } | null>(null);

  // View Mode: 'EQUITY' | 'DRAWDOWN' | 'DUAL'
  const [chartMode, setChartMode] = useState<'EQUITY' | 'DRAWDOWN' | 'DUAL'>('DUAL');

  // Currently displayed dataset slice
  const currentData = useMemo(() => {
    if (!equityCurve || equityCurve.length === 0) return [];
    if (!zoomRange) return equityCurve;
    const start = Math.max(0, zoomRange.leftIndex);
    const end = Math.min(equityCurve.length - 1, zoomRange.rightIndex);
    return equityCurve.slice(start, end + 1);
  }, [equityCurve, zoomRange]);

  // Compute stats for zoomed range
  const zoomedStats = useMemo(() => {
    if (currentData.length === 0) return null;
    const startEquity = currentData[0].equity;
    const endEquity = currentData[currentData.length - 1].equity;
    const pnl = endEquity - startEquity;
    const pnlPct = startEquity > 0 ? ((pnl / startEquity) * 100).toFixed(2) : '0.00';
    
    let maxDd = 0;
    currentData.forEach((pt) => {
      if (pt.drawdownPct > maxDd) maxDd = pt.drawdownPct;
    });

    return {
      startEquity,
      endEquity,
      pnl,
      pnlPct,
      maxDd: maxDd.toFixed(2),
      pointsCount: currentData.length,
    };
  }, [currentData]);

  // Find index range corresponding to the deepest drawdown event
  const handleZoomToMaxDrawdown = () => {
    if (!equityCurve || equityCurve.length === 0) return;

    let maxDdIndex = 0;
    let maxDdVal = 0;

    equityCurve.forEach((pt, idx) => {
      if (pt.drawdownPct > maxDdVal) {
        maxDdVal = pt.drawdownPct;
        maxDdIndex = idx;
      }
    });

    // Take a window of 30 points before and 30 points after max drawdown peak
    const windowSize = Math.max(25, Math.floor(equityCurve.length * 0.15));
    const leftIndex = Math.max(0, maxDdIndex - windowSize);
    const rightIndex = Math.min(equityCurve.length - 1, maxDdIndex + windowSize);

    setZoomRange({ leftIndex, rightIndex });
  };

  const handleResetZoom = () => {
    setZoomRange(null);
    setRefAreaLeft(null);
    setRefAreaRight(null);
  };

  // Mouse drag handles
  const handleMouseDown = (e: any) => {
    if (e && e.activeLabel) {
      setRefAreaLeft(e.activeLabel);
      setIsSelecting(true);
    }
  };

  const handleMouseMove = (e: any) => {
    if (isSelecting && e && e.activeLabel) {
      setRefAreaRight(e.activeLabel);
    }
  };

  const handleMouseUp = () => {
    if (refAreaLeft && refAreaRight && refAreaLeft !== refAreaRight) {
      const idx1 = equityCurve.findIndex((p) => p.timeStr === refAreaLeft);
      const idx2 = equityCurve.findIndex((p) => p.timeStr === refAreaRight);

      if (idx1 !== -1 && idx2 !== -1) {
        const leftIndex = Math.min(idx1, idx2);
        const rightIndex = Math.max(idx1, idx2);
        if (rightIndex - leftIndex > 2) {
          setZoomRange({ leftIndex, rightIndex });
        }
      }
    }
    setRefAreaLeft(null);
    setRefAreaRight(null);
    setIsSelecting(false);
  };

  if (!equityCurve || equityCurve.length === 0) {
    return (
      <div className="p-6 text-center text-gray-400 text-xs bg-[#131722] border border-[#2a2e39] rounded-xl">
        No equity curve data available for visualization.
      </div>
    );
  }

  return (
    <div className="p-4 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-3">
      {/* Header Bar Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#2a2e39] pb-3 text-xs">
        <div className="flex items-center gap-2">
          <TrendingUp className="w-4 h-4 text-emerald-400" />
          <span className="font-bold text-white">Interactive Portfolio Equity & Drawdown Analyzer</span>
          {zoomRange && (
            <span className="px-2 py-0.5 rounded bg-blue-500/20 text-blue-400 font-mono text-[11px] flex items-center gap-1">
              <ZoomIn className="w-3 h-3" /> Zoomed ({currentData.length} bars)
            </span>
          )}
        </div>

        {/* Preset Actions & Mode Selector */}
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center bg-[#1e222d] rounded-lg p-0.5 border border-[#2a2e39]">
            <button
              onClick={() => setChartMode('DUAL')}
              className={`px-2 py-1 rounded text-[11px] font-medium transition-colors ${
                chartMode === 'DUAL' ? 'bg-[#2a2e39] text-white font-bold' : 'text-gray-400 hover:text-gray-200'
              }`}
            >
              Dual View
            </button>
            <button
              onClick={() => setChartMode('EQUITY')}
              className={`px-2 py-1 rounded text-[11px] font-medium transition-colors ${
                chartMode === 'EQUITY' ? 'bg-[#2a2e39] text-white font-bold' : 'text-gray-400 hover:text-gray-200'
              }`}
            >
              Equity Only
            </button>
            <button
              onClick={() => setChartMode('DRAWDOWN')}
              className={`px-2 py-1 rounded text-[11px] font-medium transition-colors ${
                chartMode === 'DRAWDOWN' ? 'bg-[#2a2e39] text-white font-bold' : 'text-gray-400 hover:text-gray-200'
              }`}
            >
              Drawdown Only
            </button>
          </div>

          <button
            onClick={handleZoomToMaxDrawdown}
            title="Zoom directly to the deepest drawdown period"
            className="px-2.5 py-1 bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/30 text-rose-300 font-medium rounded text-[11px] transition-colors flex items-center gap-1"
          >
            <AlertTriangle className="w-3.5 h-3.5 text-rose-400" />
            Max Drawdown Focus
          </button>

          {zoomRange && (
            <button
              onClick={handleResetZoom}
              className="px-2.5 py-1 bg-gray-800 hover:bg-gray-700 text-gray-300 font-medium rounded text-[11px] transition-colors flex items-center gap-1 border border-gray-700"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              Reset Zoom
            </button>
          )}
        </div>
      </div>

      {/* Zoomed Range Quick Metrics Strip */}
      {zoomedStats && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 bg-[#1e222d] p-2.5 rounded-lg border border-[#2a2e39] font-mono text-[11px]">
          <div>
            <span className="text-gray-400 block text-[10px]">Start → End Equity</span>
            <span className="text-white font-bold">
              ₹{zoomedStats.startEquity.toLocaleString('en-IN')} → ₹{zoomedStats.endEquity.toLocaleString('en-IN')}
            </span>
          </div>
          <div>
            <span className="text-gray-400 block text-[10px]">Range PnL (%)</span>
            <span
              className={`font-bold flex items-center gap-0.5 ${
                zoomedStats.pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'
              }`}
            >
              {zoomedStats.pnl >= 0 ? '+' : ''}₹{Math.round(zoomedStats.pnl).toLocaleString('en-IN')} ({zoomedStats.pnlPct}%)
            </span>
          </div>
          <div>
            <span className="text-gray-400 block text-[10px]">Max Drawdown in View</span>
            <span className="text-rose-400 font-bold">-{zoomedStats.maxDd}%</span>
          </div>
          <div>
            <span className="text-gray-400 block text-[10px]">Instruction</span>
            <span className="text-gray-300 italic text-[10px]">Click & drag on chart to zoom area</span>
          </div>
        </div>
      )}

      {/* Main Interactive Recharts Area Chart */}
      <div className="space-y-2">
        {/* TOP: EQUITY CURVE AREA CHART */}
        {(chartMode === 'EQUITY' || chartMode === 'DUAL') && (
          <div className="h-48 w-full select-none relative">
            <ResponsiveContainer width="100%" height="100%" minHeight={180} debounce={50}>
              <AreaChart
                data={currentData}
                onMouseDown={handleMouseDown}
                onMouseMove={handleMouseMove}
                onMouseUp={handleMouseUp}
                margin={{ top: 10, right: 10, left: 0, bottom: 0 }}
              >
                <defs>
                  <linearGradient id="interEquityGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#089981" stopOpacity={0.4} />
                    <stop offset="95%" stopColor="#089981" stopOpacity={0.0} />
                  </linearGradient>
                </defs>
                <XAxis dataKey="timeStr" stroke="#758696" fontSize={10} tickLine={false} />
                <YAxis
                  domain={['auto', 'auto']}
                  tickFormatter={(val) => `₹${Math.round(val / 1000)}k`}
                  stroke="#758696"
                  fontSize={10}
                  orientation="right"
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#1e222d',
                    borderColor: '#2a2e39',
                    borderRadius: '8px',
                    fontSize: '11px',
                    color: '#fff',
                  }}
                  formatter={(value: any) => [`₹${Number(value).toLocaleString('en-IN')}`, 'Portfolio Capital']}
                  labelFormatter={(lbl) => `Time: ${lbl}`}
                />
                <Area
                  type="monotone"
                  dataKey="equity"
                  stroke="#089981"
                  strokeWidth={2}
                  fillOpacity={1}
                  fill="url(#interEquityGrad)"
                  isAnimationActive={false}
                />
                <ReferenceLine
                  y={strategyParams.initialCapital}
                  stroke="#758696"
                  strokeDasharray="3 3"
                  label={{ value: 'Initial Capital', fill: '#758696', fontSize: 10 }}
                />

                {/* Drag to Zoom Highlight Box */}
                {refAreaLeft && refAreaRight ? (
                  <ReferenceArea
                    x1={refAreaLeft}
                    x2={refAreaRight}
                    {...({ fill: '#3b82f6', fillOpacity: 0.3 } as any)}
                  />
                ) : null}
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}

        {/* BOTTOM: DRAWDOWN DEPTH AREA CHART */}
        {(chartMode === 'DRAWDOWN' || chartMode === 'DUAL') && (
          <div className="h-32 w-full select-none relative pt-1">
            <ResponsiveContainer width="100%" height="100%" minHeight={120} debounce={50}>
              <AreaChart
                data={currentData}
                onMouseDown={handleMouseDown}
                onMouseMove={handleMouseMove}
                onMouseUp={handleMouseUp}
                margin={{ top: 5, right: 10, left: 0, bottom: 0 }}
              >
                <defs>
                  <linearGradient id="interDdGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#f23645" stopOpacity={0.5} />
                    <stop offset="95%" stopColor="#f23645" stopOpacity={0.0} />
                  </linearGradient>
                </defs>
                <XAxis dataKey="timeStr" stroke="#758696" fontSize={10} tickLine={false} />
                <YAxis
                  domain={['auto', 0]}
                  tickFormatter={(val) => `-${Math.abs(val)}%`}
                  stroke="#758696"
                  fontSize={10}
                  orientation="right"
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#1e222d',
                    borderColor: '#2a2e39',
                    borderRadius: '8px',
                    fontSize: '11px',
                    color: '#fff',
                  }}
                  formatter={(val: any) => [`-${Number(val).toFixed(2)}%`, 'Drawdown Depth']}
                  labelFormatter={(lbl) => `Time: ${lbl}`}
                />
                <Area
                  type="monotone"
                  dataKey="drawdownPct"
                  stroke="#f23645"
                  strokeWidth={1.5}
                  fillOpacity={1}
                  fill="url(#interDdGrad)"
                  isAnimationActive={false}
                />
                <Brush
                  dataKey="timeStr"
                  height={20}
                  stroke="#2a2e39"
                  fill="#181c27"
                  onChange={(range: any) => {
                    if (range && range.startIndex !== undefined && range.endIndex !== undefined) {
                      setZoomRange({ leftIndex: range.startIndex, rightIndex: range.endIndex });
                    }
                  }}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </div>
  );
};
