import {
  Candle,
  EquityPoint,
  MonthlyReturn,
  PerformanceMetrics,
  StrategyParams,
  SymbolInfo,
  Trade,
} from '../types';
import {
  calculateALMA,
  calculateEMA,
  calculateGainzAlgo,
  calculateSupertrend,
  calculateUTBot,
} from './technicalIndicators';

export interface BacktestResult {
  trades: Trade[];
  equityCurve: EquityPoint[];
  metrics: PerformanceMetrics;
  monthlyReturns: MonthlyReturn[];
  pnlDistribution: { bin: string; count: number; isProfit: boolean }[];
  hourlyPerformance: { hour: string; pnl: number; winRate: number; trades: number }[];
  dailyPerformance: { day: string; pnl: number; winRate: number; trades: number }[];
}

export function calculateIndianCharges(
  turnover: number,
  side: 'LONG' | 'SHORT',
  isFutures = true
): number {
  // STT (Securities Transaction Tax): 0.02% on sell side for futures
  const stt = side === 'SHORT' ? turnover * 0.0002 : 0;
  // Exchange Turnover Charge (NSE): ~0.0019%
  const exchangeCharge = turnover * 0.000019;
  // SEBI turnover charge: ₹10 per crore
  const sebiCharge = turnover * 0.000001;
  // Stamp Duty: 0.002% on buy side
  const stampDuty = side === 'LONG' ? turnover * 0.00002 : 0;
  // Flat Brokerage (e.g., Zerodha/Dhan/AngelOne: ₹20 per executed order)
  const brokerage = 20;
  // GST: 18% on (Brokerage + Exchange Charge + SEBI)
  const gst = 0.18 * (brokerage + exchangeCharge + sebiCharge);

  return parseFloat((stt + exchangeCharge + sebiCharge + stampDuty + brokerage + gst).toFixed(2));
}

