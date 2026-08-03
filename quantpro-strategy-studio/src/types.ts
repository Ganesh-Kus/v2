export type Timeframe = '1m' | '3m' | '5m' | '15m' | '1h' | '1D';

export type AssetType = 'INDEX_FUT' | 'STOCK_FUT' | 'EQUITY' | 'COMMODITY';

export interface SymbolInfo {
  symbol: string;
  name: string;
  type: AssetType;
  exchange: 'NSE' | 'MCX' | 'BSE';
  tickSize: number;
  lotSize: number;
  basePrice: number;
  sector: string;
}

export interface Candle {
  time: number; // Unix timestamp in seconds
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  dateStr?: string;
}

export interface IndicatorConfig {
  alma: {
    enabled: boolean;
    window: number;
    sigma: number;
    offset: number;
    color: string;
  };
  utBot: {
    enabled: boolean;
    keyValue: number; // ATR Multiplier
    atrPeriod: number;
    colorBuy: string;
    colorSell: string;
  };
  gainzAlgo: {
    enabled: boolean;
    period: number;
    multiplier: number;
    sensitivity: number;
    bandColor: string;
  };
  supertrend: {
    enabled: boolean;
    period: number;
    multiplier: number;
  };
  ema: {
    enabled: boolean;
    fastPeriod: number;
    slowPeriod: number;
    fastColor: string;
    slowColor: string;
  };
  rsi: {
    enabled: boolean;
    period: number;
    overbought: number;
    oversold: number;
  };
  macd: {
    enabled: boolean;
    fastPeriod: number;
    slowPeriod: number;
    signalPeriod: number;
  };
  volume: {
    enabled: boolean;
  };
}

export type StrategyType = 'UT_BOT' | 'GAINZ_ALGO' | 'ALMA_CROSS' | 'EMA_CROSS' | 'SUPERTREND';

export interface StrategyParams {
  strategyType: StrategyType;
  initialCapital: number;
  tradeMode: 'LOTS' | 'FIXED_AMOUNT' | 'PERCENT_CAPITAL';
  tradeSize: number; // number of lots or INR
  direction: 'BOTH' | 'LONG_ONLY' | 'SHORT_ONLY';
  stopLossType: 'PERCENT' | 'ATR' | 'FIXED_POINTS' | 'NONE';
  stopLossValue: number;
  takeProfitType: 'PERCENT' | 'RR_RATIO' | 'FIXED_POINTS' | 'NONE';
  takeProfitValue: number;
  trailingStop: boolean;
  trailingStopPct: number;
  commissionPerLot: number; // e.g. ₹40 flat
  slippagePoints: number; // e.g. 0.5 points
  indicatorParams: {
    almaWindow?: number;
    almaSigma?: number;
    almaOffset?: number;
    utBotKeyValue?: number;
    utBotAtrPeriod?: number;
    gainzPeriod?: number;
    gainzMultiplier?: number;
    supertrendPeriod?: number;
    supertrendMultiplier?: number;
    emaFast?: number;
    emaSlow?: number;
  };
}

export type TradeSide = 'LONG' | 'SHORT';

export interface Trade {
  id: string;
  symbol: string;
  side: TradeSide;
  entryTime: number;
  entryTimeStr: string;
  entryPrice: number;
  exitTime: number;
  exitTimeStr: string;
  exitPrice: number;
  qty: number;
  lots: number;
  grossPnl: number;
  netPnl: number;
  pnlPct: number;
  charges: number;
  exitReason: 'TAKE_PROFIT' | 'STOP_LOSS' | 'TRAILING_STOP' | 'SIGNAL_REVERSAL' | 'END_OF_DATA';
  mfe: number; // Max Favorable Excursion in ₹
  mae: number; // Max Adverse Excursion in ₹
  cumulativePnl: number;
  barsInTrade: number;
}

export interface EquityPoint {
  time: number;
  timeStr: string;
  equity: number;
  drawdown: number;
  drawdownPct: number;
  runup: number;
}

export interface PerformanceMetrics {
  totalPnL: number;
  totalReturnPct: number;
  buyAndHoldReturnPct: number;
  grossProfit: number;
  grossLoss: number;
  profitFactor: number;
  winRate: number;
  totalTrades: number;
  winningTrades: number;
  losingTrades: number;
  evenTrades: number;
  maxDrawdown: number;
  maxDrawdownPct: number;
  maxDrawdownDurationBars: number;
  maxEquityRunup: number;
  maxEquityRunupPct: number;
  sharpeRatio: number;
  sortinoRatio: number;
  calmarRatio: number;
  omegaRatio: number;
  avgTradePnL: number;
  avgTradePnLPct: number;
  avgWin: number;
  avgLoss: number;
  winLossRatio: number;
  largestWin: number;
  largestLoss: number;
  avgBarsInTrade: number;
  totalCommission: number;
  maxConsecutiveWins: number;
  maxConsecutiveLosses: number;
  maxCapitalDeployed: number;
  marginUsagePct: number;
}

export interface WatchlistItem {
  symbol: string;
  name: string;
  ltp: number;
  change: number;
  pChange: number;
  high: number;
  low: number;
  volume: number;
  lotSize: number;
  exchange: 'NSE' | 'MCX' | 'BSE';
  type: AssetType;
}

export interface MonthlyReturn {
  year: number;
  months: (number | null)[];
  totalYearPct: number;
}

export interface OrderBookEntry {
  price: number;
  orders: number;
  qty: number;
}

export interface OrderBook {
  bids: OrderBookEntry[];
  asks: OrderBookEntry[];
  totalBidQty: number;
  totalAskQty: number;
}

export interface BacktestResult {
  trades: Trade[];
  equityCurve: EquityPoint[];
  metrics: PerformanceMetrics;
  monthlyReturns: MonthlyReturn[];
  pnlDistribution: { bin: string; count: number; isProfit: boolean }[];
  hourlyPerformance: { hour: string; pnl: number; winRate: number; trades: number }[];
  dailyPerformance: { day: string; pnl: number; winRate: number; trades: number }[];
}
