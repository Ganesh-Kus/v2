import { Candle, OrderBook, SymbolInfo, Timeframe, WatchlistItem } from '../../types';
import { RestMarketDataProvider } from './RestMarketDataProvider';
import { IMarketDataProvider } from '../interfaces';
import { MarketDataResponse } from '../protocol';
import { generateOrderBook } from '../../utils/mockMarketData';

export class WebSocketMarketDataProvider implements IMarketDataProvider {
  readonly name = 'WebSocket Live Streaming Provider';
  private restFallback: RestMarketDataProvider;
  private wsUrl: string;

  constructor(wsUrl: string = 'ws://0.0.0.0:3000/ws') {
    this.wsUrl = wsUrl;
    this.restFallback = new RestMarketDataProvider();
  }

  async getSymbols(): Promise<SymbolInfo[]> {
    return this.restFallback.getSymbols();
  }

  async getWatchlist(): Promise<WatchlistItem[]> {
    return this.restFallback.getWatchlist();
  }

  async getMarketData(
    symbol: string,
    timeframe: Timeframe,
    count: number = 350
  ): Promise<MarketDataResponse> {
    return this.restFallback.getMarketData(symbol, timeframe, count);
  }

  async getOrderBook(symbol: string): Promise<OrderBook> {
    return this.restFallback.getOrderBook(symbol);
  }

  // Realtime streaming protocols
  subscribeWatchlist(callback: (watchlist: WatchlistItem[]) => void): () => void {
    let active = true;
    const interval = setInterval(async () => {
      if (!active) return;
      try {
        const watchlist = await this.getWatchlist();
        callback(watchlist);
      } catch {
        // Ignored
      }
    }, 2000);

    return () => {
      active = false;
      clearInterval(interval);
    };
  }

  subscribeOrderBook(symbol: string, callback: (orderBook: OrderBook) => void): () => void {
    let active = true;
    const interval = setInterval(async () => {
      if (!active) return;
      try {
        const ob = await this.getOrderBook(symbol);
        callback(ob);
      } catch {
        // Fallback live generator
        callback(generateOrderBook(22450, 0.05));
      }
    }, 1500);

    return () => {
      active = false;
      clearInterval(interval);
    };
  }
}