export function runBacktest(
  candles: Candle[],
  params: StrategyParams,
  symbolInfo: SymbolInfo
): BacktestResult {
  if (!candles || candles.length < 20) {
    return getEmptyBacktestResult(params.initialCapital);
  }

  const {
    strategyType,
    initialCapital,
    tradeMode,
    tradeSize,
    direction,
    stopLossType,
    stopLossValue,
    takeProfitType,
    takeProfitValue,
    trailingStop,
    trailingStopPct,
    commissionPerLot,
    slippagePoints,
    indicatorParams,
  } = params;

  // 1. Generate Signals based on Strategy Type
  const signals: { time: number; type: 'BUY' | 'SELL' | null }[] = new Array(candles.length)
    .fill(null)
    .map((_, i) => ({ time: candles[i].time, type: null }));

  if (strategyType === 'UT_BOT') {
    const utRes = calculateUTBot(
      candles,
      indicatorParams.utBotKeyValue || 2,
      indicatorParams.utBotAtrPeriod || 10
    );
    const map = new Map(utRes.map((u) => [u.time, u.signal]));
    signals.forEach((s) => {
      s.type = map.get(s.time) || null;
    });
  } else if (strategyType === 'GAINZ_ALGO') {
    const gRes = calculateGainzAlgo(
      candles,
      indicatorParams.gainzPeriod || 20,
      indicatorParams.gainzMultiplier || 1.5
    );
    const map = new Map(gRes.map((g) => [g.time, g.signal]));
    signals.forEach((s) => {
      s.type = map.get(s.time) || null;
    });
  } else if (strategyType === 'ALMA_CROSS') {
    const almaRes = calculateALMA(
      candles,
      indicatorParams.almaWindow || 9,
      indicatorParams.almaSigma || 6,
      indicatorParams.almaOffset || 0.85
    );
    const almaMap = new Map(almaRes.map((a) => [a.time, a.value]));

    for (let i = 1; i < candles.length; i++) {
      const currAlma = almaMap.get(candles[i].time);
      const prevAlma = almaMap.get(candles[i - 1].time);
      if (currAlma && prevAlma) {
        if (candles[i - 1].close < prevAlma && candles[i].close > currAlma) {
          signals[i].type = 'BUY';
        } else if (candles[i - 1].close > prevAlma && candles[i].close < currAlma) {
          signals[i].type = 'SELL';
        }
      }
    }
  } else if (strategyType === 'EMA_CROSS') {
    const fastEma = calculateEMA(candles, indicatorParams.emaFast || 9);
    const slowEma = calculateEMA(candles, indicatorParams.emaSlow || 21);
    const fastMap = new Map(fastEma.map((f) => [f.time, f.value]));
    const slowMap = new Map(slowEma.map((s) => [s.time, s.value]));

    for (let i = 1; i < candles.length; i++) {
      const currFast = fastMap.get(candles[i].time);
      const currSlow = slowMap.get(candles[i].time);
      const prevFast = fastMap.get(candles[i - 1].time);
      const prevSlow = slowMap.get(candles[i - 1].time);

      if (currFast && currSlow && prevFast && prevSlow) {
        if (prevFast <= prevSlow && currFast > currSlow) {
          signals[i].type = 'BUY';
        } else if (prevFast >= prevSlow && currFast < currSlow) {
          signals[i].type = 'SELL';
        }
      }
    }
  } else if (strategyType === 'SUPERTREND') {
    const stRes = calculateSupertrend(
      candles,
      indicatorParams.supertrendPeriod || 10,
      indicatorParams.supertrendMultiplier || 3.0
    );

    for (let i = 1; i < stRes.length; i++) {
      if (stRes[i - 1].direction === -1 && stRes[i].direction === 1) {
        const idx = candles.findIndex((c) => c.time === stRes[i].time);
        if (idx !== -1) signals[idx].type = 'BUY';
      } else if (stRes[i - 1].direction === 1 && stRes[i].direction === -1) {
        const idx = candles.findIndex((c) => c.time === stRes[i].time);
        if (idx !== -1) signals[idx].type = 'SELL';
      }
    }
  }

  // 2. Bar-by-bar Backtest Execution Engine
  const trades: Trade[] = [];
  const equityCurve: EquityPoint[] = [];

  let currentCapital = initialCapital;
  let peakCapital = initialCapital;

  let activeTrade: {
    symbol: string;
    side: 'LONG' | 'SHORT';
    entryTime: number;
    entryTimeStr: string;
    entryPrice: number;
    qty: number;
    lots: number;
    entryBarIndex: number;
    highestPrice: number;
    lowestPrice: number;
    stopLossPrice?: number;
    takeProfitPrice?: number;
    highestPnl: number;
    lowestPnl: number;
  } | null = null;

  equityCurve.push({
    time: candles[0].time,
    timeStr: formatDate(candles[0].time),
    equity: currentCapital,
    drawdown: 0,
    drawdownPct: 0,
    runup: 0,
  });

  for (let i = 0; i < candles.length; i++) {
    const candle = candles[i];
    const sig = signals[i].type;

    // Check active trade exits
    if (activeTrade) {
      // Track MFE / MAE
      if (candle.high > activeTrade.highestPrice) activeTrade.highestPrice = candle.high;
      if (candle.low < activeTrade.lowestPrice) activeTrade.lowestPrice = candle.low;

      const currentMfe =
        activeTrade.side === 'LONG'
          ? (activeTrade.highestPrice - activeTrade.entryPrice) * activeTrade.qty
          : (activeTrade.entryPrice - activeTrade.lowestPrice) * activeTrade.qty;

      const currentMae =
        activeTrade.side === 'LONG'
          ? (activeTrade.lowestPrice - activeTrade.entryPrice) * activeTrade.qty
          : (activeTrade.entryPrice - activeTrade.highestPrice) * activeTrade.qty;

      if (currentMfe > activeTrade.highestPnl) activeTrade.highestPnl = currentMfe;
      if (currentMae < activeTrade.lowestPnl) activeTrade.lowestPnl = currentMae;

      let exitReason: Trade['exitReason'] | null = null;
      let exitPrice = candle.close;

      // Trailing stop updates
      if (trailingStop && trailingStopPct > 0) {
        if (activeTrade.side === 'LONG') {
          const newTrailSl = activeTrade.highestPrice * (1 - trailingStopPct / 100);
          if (!activeTrade.stopLossPrice || newTrailSl > activeTrade.stopLossPrice) {
            activeTrade.stopLossPrice = newTrailSl;
          }
        } else {
          const newTrailSl = activeTrade.lowestPrice * (1 + trailingStopPct / 100);
          if (!activeTrade.stopLossPrice || newTrailSl < activeTrade.stopLossPrice) {
            activeTrade.stopLossPrice = newTrailSl;
          }
        }
      }

      // Check Stop Loss Trigger
      if (activeTrade.stopLossPrice) {
        if (activeTrade.side === 'LONG' && candle.low <= activeTrade.stopLossPrice) {
          exitReason = trailingStop ? 'TRAILING_STOP' : 'STOP_LOSS';
          exitPrice = activeTrade.stopLossPrice;
        } else if (activeTrade.side === 'SHORT' && candle.high >= activeTrade.stopLossPrice) {
          exitReason = trailingStop ? 'TRAILING_STOP' : 'STOP_LOSS';
          exitPrice = activeTrade.stopLossPrice;
        }
      }

      // Check Take Profit Trigger
      if (!exitReason && activeTrade.takeProfitPrice) {
        if (activeTrade.side === 'LONG' && candle.high >= activeTrade.takeProfitPrice) {
          exitReason = 'TAKE_PROFIT';
          exitPrice = activeTrade.takeProfitPrice;
        } else if (activeTrade.side === 'SHORT' && candle.low <= activeTrade.takeProfitPrice) {
          exitReason = 'TAKE_PROFIT';
          exitPrice = activeTrade.takeProfitPrice;
        }
      }

      // Check Signal Reversal Exit
      if (!exitReason && sig) {
        if (
          (activeTrade.side === 'LONG' && sig === 'SELL') ||
          (activeTrade.side === 'SHORT' && sig === 'BUY')
        ) {
          exitReason = 'SIGNAL_REVERSAL';
          // Execute exit at current candle open/close
          exitPrice = candle.open;
        }
      }

      // Force exit on last candle
      if (!exitReason && i === candles.length - 1) {
        exitReason = 'END_OF_DATA';
        exitPrice = candle.close;
      }

      // Execute Exit if triggered
      if (exitReason) {
        // Apply slippage on exit
        const slip = slippagePoints * (activeTrade.side === 'LONG' ? -1 : 1);
        const actualExitPrice = exitPrice + slip;

        const grossPnl =
          activeTrade.side === 'LONG'
            ? (actualExitPrice - activeTrade.entryPrice) * activeTrade.qty
            : (activeTrade.entryPrice - actualExitPrice) * activeTrade.qty;

        const entryTurnover = activeTrade.entryPrice * activeTrade.qty;
        const exitTurnover = actualExitPrice * activeTrade.qty;

        const entryCharges = calculateIndianCharges(entryTurnover, activeTrade.side);
        const exitCharges = calculateIndianCharges(
          exitTurnover,
          activeTrade.side === 'LONG' ? 'SHORT' : 'LONG'
        );
        const flatCommission = commissionPerLot * activeTrade.lots;

        const totalCharges = entryCharges + exitCharges + flatCommission;
        const netPnl = grossPnl - totalCharges;

        currentCapital += netPnl;
        if (currentCapital > peakCapital) peakCapital = currentCapital;

        const drawdown = peakCapital - currentCapital;
        const drawdownPct = (drawdown / peakCapital) * 100;

        trades.push({
          id: `TRD-${trades.length + 1}`,
          symbol: symbolInfo.symbol,
          side: activeTrade.side,
          entryTime: activeTrade.entryTime,
          entryTimeStr: activeTrade.entryTimeStr,
          entryPrice: parseFloat(activeTrade.entryPrice.toFixed(2)),
          exitTime: candle.time,
          exitTimeStr: formatDate(candle.time),
          exitPrice: parseFloat(actualExitPrice.toFixed(2)),
          qty: activeTrade.qty,
          lots: activeTrade.lots,
          grossPnl: parseFloat(grossPnl.toFixed(2)),
          netPnl: parseFloat(netPnl.toFixed(2)),
          pnlPct: parseFloat(((netPnl / (activeTrade.entryPrice * activeTrade.qty)) * 100).toFixed(2)),
          charges: parseFloat(totalCharges.toFixed(2)),
          exitReason,
          mfe: parseFloat(activeTrade.highestPnl.toFixed(2)),
          mae: parseFloat(activeTrade.lowestPnl.toFixed(2)),
          cumulativePnl: parseFloat((currentCapital - initialCapital).toFixed(2)),
          barsInTrade: i - activeTrade.entryBarIndex,
        });

        activeTrade = null;
      }
    }

    // Enter New Trade if no active trade
    if (!activeTrade && sig) {
      const wantLong = sig === 'BUY' && (direction === 'BOTH' || direction === 'LONG_ONLY');
      const wantShort = sig === 'SELL' && (direction === 'BOTH' || direction === 'SHORT_ONLY');

      if (wantLong || wantShort) {
        const side: 'LONG' | 'SHORT' = wantLong ? 'LONG' : 'SHORT';

        // Calculate Sizing
        let lots = 1;
        if (tradeMode === 'LOTS') {
          lots = Math.max(1, Math.round(tradeSize));
        } else if (tradeMode === 'FIXED_AMOUNT') {
          const qtyVal = tradeSize / candle.close;
          lots = Math.max(1, Math.floor(qtyVal / symbolInfo.lotSize));
        } else if (tradeMode === 'PERCENT_CAPITAL') {
          const capitalAllocated = (currentCapital * tradeSize) / 100;
          const qtyVal = capitalAllocated / candle.close;
          lots = Math.max(1, Math.floor(qtyVal / symbolInfo.lotSize));
        }

        const qty = lots * symbolInfo.lotSize;

        // Entry Slippage
        const slip = slippagePoints * (side === 'LONG' ? 1 : -1);
        const entryPrice = candle.close + slip;

        // Stop Loss & Take Profit Price Calculation
        let slPrice: number | undefined;
        let tpPrice: number | undefined;

        if (stopLossType === 'PERCENT' && stopLossValue > 0) {
          slPrice =
            side === 'LONG'
              ? entryPrice * (1 - stopLossValue / 100)
              : entryPrice * (1 + stopLossValue / 100);
        } else if (stopLossType === 'FIXED_POINTS' && stopLossValue > 0) {
          slPrice = side === 'LONG' ? entryPrice - stopLossValue : entryPrice + stopLossValue;
        }

        if (takeProfitType === 'PERCENT' && takeProfitValue > 0) {
          tpPrice =
            side === 'LONG'
              ? entryPrice * (1 + takeProfitValue / 100)
              : entryPrice * (1 - takeProfitValue / 100);
        } else if (takeProfitType === 'FIXED_POINTS' && takeProfitValue > 0) {
          tpPrice = side === 'LONG' ? entryPrice + takeProfitValue : entryPrice - takeProfitValue;
        } else if (takeProfitType === 'RR_RATIO' && takeProfitValue > 0 && slPrice) {
          const riskDist = Math.abs(entryPrice - slPrice);
          tpPrice = side === 'LONG' ? entryPrice + riskDist * takeProfitValue : entryPrice - riskDist * takeProfitValue;
        }

        activeTrade = {
          symbol: symbolInfo.symbol,
          side,
          entryTime: candle.time,
          entryTimeStr: formatDate(candle.time),
          entryPrice: parseFloat(entryPrice.toFixed(2)),
          qty,
          lots,
          entryBarIndex: i,
          highestPrice: candle.high,
          lowestPrice: candle.low,
          stopLossPrice: slPrice ? parseFloat(slPrice.toFixed(2)) : undefined,
          takeProfitPrice: tpPrice ? parseFloat(tpPrice.toFixed(2)) : undefined,
          highestPnl: 0,
          lowestPnl: 0,
        };
      }
    }

    // Equity curve point
    const currentDd = Math.max(0, peakCapital - currentCapital);
    const currentDdPct = (currentDd / peakCapital) * 100;
    const currentRunup = Math.max(0, currentCapital - initialCapital);

    equityCurve.push({
      time: candle.time,
      timeStr: formatDate(candle.time),
      equity: parseFloat(currentCapital.toFixed(2)),
      drawdown: parseFloat(currentDd.toFixed(2)),
      drawdownPct: parseFloat(currentDdPct.toFixed(2)),
      runup: parseFloat(currentRunup.toFixed(2)),
    });
  }

  // 3. Compute Metrics
  const metrics = calculatePerformanceMetrics(candles, trades, equityCurve, initialCapital);
  const monthlyReturns = calculateMonthlyMatrix(trades, initialCapital);
  const pnlDistribution = calculatePnlDistribution(trades);
  const { hourlyPerformance, dailyPerformance } = calculateTimePerformance(trades);

  return {
    trades,
    equityCurve,
    metrics,
    monthlyReturns,
    pnlDistribution,
    hourlyPerformance,
    dailyPerformance,
  };
}

