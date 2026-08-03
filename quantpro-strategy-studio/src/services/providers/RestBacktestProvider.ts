import { BacktestResult, Candle, StrategyParams, SymbolInfo } from '../../types';
import { runBacktest as runClientEngine } from '../../utils/backtestEngine';
import { ApiClient, defaultApiClient } from '../apiClient';
import { IBacktestProvider } from '../interfaces';

export class RestBacktestProvider implements IBacktestProvider {
  readonly name = 'REST Backtest Engine Provider';

  constructor(private client: ApiClient = defaultApiClient) {}

  async runBacktest(
    candles: Candle[],
    params: StrategyParams,
    symbolInfo: SymbolInfo
  ): Promise<BacktestResult> {
    try {
      const result = await this.client.post<BacktestResult>('/api/backtest', {
        candles,
        params,
        symbolInfo,
      });
      return result;
    } catch (err) {
      console.warn('[RestBacktestProvider] REST backend backtest failed, utilizing local engine fallback', err);
      return runClientEngine(candles, params, symbolInfo);
    }
  }
}
