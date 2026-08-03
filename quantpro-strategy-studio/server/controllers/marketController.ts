import { Request, Response } from 'express';
import { IMarketDataService } from '../services/marketDataService';
import { ApiResponse, MarketDataQuery } from '../types/protocol';
import { Timeframe } from '../../src/types';

export class MarketController {
  constructor(private marketService: IMarketDataService) {}

  public getSymbols = async (req: Request, res: Response): Promise<void> => {
    try {
      const symbols = await this.marketService.getSymbols();
      const response: ApiResponse = {
        success: true,
        data: { symbols },
        timestamp: new Date().toISOString(),
      };
      res.json(response);
    } catch (err: any) {
      const response: ApiResponse = {
        success: false,
        error: { code: 'FETCH_SYMBOLS_ERROR', message: err.message || 'Failed to fetch symbols' },
        timestamp: new Date().toISOString(),
      };
      res.status(500).json(response);
    }
  };

  public getWatchlist = async (req: Request, res: Response): Promise<void> => {
    try {
      const watchlist = await this.marketService.getWatchlist();
      const response: ApiResponse = {
        success: true,
        data: { watchlist },
        timestamp: new Date().toISOString(),
      };
      res.json(response);
    } catch (err: any) {
      const response: ApiResponse = {
        success: false,
        error: { code: 'FETCH_WATCHLIST_ERROR', message: err.message || 'Failed to fetch watchlist' },
        timestamp: new Date().toISOString(),
      };
      res.status(500).json(response);
    }
  };

  public getMarketData = async (req: Request, res: Response): Promise<void> => {
    try {
      const query = req.query as MarketDataQuery;
      const symbol = query.symbol || 'NIFTY26JANFUT';
      const timeframe = (query.timeframe as Timeframe) || '5m';
      const count = query.count ? parseInt(String(query.count), 10) : 350;

      const data = await this.marketService.getMarketData(symbol, timeframe, count);
      const response: ApiResponse = {
        success: true,
        data,
        timestamp: new Date().toISOString(),
      };
      res.json(response);
    } catch (err: any) {
      const response: ApiResponse = {
        success: false,
        error: { code: 'FETCH_MARKET_DATA_ERROR', message: err.message || 'Failed to fetch market data' },
        timestamp: new Date().toISOString(),
      };
      res.status(500).json(response);
    }
  };

  public getOrderBook = async (req: Request, res: Response): Promise<void> => {
    try {
      const symbol = (req.query.symbol as string) || 'NIFTY26JANFUT';
      const orderBook = await this.marketService.getOrderBook(symbol);
      const response: ApiResponse = {
        success: true,
        data: { orderBook },
        timestamp: new Date().toISOString(),
      };
      res.json(response);
    } catch (err: any) {
      const response: ApiResponse = {
        success: false,
        error: { code: 'FETCH_ORDERBOOK_ERROR', message: err.message || 'Failed to fetch orderbook' },
        timestamp: new Date().toISOString(),
      };
      res.status(500).json(response);
    }
  };
}
