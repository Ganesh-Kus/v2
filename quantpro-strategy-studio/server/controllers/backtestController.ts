import { Request, Response } from 'express';
import { IBacktestService } from '../services/backtestService';
import { ApiResponse, BacktestRequestBody } from '../types/protocol';

export class BacktestController {
  constructor(private backtestService: IBacktestService) {}

  public executeBacktest = async (req: Request, res: Response): Promise<void> => {
    try {
      const { candles, params, symbolInfo } = req.body as BacktestRequestBody;

      if (!params || !symbolInfo) {
        const response: ApiResponse = {
          success: false,
          error: {
            code: 'INVALID_PROTOCOL_BODY',
            message: 'Missing required strategy parameters or symbol metadata in request body.',
          },
          timestamp: new Date().toISOString(),
        };
        res.status(400).json(response);
        return;
      }

      const result = await this.backtestService.executeBacktest(
        candles || [],
        params,
        symbolInfo
      );

      const response: ApiResponse = {
        success: true,
        data: result,
        timestamp: new Date().toISOString(),
      };
      res.json(response);
    } catch (err: any) {
      const response: ApiResponse = {
        success: false,
        error: {
          code: 'BACKTEST_EXECUTION_ERROR',
          message: err.message || 'Backtest execution failed',
        },
        timestamp: new Date().toISOString(),
      };
      res.status(500).json(response);
    }
  };
}