function calculatePerformanceMetrics(
  candles: Candle[],
  trades: Trade[],
  equityCurve: EquityPoint[],
  initialCapital: number
): PerformanceMetrics {
  const totalTrades = trades.length;
  if (totalTrades === 0) {
    return getEmptyPerformanceMetrics(initialCapital);
  }

  const winningTradesList = trades.filter((t) => t.netPnl > 0);
  const losingTradesList = trades.filter((t) => t.netPnl < 0);
  const evenTradesList = trades.filter((t) => t.netPnl === 0);

  const winningTrades = winningTradesList.length;
  const losingTrades = losingTradesList.length;
  const evenTrades = evenTradesList.length;

  const winRate = parseFloat(((winningTrades / totalTrades) * 100).toFixed(2));

  const grossProfit = winningTradesList.reduce((acc, t) => acc + t.netPnl, 0);
  const grossLoss = Math.abs(losingTradesList.reduce((acc, t) => acc + t.netPnl, 0));

  const profitFactor =
    grossLoss === 0
      ? grossProfit > 0
        ? 99.99
        : 0
      : parseFloat((grossProfit / grossLoss).toFixed(2));

  const totalPnL = parseFloat(trades.reduce((acc, t) => acc + t.netPnl, 0).toFixed(2));
  const totalReturnPct = parseFloat(((totalPnL / initialCapital) * 100).toFixed(2));

  // Buy & Hold return
  const firstPrice = candles[0]?.close || 1;
  const lastPrice = candles[candles.length - 1]?.close || 1;
  const buyAndHoldReturnPct = parseFloat((((lastPrice - firstPrice) / firstPrice) * 100).toFixed(2));

  // Drawdown & Runup
  let maxDrawdown = 0;
  let maxDrawdownPct = 0;
  let maxEquityRunup = 0;
  let maxEquityRunupPct = 0;

  equityCurve.forEach((pt) => {
    if (pt.drawdown > maxDrawdown) maxDrawdown = pt.drawdown;
    if (pt.drawdownPct > maxDrawdownPct) maxDrawdownPct = pt.drawdownPct;
    if (pt.runup > maxEquityRunup) maxEquityRunup = pt.runup;
  });

  maxEquityRunupPct = parseFloat(((maxEquityRunup / initialCapital) * 100).toFixed(2));

  // Averages
  const avgTradePnL = parseFloat((totalPnL / totalTrades).toFixed(2));
  const avgTradePnLPct = parseFloat(((totalReturnPct / totalTrades)).toFixed(2));

  const avgWin = winningTrades > 0 ? parseFloat((grossProfit / winningTrades).toFixed(2)) : 0;
  const avgLoss = losingTrades > 0 ? parseFloat((grossLoss / losingTrades).toFixed(2)) : 0;
  const winLossRatio = avgLoss === 0 ? avgWin : parseFloat((avgWin / avgLoss).toFixed(2));

  // Largest
  const largestWin =
    winningTrades > 0 ? Math.max(...winningTradesList.map((t) => t.netPnl)) : 0;
  const largestLoss =
    losingTrades > 0 ? Math.min(...losingTradesList.map((t) => t.netPnl)) : 0;

  const totalBars = trades.reduce((acc, t) => acc + t.barsInTrade, 0);
  const avgBarsInTrade = parseFloat((totalBars / totalTrades).toFixed(1));

  const totalCommission = parseFloat(trades.reduce((acc, t) => acc + t.charges, 0).toFixed(2));

  // Streak counters
  let maxConsecutiveWins = 0;
  let maxConsecutiveLosses = 0;
  let currentWinStreak = 0;
  let currentLossStreak = 0;

  trades.forEach((t) => {
    if (t.netPnl > 0) {
      currentWinStreak++;
      currentLossStreak = 0;
      if (currentWinStreak > maxConsecutiveWins) maxConsecutiveWins = currentWinStreak;
    } else if (t.netPnl < 0) {
      currentLossStreak++;
      currentWinStreak = 0;
      if (currentLossStreak > maxConsecutiveLosses) maxConsecutiveLosses = currentLossStreak;
    }
  });

  // Sharpe / Sortino Ratio (annualized based on daily trade returns)
  const tradeReturns = trades.map((t) => t.netPnl / initialCapital);
  const meanReturn = tradeReturns.reduce((a, b) => a + b, 0) / (tradeReturns.length || 1);

  const variance =
    tradeReturns.reduce((acc, r) => acc + Math.pow(r - meanReturn, 2), 0) /
    (tradeReturns.length || 1);
  const stdDev = Math.sqrt(variance);

  const sharpeRatio =
    stdDev === 0 ? 0 : parseFloat(((meanReturn / stdDev) * Math.sqrt(252)).toFixed(2));

  // Downside deviation for Sortino
  const downsideReturns = tradeReturns.filter((r) => r < 0);
  const downsideVariance =
    downsideReturns.reduce((acc, r) => acc + Math.pow(r, 2), 0) /
    (downsideReturns.length || 1);
  const downsideStdDev = Math.sqrt(downsideVariance);

  const sortinoRatio =
    downsideStdDev === 0
      ? 0
      : parseFloat(((meanReturn / downsideStdDev) * Math.sqrt(252)).toFixed(2));

  const calmarRatio =
    maxDrawdownPct === 0 ? (totalReturnPct > 0 ? 99.99 : 0) : parseFloat((totalReturnPct / maxDrawdownPct).toFixed(2));

  // Omega Ratio (MAR = 0)
  const gainsSum = trades.filter((t) => t.netPnl > 0).reduce((acc, t) => acc + t.netPnl, 0);
  const lossesSum = trades.filter((t) => t.netPnl < 0).reduce((acc, t) => acc + Math.abs(t.netPnl), 0);
  const omegaRatio =
    lossesSum === 0 ? (gainsSum > 0 ? 99.99 : 0) : parseFloat((gainsSum / lossesSum).toFixed(2));

  const maxCapitalDeployed = Math.max(...trades.map((t) => t.entryPrice * t.qty), 0);
  const marginUsagePct = parseFloat(((maxCapitalDeployed / initialCapital) * 100).toFixed(1));

  return {
    totalPnL,
    totalReturnPct,
    buyAndHoldReturnPct,
    grossProfit: parseFloat(grossProfit.toFixed(2)),
    grossLoss: parseFloat(grossLoss.toFixed(2)),
    profitFactor,
    winRate,
    totalTrades,
    winningTrades,
    losingTrades,
    evenTrades,
    maxDrawdown: parseFloat(maxDrawdown.toFixed(2)),
    maxDrawdownPct: parseFloat(maxDrawdownPct.toFixed(2)),
    maxDrawdownDurationBars: 0,
    maxEquityRunup: parseFloat(maxEquityRunup.toFixed(2)),
    maxEquityRunupPct,
    sharpeRatio,
    sortinoRatio,
    calmarRatio,
    omegaRatio,
    avgTradePnL,
    avgTradePnLPct,
    avgWin,
    avgLoss,
    winLossRatio,
    largestWin: parseFloat(largestWin.toFixed(2)),
    largestLoss: parseFloat(largestLoss.toFixed(2)),
    avgBarsInTrade,
    totalCommission,
    maxConsecutiveWins,
    maxConsecutiveLosses,
    maxCapitalDeployed: parseFloat(maxCapitalDeployed.toFixed(2)),
    marginUsagePct,
  };
}

