import React, { useState, useMemo } from 'react';
import { MonthlyReturn, StrategyParams } from '../types';
import { Calendar, TrendingUp, TrendingDown, Award, Percent, IndianRupee } from 'lucide-react';

interface Props {
  monthlyReturns: MonthlyReturn[];
  strategyParams: StrategyParams;
}

const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export const MonthlyReturnsHeatmap: React.FC<Props> = ({ monthlyReturns, strategyParams }) => {
  const [displayMode, setDisplayMode] = useState<'PERCENT' | 'AMOUNT'>('PERCENT');

  // Compute heatmap statistics
  const stats = useMemo(() => {
    if (!monthlyReturns || monthlyReturns.length === 0) return null;

    let bestVal = -Infinity;
    let bestMonthStr = '';
    let worstVal = Infinity;
    let worstMonthStr = '';

    let totalPctSum = 0;
    let activeMonthsCount = 0;
    let positiveMonthsCount = 0;

    monthlyReturns.forEach((row) => {
      row.months.forEach((mVal, mIdx) => {
        if (mVal !== null) {
          activeMonthsCount++;
          totalPctSum += mVal;
          if (mVal > 0) positiveMonthsCount++;

          if (mVal > bestVal) {
            bestVal = mVal;
            bestMonthStr = `${MONTH_NAMES[mIdx]} ${row.year}`;
          }
          if (mVal < worstVal) {
            worstVal = mVal;
            worstMonthStr = `${MONTH_NAMES[mIdx]} ${row.year}`;
          }
        }
      });
    });

    const avgMonthlyPct = activeMonthsCount > 0 ? totalPctSum / activeMonthsCount : 0;
    const winRate = activeMonthsCount > 0 ? (positiveMonthsCount / activeMonthsCount) * 100 : 0;

    return {
      bestVal: bestVal === -Infinity ? 0 : bestVal,
      bestMonthStr,
      worstVal: worstVal === Infinity ? 0 : worstVal,
      worstMonthStr,
      avgMonthlyPct,
      winRate,
      activeMonthsCount,
    };
  }, [monthlyReturns]);

  // Color intensity calculator for heatmap cells
  const getCellColorStyle = (val: number | null) => {
    if (val === null) {
      return { backgroundColor: 'rgba(30, 34, 45, 0.4)', textColor: 'text-gray-600' };
    }
    if (val === 0) {
      return { backgroundColor: 'rgba(42, 46, 57, 0.4)', textColor: 'text-gray-400' };
    }

    if (val > 0) {
      // Green scale (0% -> 5%+)
      const intensity = Math.min(Math.abs(val) / 5, 1);
      const alpha = 0.15 + intensity * 0.55;
      return {
        backgroundColor: `rgba(8, 153, 129, ${alpha})`,
        textColor: val >= 2 ? 'text-emerald-300 font-bold' : 'text-emerald-400 font-medium',
        borderColor: `rgba(8, 153, 129, ${alpha + 0.2})`,
      };
    } else {
      // Red scale (0% -> -5%+)
      const intensity = Math.min(Math.abs(val) / 5, 1);
      const alpha = 0.15 + intensity * 0.55;
      return {
        backgroundColor: `rgba(242, 54, 69, ${alpha})`,
        textColor: Math.abs(val) >= 2 ? 'text-rose-300 font-bold' : 'text-rose-400 font-medium',
        borderColor: `rgba(242, 54, 69, ${alpha + 0.2})`,
      };
    }
  };

  const formatVal = (pctVal: number | null) => {
    if (pctVal === null) return '-';
    if (displayMode === 'PERCENT') {
      return `${pctVal >= 0 ? '+' : ''}${pctVal.toFixed(2)}%`;
    } else {
      const amount = (pctVal / 100) * strategyParams.initialCapital;
      const sign = amount >= 0 ? '+' : '-';
      return `${sign}₹${Math.abs(Math.round(amount)).toLocaleString('en-IN')}`;
    }
  };

  if (!monthlyReturns || monthlyReturns.length === 0) {
    return (
      <div className="p-6 text-center text-gray-500 text-xs bg-[#131722] border border-[#2a2e39] rounded-xl font-mono">
        No monthly performance dataset available.
      </div>
    );
  }

  return (
    <div className="p-4 bg-[#131722] border border-[#2a2e39] rounded-xl space-y-4 font-mono">
      {/* Header & Mode Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#2a2e39] pb-3">
        <div className="flex items-center gap-2">
          <Calendar className="w-4 h-4 text-amber-400" />
          <h3 className="font-bold text-white text-xs font-sans">Monthly Returns Performance Heatmap</h3>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-[11px] text-gray-400 font-sans hidden sm:inline">Unit:</span>
          <div className="flex items-center bg-[#1e222d] rounded-lg p-0.5 border border-[#2a2e39] text-xs">
            <button
              onClick={() => setDisplayMode('PERCENT')}
              className={`px-2 py-1 rounded text-[11px] font-medium transition-colors flex items-center gap-1 ${
                displayMode === 'PERCENT' ? 'bg-[#2a2e39] text-white font-bold' : 'text-gray-400 hover:text-gray-200'
              }`}
            >
              <Percent className="w-3 h-3 text-cyan-400" /> % Return
            </button>
            <button
              onClick={() => setDisplayMode('AMOUNT')}
              className={`px-2 py-1 rounded text-[11px] font-medium transition-colors flex items-center gap-1 ${
                displayMode === 'AMOUNT' ? 'bg-[#2a2e39] text-white font-bold' : 'text-gray-400 hover:text-gray-200'
              }`}
            >
              <IndianRupee className="w-3 h-3 text-emerald-400" /> PnL (₹)
            </button>
          </div>
        </div>
      </div>

      {/* Highlights Bar */}
      {stats && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 bg-[#1e222d] p-3 rounded-lg border border-[#2a2e39] text-xs">
          <div className="space-y-0.5">
            <span className="text-gray-400 text-[10px] flex items-center gap-1">
              <Award className="w-3 h-3 text-emerald-400" /> Best Month
            </span>
            <div className="text-emerald-400 font-bold">
              +{stats.bestVal.toFixed(2)}%
            </div>
            <div className="text-[10px] text-gray-400">{stats.bestMonthStr || 'N/A'}</div>
          </div>

          <div className="space-y-0.5">
            <span className="text-gray-400 text-[10px] flex items-center gap-1">
              <TrendingDown className="w-3 h-3 text-rose-400" /> Worst Month
            </span>
            <div className="text-rose-400 font-bold">
              {stats.worstVal.toFixed(2)}%
            </div>
            <div className="text-[10px] text-gray-400">{stats.worstMonthStr || 'N/A'}</div>
          </div>

          <div className="space-y-0.5">
            <span className="text-gray-400 text-[10px]">Average Monthly</span>
            <div className={`font-bold ${stats.avgMonthlyPct >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
              {stats.avgMonthlyPct >= 0 ? '+' : ''}{stats.avgMonthlyPct.toFixed(2)}%
            </div>
            <div className="text-[10px] text-gray-400">{stats.activeMonthsCount} Active Months</div>
          </div>

          <div className="space-y-0.5">
            <span className="text-gray-400 text-[10px]">% Profitable Months</span>
            <div className="text-cyan-400 font-bold">
              {stats.winRate.toFixed(1)}%
            </div>
            <div className="text-[10px] text-gray-400">Monthly Win Ratio</div>
          </div>
        </div>
      )}

      {/* Color-Coded Heatmap Grid */}
      <div className="overflow-x-auto border border-[#2a2e39] rounded-lg">
        <table className="w-full text-center text-xs border-collapse">
          <thead>
            <tr className="bg-[#181c27] text-gray-400 text-[11px] border-b border-[#2a2e39]">
              <th className="p-2.5 font-bold text-gray-300 w-16">Year</th>
              {MONTH_NAMES.map((m) => (
                <th key={m} className="p-2.5 font-semibold text-gray-400">
                  {m}
                </th>
              ))}
              <th className="p-2.5 font-bold text-cyan-400 bg-[#1e222d]/60 w-20 border-l border-[#2a2e39]">YTD</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#2a2e39]/60">
            {monthlyReturns.map((row) => (
              <tr key={row.year} className="hover:bg-[#181c27]/50 transition-colors">
                <td className="p-2.5 font-bold text-white bg-[#181c27]/40">{row.year}</td>
                {row.months.map((mVal, mIdx) => {
                  const style = getCellColorStyle(mVal);
                  return (
                    <td
                      key={mIdx}
                      style={{ backgroundColor: style.backgroundColor }}
                      className={`p-2 transition-all hover:scale-[1.03] cursor-pointer ${style.textColor}`}
                      title={
                        mVal !== null
                          ? `${MONTH_NAMES[mIdx]} ${row.year}: ${mVal >= 0 ? '+' : ''}${mVal}% (₹${Math.round((mVal / 100) * strategyParams.initialCapital).toLocaleString('en-IN')})`
                          : 'No Trading Data'
                      }
                    >
                      {formatVal(mVal)}
                    </td>
                  );
                })}

                {/* YTD Total Column */}
                <td
                  className={`p-2.5 font-bold border-l border-[#2a2e39] bg-[#1e222d]/70 ${
                    row.totalYearPct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                  }`}
                >
                  {formatVal(row.totalYearPct)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Heatmap Scale Legend */}
      <div className="flex flex-wrap items-center justify-between text-[11px] text-gray-400 pt-1 border-t border-[#2a2e39]/50 font-sans">
        <span className="text-[10px]">Color Intensity Scale:</span>
        <div className="flex items-center gap-1 font-mono text-[10px]">
          <span className="text-rose-400 font-bold">&le; -5.0%</span>
          <div className="flex h-3.5 w-32 rounded overflow-hidden border border-[#2a2e39]">
            <div className="w-1/5 bg-rose-600/80" />
            <div className="w-1/5 bg-rose-500/40" />
            <div className="w-1/5 bg-[#2a2e39]" />
            <div className="w-1/5 bg-emerald-500/40" />
            <div className="w-1/5 bg-emerald-600/80" />
          </div>
          <span className="text-emerald-400 font-bold">&ge; +5.0%</span>
        </div>
      </div>
    </div>
  );
};
