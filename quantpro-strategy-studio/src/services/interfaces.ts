import { Candle, OrderBook, StrategyParams, SymbolInfo, Timeframe, WatchlistItem, BacktestResult } from '../types';
import { MarketDataResponse } from './protocol';

export type ProviderMode = 'REST' | 'MOCK' | 'WEBSOCKET';

export interface IMarketDataProvider {
  readonly name: string;
  getSymbols(): Promise<SymbolInfo[]>;
  getWatchlist(): Promise<WatchlistItem[]>;
  getMarketData(symbol: string, timeframe: Timeframe, count?: number): Promise<MarketDataResponse>;
  getOrderBook(symbol: string): Promise<OrderBook>;
  
  // Optional streaming protocol interface for WebSocket / live push providers
  subscribeWatchlist?(callback: (watchlist: WatchlistItem[]) => void): () => void;
  subscribeOrderBook?(symbol: string, callback: (orderBook: OrderBook) => void): () => void;
}

export interface IBacktestProvider {
  readonly name: string;
  runBacktest(
    candles: Candle[],
    params: StrategyParams,
    symbolInfo: SymbolInfo
  ): Promise<BacktestResult>;
}

export interface IQuantApiProvider {
  readonly mode: ProviderMode;
  marketData: IMarketDataProvider;
  backtest: IBacktestProvider;
  setMode(mode: ProviderMode): void;
  setMarketDataProvider(provider: IMarketDataProvider): void;
  setBacktestProvider(provider: IBacktestProvider): void;
}