function calculateMonthlyMatrix(trades: Trade[], initialCapital: number): MonthlyReturn[] {
  const yearMap = new Map<number, number[]>(); // year -> 12 months array of PnL

  trades.forEach((t) => {
    const d = new Date(t.exitTime * 1000);
    const yr = d.getFullYear();
    const mo = d.getMonth(); // 0 to 11

    if (!yearMap.has(yr)) {
      yearMap.set(yr, new Array(12).fill(0));
    }

    const arr = yearMap.get(yr)!;
    arr[mo] += t.netPnl;
  });

  const matrix: MonthlyReturn[] = [];
  const sortedYears = Array.from(yearMap.keys()).sort((a, b) => b - a);

  sortedYears.forEach((yr) => {
    const pnlArr = yearMap.get(yr)!;
    const months = pnlArr.map((pnl) =>
      pnl === 0 ? null : parseFloat(((pnl / initialCapital) * 100).toFixed(2))
    );
    const totalPnl = pnlArr.reduce((a, b) => a + b, 0);
    const totalYearPct = parseFloat(((totalPnl / initialCapital) * 100).toFixed(2));

    matrix.push({
      year: yr,
      months,
      totalYearPct,
    });
  });

  return matrix;
}

function calculatePnlDistribution(
  trades: Trade[]
): { bin: string; count: number; isProfit: boolean }[] {
  if (trades.length === 0) return [];

  const pnls = trades.map((t) => t.netPnl);
  const minPnl = Math.min(...pnls);
  const maxPnl = Math.max(...pnls);

  const numBins = 8;
  const binSize = (maxPnl - minPnl) / numBins || 100;

  const bins: { bin: string; count: number; isProfit: boolean }[] = [];

  for (let i = 0; i < numBins; i++) {
    const low = minPnl + i * binSize;
    const high = low + binSize;
    const count = pnls.filter((p) => p >= low && (i === numBins - 1 ? p <= high : p < high)).length;

    const mid = (low + high) / 2;
    bins.push({
      bin: `₹${Math.round(low)} - ₹${Math.round(high)}`,
      count,
      isProfit: mid >= 0,
    });
  }

  return bins;
}

