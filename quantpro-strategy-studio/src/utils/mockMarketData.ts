import { Candle, SymbolInfo, Timeframe, WatchlistItem } from '../types';

export const INDIAN_SYMBOLS: SymbolInfo[] = [
  {
    symbol: 'NIFTY26JANFUT',
    name: 'NIFTY 50 Futures',
    type: 'INDEX_FUT',
    exchange: 'NSE',
    tickSize: 0.05,
    lotSize: 25,
    basePrice: 24250.0,
    sector: 'Index',
  },
  {
    symbol: 'BANKNIFTY26JANFUT',
    name: 'BANK NIFTY Futures',
    type: 'INDEX_FUT',
    exchange: 'NSE',
    tickSize: 0.05,
    lotSize: 15,
    basePrice: 52180.0,
    sector: 'Banking Index',
  },
  {
    symbol: 'FINNIFTY26JANFUT',
    name: 'NIFTY Financial Services Fut',
    type: 'INDEX_FUT',
    exchange: 'NSE',
    tickSize: 0.05,
    lotSize: 25,
    basePrice: 23640.0,
    sector: 'Financials Index',
  },
  {
    symbol: 'SENSEX26JANFUT',
    name: 'BSE SENSEX Futures',
    type: 'INDEX_FUT',
    exchange: 'BSE',
    tickSize: 0.05,
    lotSize: 10,
    basePrice: 79850.0,
    sector: 'BSE Benchmark Index',
  },
  {
    symbol: 'RELIANCE',
    name: 'Reliance Industries Ltd',
    type: 'EQUITY',
    exchange: 'NSE',
    tickSize: 0.05,
    lotSize: 250,
    basePrice: 1285.0,
    sector: 'Oil & Gas / Conglomerate',
  },
  {
    symbol: 'HDFCBANK',
    name: 'HDFC Bank Ltd',
    type: 'EQUITY',
    exchange: 'NSE',
    tickSize: 0.05,
    lotSize: 550,
    basePrice: 1720.0,
    sector: 'Private Banking',
  },
  {
    symbol: 'TATASTEEL',
    name: 'Tata Steel Ltd',
    type: 'EQUITY',
    exchange: 'NSE',
    tickSize: 0.05,
    lotSize: 5500,
    basePrice: 154.5,
    sector: 'Metals & Mining',
  },
  {
    symbol: 'CRUDEOIL26JANFUT',
    name: 'MCX Crude Oil Futures',
    type: 'COMMODITY',
    exchange: 'MCX',
    tickSize: 1.0,
    lotSize: 100,
    basePrice: 6240.0,
    sector: 'Energy Commodities',
  },
];

export function generateHistoricalCandles(
  symbolInfo: SymbolInfo,
  timeframe: Timeframe = '5m',
  count = 300
): Candle[] {
  const candles: Candle[] = [];

  // Determine bar interval in seconds
  let intervalSeconds = 300; // 5m default
  if (timeframe === '1m') intervalSeconds = 60;
  if (timeframe === '3m') intervalSeconds = 180;
  if (timeframe === '5m') intervalSeconds = 300;
  if (timeframe === '15m') intervalSeconds = 900;
  if (timeframe === '1h') intervalSeconds = 3600;
  if (timeframe === '1D') intervalSeconds = 86400;

  const nowSeconds = Math.floor(Date.now() / 1000);
  let startTime = nowSeconds - count * intervalSeconds;

  let currentPrice = symbolInfo.basePrice;
  const volatility = symbolInfo.basePrice * 0.0012; // 0.12% per bar volatility

  let trend = 0; // Current trend bias

  for (let i = 0; i < count; i++) {
    // Random trend shifts every 30-50 bars
    if (i % 35 === 0) {
      trend = (Math.random() - 0.48) * 0.002;
    }

    const shock = (Math.random() - 0.49) * volatility;
    const open = currentPrice;
    const close = parseFloat((open + shock + open * trend).toFixed(2));

    const high = parseFloat((Math.max(open, close) + Math.random() * volatility * 0.8).toFixed(2));
    const low = parseFloat((Math.min(open, close) - Math.random() * volatility * 0.8).toFixed(2));

    const volume = Math.floor(5000 + Math.random() * 25000 * (1 + Math.abs(shock / volatility)));

    candles.push({
      time: startTime,
      open,
      high,
      low,
      close,
      volume,
      dateStr: formatDateStr(startTime),
    });

    currentPrice = close;
    startTime += intervalSeconds;
  }

  return candles;
}

export function generateInitialWatchlist(): WatchlistItem[] {
  return INDIAN_SYMBOLS.map((s) => {
    const change = parseFloat(((Math.random() - 0.48) * (s.basePrice * 0.015)).toFixed(2));
    const pChange = parseFloat(((change / s.basePrice) * 100).toFixed(2));
    const ltp = parseFloat((s.basePrice + change).toFixed(2));

    return {
      symbol: s.symbol,
      name: s.name,
      ltp,
      change,
      pChange,
      high: parseFloat((ltp + Math.random() * (s.basePrice * 0.008)).toFixed(2)),
      low: parseFloat((ltp - Math.random() * (s.basePrice * 0.008)).toFixed(2)),
      volume: Math.floor(100000 + Math.random() * 900000),
      lotSize: s.lotSize,
      exchange: s.exchange,
      type: s.type,
    };
  });
}

export function generateOrderBook(ltp: number, tickSize: number) {
  const bids = [];
  const asks = [];

  let totalBidQty = 0;
  let totalAskQty = 0;

  for (let i = 1; i <= 5; i++) {
    const bidPrice = parseFloat((ltp - i * tickSize).toFixed(2));
    const bidQty = Math.floor(200 + Math.random() * 1500) * 25;
    const bidOrders = Math.floor(1 + Math.random() * 12);

    bids.push({ price: bidPrice, qty: bidQty, orders: bidOrders });
    totalBidQty += bidQty;

    const askPrice = parseFloat((ltp + i * tickSize).toFixed(2));
    const askQty = Math.floor(200 + Math.random() * 1500) * 25;
    const askOrders = Math.floor(1 + Math.random() * 12);

    asks.push({ price: askPrice, qty: askQty, orders: askOrders });
    totalAskQty += askQty;
  }

  return { bids, asks, totalBidQty, totalAskQty };
}

function formatDateStr(timestampSeconds: number): string {
  const d = new Date(timestampSeconds * 1000);
  return d.toISOString().replace('T', ' ').substring(0, 16);
}
