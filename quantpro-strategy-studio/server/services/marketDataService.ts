import { Candle, OrderBook, SymbolInfo, Timeframe, WatchlistItem } from '../../src/types';
import {
  generateHistoricalCandles,
  generateInitialWatchlist,
  generateOrderBook,
  INDIAN_SYMBOLS,
} from '../../src/utils/mockMarketData';
import { MarketDataResponseData } from '../types/protocol';

export interface IMarketDataService {
  getSymbols(): Promise<SymbolInfo[]>;
  getWatchlist(): Promise<WatchlistItem[]>;
  getMarketData(symbolKey: string, timeframe: Timeframe, count: number): Promise<MarketDataResponseData>;
  getOrderBook(symbolKey: string): Promise<OrderBook>;
}

/**
 * Pluggable Market Data Service.
 * Can be easily swapped with real broker API (e.g. Zerodha / Dhan / Interactive Brokers)
 */
export class PluggableMarketDataService implements IMarketDataService {
  async getSymbols(): Promise<SymbolInfo[]> {
    return INDIAN_SYMBOLS;
  }

  async getWatchlist(): Promise<WatchlistItem[]> {
    return generateInitialWatchlist();
  }

  async getMarketData(
    symbolKey: string,
    timeframe: Timeframe,
    count: number
  ): Promise<MarketDataResponseData> {
    const symbolInfo =
      INDIAN_SYMBOLS.find((s) => s.symbol === symbolKey) || INDIAN_SYMBOLS[0];

    const candles = generateHistoricalCandles(symbolInfo, timeframe, count);

    return {
      symbolInfo,
      timeframe,
      candles,
    };
  }

  async getOrderBook(symbolKey: string): Promise<OrderBook> {
    const symbolInfo =
      INDIAN_SYMBOLS.find((s) => s.symbol === symbolKey) || INDIAN_SYMBOLS[0];
    return generateOrderBook(symbolInfo.basePrice, symbolInfo.tickSize);
  }
}

export const defaultMarketDataService: IMarketDataService = new PluggableMarketDataService();