function calculateTimePerformance(trades: Trade[]): {
  hourlyPerformance: { hour: string; pnl: number; winRate: number; trades: number }[];
  dailyPerformance: { day: string; pnl: number; winRate: number; trades: number }[];
} {
  const hourMap = new Map<number, { pnl: number; wins: number; total: number }>();
  const dayMap = new Map<number, { pnl: number; wins: number; total: number }>();

  const days = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

  trades.forEach((t) => {
    const d = new Date(t.entryTime * 1000);
    const hr = d.getHours();
    const day = d.getDay();

    if (!hourMap.has(hr)) hourMap.set(hr, { pnl: 0, wins: 0, total: 0 });
    const hObj = hourMap.get(hr)!;
    hObj.pnl += t.netPnl;
    if (t.netPnl > 0) hObj.wins++;
    hObj.total++;

    if (!dayMap.has(day)) dayMap.set(day, { pnl: 0, wins: 0, total: 0 });
    const dObj = dayMap.get(day)!;
    dObj.pnl += t.netPnl;
    if (t.netPnl > 0) dObj.wins++;
    dObj.total++;
  });

  const hourlyPerformance = Array.from(hourMap.entries())
    .sort(([a], [b]) => a - b)
    .map(([hr, val]) => ({
      hour: `${hr}:00`,
      pnl: parseFloat(val.pnl.toFixed(2)),
      winRate: parseFloat(((val.wins / val.total) * 100).toFixed(1)),
      trades: val.total,
    }));

  const dailyPerformance = Array.from(dayMap.entries())
    .sort(([a], [b]) => a - b)
    .map(([dayIdx, val]) => ({
      day: days[dayIdx],
      pnl: parseFloat(val.pnl.toFixed(2)),
      winRate: parseFloat(((val.wins / val.total) * 100).toFixed(1)),
      trades: val.total,
    }));

  return { hourlyPerformance, dailyPerformance };
}

