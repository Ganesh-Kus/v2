import { BacktestResult, Candle, StrategyParams, SymbolInfo } from '../../src/types';
import { runBacktest } from '../../src/utils/backtestEngine';

export interface IBacktestService {
  executeBacktest(
    candles: Candle[],
    params: StrategyParams,
    symbolInfo: SymbolInfo
  ): Promise<BacktestResult>;
}

/**
 * Pluggable Backtest Execution Service.
 * Can be swapped with external backtesting engines (Python / Rust / C++)
 */
export class QuantBacktestService implements IBacktestService {
  async executeBacktest(
    candles: Candle[],
    params: StrategyParams,
    symbolInfo: SymbolInfo
  ): Promise<BacktestResult> {
    return runBacktest(candles, params, symbolInfo);
  }
}

export const defaultBacktestService: IBacktestService = new QuantBacktestService();
