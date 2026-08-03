import { Candle } from '../types';

export interface IndicatorResultPoint {
  time: number;
  alma?: number;
  utBotStop?: number;
  utBotSignal?: 'BUY' | 'SELL' | null;
  gainzBasis?: number;
  gainzUpper?: number;
  gainzLower?: number;
  gainzSignal?: 'BUY' | 'SELL' | null;
  supertrend?: number;
  supertrendDir?: 1 | -1; // 1 = bullish, -1 = bearish
  emaFast?: number;
  emaSlow?: number;
  rsi?: number;
  macdLine?: number;
  macdSignal?: number;
  macdHist?: number;
}

// 1. Arnaud Legoux Moving Average (ALMA)
export function calculateALMA(
  candles: Candle[],
  windowSize = 9,
  sigma = 6,
  offset = 0.85
): { time: number; value: number }[] {
  const result: { time: number; value: number }[] = [];
  if (candles.length < windowSize) return result;

  const m = Math.floor(offset * (windowSize - 1));
  const s = windowSize / sigma;

  // Pre-calculate weights
  const weights: number[] = new Array(windowSize);
  let weightSum = 0;
  for (let i = 0; i < windowSize; i++) {
    const w = Math.exp(-((i - m) * (i - m)) / (2 * s * s));
    weights[i] = w;
    weightSum += w;
  }

  for (let i = 0; i < candles.length; i++) {
    if (i < windowSize - 1) continue;

    let normSum = 0;
    for (let j = 0; j < windowSize; j++) {
      const candleIdx = i - windowSize + 1 + j;
      normSum += candles[candleIdx].close * weights[j];
    }
    const almaVal = normSum / weightSum;
    result.push({ time: candles[i].time, value: parseFloat(almaVal.toFixed(2)) });
  }

  return result;
}

// Helper: Average True Range (ATR)
export function calculateATR(candles: Candle[], period = 10): number[] {
  const trs: number[] = [];
  for (let i = 0; i < candles.length; i++) {
    if (i === 0) {
      trs.push(candles[i].high - candles[i].low);
    } else {
      const tr1 = candles[i].high - candles[i].low;
      const tr2 = Math.abs(candles[i].high - candles[i - 1].close);
      const tr3 = Math.abs(candles[i].low - candles[i - 1].close);
      trs.push(Math.max(tr1, tr2, tr3));
    }
  }

  const atr: number[] = new Array(candles.length).fill(0);
  if (candles.length < period) return atr;

  let sum = 0;
  for (let i = 0; i < period; i++) sum += trs[i];
  atr[period - 1] = sum / period;

  for (let i = period; i < candles.length; i++) {
    atr[i] = (atr[i - 1] * (period - 1) + trs[i]) / period;
  }

  return atr;
}

// 2. UT Bot Indicator
export interface UTBotPoint {
  time: number;
  stop: number;
  signal: 'BUY' | 'SELL' | null;
}

export function calculateUTBot(
  candles: Candle[],
  keyValue = 2,
  atrPeriod = 10
): UTBotPoint[] {
  const result: UTBotPoint[] = [];
  if (candles.length < atrPeriod + 1) return result;

  const atr = calculateATR(candles, atrPeriod);
  let pos = 0; // 1 for long, -1 for short
  let prevTrailingStop = 0;

  for (let i = 0; i < candles.length; i++) {
    const c = candles[i];
    const nLoss = keyValue * atr[i];

    let trailingStop = prevTrailingStop;

    if (i >= atrPeriod) {
      const prevClose = candles[i - 1].close;

      if (c.close > prevTrailingStop && prevClose > prevTrailingStop) {
        trailingStop = Math.max(prevTrailingStop, c.close - nLoss);
      } else if (c.close < prevTrailingStop && prevClose < prevTrailingStop) {
        trailingStop = Math.min(prevTrailingStop, c.close + nLoss);
      } else if (c.close > prevTrailingStop) {
        trailingStop = c.close - nLoss;
      } else {
        trailingStop = c.close + nLoss;
      }

      let signal: 'BUY' | 'SELL' | null = null;
      if (c.close > trailingStop && pos !== 1) {
        pos = 1;
        signal = 'BUY';
      } else if (c.close < trailingStop && pos !== -1) {
        pos = -1;
        signal = 'SELL';
      }

      result.push({
        time: c.time,
        stop: parseFloat(trailingStop.toFixed(2)),
        signal,
      });

      prevTrailingStop = trailingStop;
    }
  }

  return result;
}

// Helper: Exponential Moving Average (EMA)
export function calculateEMA(candles: Candle[], period: number): { time: number; value: number }[] {
  const result: { time: number; value: number }[] = [];
  if (candles.length < period) return result;

  const k = 2 / (period + 1);
  let sum = 0;
  for (let i = 0; i < period; i++) sum += candles[i].close;
  let prevEma = sum / period;

  result.push({ time: candles[period - 1].time, value: parseFloat(prevEma.toFixed(2)) });

  for (let i = period; i < candles.length; i++) {
    const ema = candles[i].close * k + prevEma * (1 - k);
    result.push({ time: candles[i].time, value: parseFloat(ema.toFixed(2)) });
    prevEma = ema;
  }

  return result;
}

// 3. GainzAlgo Quantitative Overlay
export interface GainzAlgoPoint {
  time: number;
  basis: number;
  upper: number;
  lower: number;
  signal: 'BUY' | 'SELL' | null;
}