function formatDate(timestampInSeconds: number): string {
  const d = new Date(timestampInSeconds * 1000);
  const pad = (n: number) => (n < 10 ? '0' + n : n);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(
    d.getHours()
  )}:${pad(d.getMinutes())}`;
}

function getEmptyBacktestResult(initialCapital: number): BacktestResult {
  return {
    trades: [],
    equityCurve: [],
    metrics: getEmptyPerformanceMetrics(initialCapital),
    monthlyReturns: [],
    pnlDistribution: [],
    hourlyPerformance: [],
    dailyPerformance: [],
  };
}

function getEmptyPerformanceMetrics(initialCapital: number): PerformanceMetrics {
  return {
    totalPnL: 0,
    totalReturnPct: 0,
    buyAndHoldReturnPct: 0,
    grossProfit: 0,
    grossLoss: 0,
    profitFactor: 0,
    winRate: 0,
    totalTrades: 0,
    winningTrades: 0,
    losingTrades: 0,
    evenTrades: 0,
    maxDrawdown: 0,
    maxDrawdownPct: 0,
    maxDrawdownDurationBars: 0,
    maxEquityRunup: 0,
    maxEquityRunupPct: 0,
    sharpeRatio: 0,
    sortinoRatio: 0,
    calmarRatio: 0,
    omegaRatio: 0,
    avgTradePnL: 0,
    avgTradePnLPct: 0,
    avgWin: 0,
    avgLoss: 0,
    winLossRatio: 0,
    largestWin: 0,
    largestLoss: 0,
    avgBarsInTrade: 0,
    totalCommission: 0,
    maxConsecutiveWins: 0,
    maxConsecutiveLosses: 0,
    maxCapitalDeployed: 0,
    marginUsagePct: 0,
  };
}
