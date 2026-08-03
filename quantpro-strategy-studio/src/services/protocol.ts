import { Candle, OrderBook, StrategyParams, SymbolInfo, Timeframe, WatchlistItem, BacktestResult } from '../types';

export interface ApiError {
  code: string;
  message: string;
  details?: any;
}

export interface ApiResponse<T = any> {
  success: boolean;
  data?: T;
  error?: ApiError;
  timestamp: string;
}

export interface MarketDataResponse {
  symbolInfo: SymbolInfo;
  timeframe: Timeframe;
  candles: Candle[];
}
