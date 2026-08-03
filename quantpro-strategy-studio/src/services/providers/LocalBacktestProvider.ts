import { BacktestResult, Candle, StrategyParams, SymbolInfo } from '../../types';
import { runBacktest as runClientEngine } from '../../utils/backtestEngine';
import { IBacktestProvider } from '../interfaces';

export class LocalBacktestProvider implements IBacktestProvider {
  readonly name = 'Local Client-Side Backtest Engine Provider';

  async runBacktest(
    candles: Candle[],
    params: StrategyParams,
    symbolInfo: SymbolInfo
  ): Promise<BacktestResult> {
    return Promise.resolve(runClientEngine(candles, params, symbolInfo));
  }
}
