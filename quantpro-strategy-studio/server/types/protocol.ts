import { Candle, OrderBook, StrategyParams, SymbolInfo, Timeframe, WatchlistItem, BacktestResult } from '../../src/types';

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

export interface MarketDataQuery {
  symbol?: string;
  timeframe?: Timeframe;
  count?: number;
}

export interface MarketDataResponseData {
  symbolInfo: SymbolInfo;
  timeframe: Timeframe;
  candles: Candle[];
}

export interface BacktestRequestBody {
  candles: Candle[];
  params: StrategyParams;
  symbolInfo: SymbolInfo;
}
