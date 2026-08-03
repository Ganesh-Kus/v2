import { Candle, OrderBook, SymbolInfo, Timeframe, WatchlistItem } from '../../types';
import {
  generateHistoricalCandles,
  generateInitialWatchlist,
  generateOrderBook,
  INDIAN_SYMBOLS,
} from '../../utils/mockMarketData';
import { IMarketDataProvider } from '../interfaces';
import { MarketDataResponse } from '../protocol';

export class MockMarketDataProvider implements IMarketDataProvider {
  readonly name = 'Local Mock Market Data Provider';

  async getSymbols(): Promise<SymbolInfo[]> {
    return Promise.resolve(INDIAN_SYMBOLS);
  }

  async getWatchlist(): Promise<WatchlistItem[]> {
    return Promise.resolve(generateInitialWatchlist());
  }

  async getMarketData(
    symbol: string,
    timeframe: Timeframe,
    count: number = 350
  ): Promise<MarketDataResponse> {
    const symbolInfo =
      INDIAN_SYMBOLS.find((s) => s.symbol === symbol) || INDIAN_SYMBOLS[0];
    const candles = generateHistoricalCandles(symbolInfo, timeframe, count);
    return Promise.resolve({ symbolInfo, timeframe, candles });
  }

  async getOrderBook(symbol: string): Promise<OrderBook> {
    const symbolInfo =
      INDIAN_SYMBOLS.find((s) => s.symbol === symbol) || INDIAN_SYMBOLS[0];
    return Promise.resolve(generateOrderBook(symbolInfo.basePrice, symbolInfo.tickSize));
  }
}
