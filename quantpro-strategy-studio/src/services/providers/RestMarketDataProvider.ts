import { Candle, OrderBook, SymbolInfo, Timeframe, WatchlistItem } from '../../types';
import {
  generateHistoricalCandles,
  generateInitialWatchlist,
  generateOrderBook,
  INDIAN_SYMBOLS,
} from '../../utils/mockMarketData';
import { ApiClient, defaultApiClient } from '../apiClient';
import { IMarketDataProvider } from '../interfaces';
import { MarketDataResponse } from '../protocol';

export class RestMarketDataProvider implements IMarketDataProvider {
  readonly name = 'REST Market Data Provider';

  constructor(private client: ApiClient = defaultApiClient) {}

  async getSymbols(): Promise<SymbolInfo[]> {
    try {
      const res = await this.client.get<{ symbols: SymbolInfo[] }>('/api/symbols');
      return res.symbols;
    } catch {
      return INDIAN_SYMBOLS;
    }
  }

  async getWatchlist(): Promise<WatchlistItem[]> {
    try {
      const res = await this.client.get<{ watchlist: WatchlistItem[] }>('/api/watchlist');
      return res.watchlist;
    } catch {
      return generateInitialWatchlist();
    }
  }

  async getMarketData(
    symbol: string,
    timeframe: Timeframe,
    count: number = 350
  ): Promise<MarketDataResponse> {
    try {
      const res = await this.client.get<MarketDataResponse>('/api/market-data', {
        symbol,
        timeframe,
        count,
      });
      return res;
    } catch {
      const symbolInfo =
        INDIAN_SYMBOLS.find((s) => s.symbol === symbol) || INDIAN_SYMBOLS[0];
      const candles = generateHistoricalCandles(symbolInfo, timeframe, count);
      return { symbolInfo, timeframe, candles };
    }
  }

  async getOrderBook(symbol: string): Promise<OrderBook> {
    try {
      const res = await this.client.get<{ orderBook: OrderBook }>('/api/orderbook', { symbol });
      return res.orderBook;
    } catch {
      const symbolInfo =
        INDIAN_SYMBOLS.find((s) => s.symbol === symbol) || INDIAN_SYMBOLS[0];
      return generateOrderBook(symbolInfo.basePrice, symbolInfo.tickSize);
    }
  }
}
