import { Router } from 'express';
import { MarketController } from '../controllers/marketController';
import { BacktestController } from '../controllers/backtestController';
import { defaultMarketDataService } from '../services/marketDataService';
import { defaultBacktestService } from '../services/backtestService';

export function createApiRouter(
  marketService = defaultMarketDataService,
  backtestService = defaultBacktestService
): Router {
  const router = Router();

  const marketController = new MarketController(marketService);
  const backtestController = new BacktestController(backtestService);

  // Protocol Health Endpoint
  router.get('/health', (req, res) => {
    res.json({
      success: true,
      data: { status: 'healthy', version: '1.0.0', service: 'QuantPro API Gateway' },
      timestamp: new Date().toISOString(),
    });
  });

  // Market Data Endpoints
  router.get('/symbols', marketController.getSymbols);
  router.get('/watchlist', marketController.getWatchlist);
  router.get('/market-data', marketController.getMarketData);
  router.get('/orderbook', marketController.getOrderBook);

  // Strategy Backtest Endpoint
  router.post('/backtest', backtestController.executeBacktest);

  return router;
}

export const apiRouter = createApiRouter();