export function calculateGainzAlgo(
  candles: Candle[],
  period = 20,
  multiplier = 1.5,
  sensitivity = 1.0
): GainzAlgoPoint[] {
  const result: GainzAlgoPoint[] = [];
  if (candles.length < period) return result;

  const atr = calculateATR(candles, period);
  const emaRes = calculateEMA(candles, period);
  const emaMap = new Map(emaRes.map((item) => [item.time, item.value]));

  let pos = 0;

  for (let i = 0; i < candles.length; i++) {
    const c = candles[i];
    const basis = emaMap.get(c.time);

    if (basis !== undefined) {
      const range = atr[i] * multiplier * sensitivity;
      const upper = basis + range;
      const lower = basis - range;

      let signal: 'BUY' | 'SELL' | null = null;

      if (c.close > upper && pos !== 1) {
        pos = 1;
        signal = 'BUY';
      } else if (c.close < lower && pos !== -1) {
        pos = -1;
        signal = 'SELL';
      }

      result.push({
        time: c.time,
        basis: parseFloat(basis.toFixed(2)),
        upper: parseFloat(upper.toFixed(2)),
        lower: parseFloat(lower.toFixed(2)),
        signal,
      });
    }
  }

  return result;
}

// 4. Supertrend
export interface SupertrendPoint {
  time: number;
  value: number;
  direction: 1 | -1; // 1 = Bullish, -1 = Bearish
}

export function calculateSupertrend(
  candles: Candle[],
  period = 10,
  multiplier = 3.0
): SupertrendPoint[] {
  const result: SupertrendPoint[] = [];
  if (candles.length < period) return result;

  const atr = calculateATR(candles, period);

  let prevUpper = 0;
  let prevLower = 0;
  let prevSupertrend = 0;
  let prevDir: 1 | -1 = 1;

  for (let i = 0; i < candles.length; i++) {
    const c = candles[i];
    if (i < period) continue;

    const hl2 = (c.high + c.low) / 2;
    const basicUpper = hl2 + multiplier * atr[i];
    const basicLower = hl2 - multiplier * atr[i];

    const prevClose = candles[i - 1].close;

    const upper = basicUpper < prevUpper || prevClose > prevUpper ? basicUpper : prevUpper;
    const lower = basicLower > prevLower || prevClose < prevLower ? basicLower : prevLower;

    let dir: 1 | -1 = prevDir;
    if (prevSupertrend === prevUpper) {
      dir = c.close > upper ? 1 : -1;
    } else {
      dir = c.close < lower ? -1 : 1;
    }

    const supertrendVal = dir === 1 ? lower : upper;

    result.push({
      time: c.time,
      value: parseFloat(supertrendVal.toFixed(2)),
      direction: dir,
    });

    prevUpper = upper;
    prevLower = lower;
    prevSupertrend = supertrendVal;
    prevDir = dir;
  }

  return result;
}

// 5. RSI
export function calculateRSI(candles: Candle[], period = 14): { time: number; value: number }[] {
  const result: { time: number; value: number }[] = [];
  if (candles.length <= period) return result;

  let gains = 0;
  let losses = 0;

  for (let i = 1; i <= period; i++) {
    const change = candles[i].close - candles[i - 1].close;
    if (change >= 0) gains += change;
    else losses += Math.abs(change);
  }

  let avgGain = gains / period;
  let avgLoss = losses / period;

  let rs = avgLoss === 0 ? 100 : avgGain / avgLoss;
  let rsi = 100 - 100 / (1 + rs);

  result.push({ time: candles[period].time, value: parseFloat(rsi.toFixed(2)) });

  for (let i = period + 1; i < candles.length; i++) {
    const change = candles[i].close - candles[i - 1].close;
    const gain = change >= 0 ? change : 0;
    const loss = change < 0 ? Math.abs(change) : 0;

    avgGain = (avgGain * (period - 1) + gain) / period;
    avgLoss = (avgLoss * (period - 1) + loss) / period;

    rs = avgLoss === 0 ? 100 : avgGain / avgLoss;
    rsi = 100 - 100 / (1 + rs);

    result.push({ time: candles[i].time, value: parseFloat(rsi.toFixed(2)) });
  }

  return result;
}

// 6. MACD
export interface MACDPoint {
  time: number;
  macd: number;
  signal: number;
  histogram: number;
}

export function calculateMACD(
  candles: Candle[],
  fastPeriod = 12,
  slowPeriod = 26,
  signalPeriod = 9
): MACDPoint[] {
  const result: MACDPoint[] = [];
  const fastEma = calculateEMA(candles, fastPeriod);
  const slowEma = calculateEMA(candles, slowPeriod);

  const slowMap = new Map(slowEma.map((i) => [i.time, i.value]));
  const macdSeries: { time: number; close: number }[] = [];

  fastEma.forEach((f) => {
    const sVal = slowMap.get(f.time);
    if (sVal !== undefined) {
      macdSeries.push({ time: f.time, close: f.value - sVal });
    }
  });

  if (macdSeries.length < signalPeriod) return result;

  // Convert macdSeries to candle format to pass to EMA
  const tempCandles: Candle[] = macdSeries.map((m) => ({
    time: m.time,
    open: m.close,
    high: m.close,
    low: m.close,
    close: m.close,
    volume: 0,
  }));

  const signalSeries = calculateEMA(tempCandles, signalPeriod);
  const signalMap = new Map(signalSeries.map((i) => [i.time, i.value]));

  macdSeries.forEach((m) => {
    const sigVal = signalMap.get(m.time);
    if (sigVal !== undefined) {
      const hist = m.close - sigVal;
      result.push({
        time: m.time,
        macd: parseFloat(m.close.toFixed(2)),
        signal: parseFloat(sigVal.toFixed(2)),
        histogram: parseFloat(hist.toFixed(2)),
      });
    }
  });

  return result;
}
