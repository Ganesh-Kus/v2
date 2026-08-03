import { IBacktestProvider, IMarketDataProvider, IQuantApiProvider, ProviderMode } from './interfaces';
import { RestMarketDataProvider } from './providers/RestMarketDataProvider';
import { MockMarketDataProvider } from './providers/MockMarketDataProvider';
import { WebSocketMarketDataProvider } from './providers/WebSocketMarketDataProvider';
import { RestBacktestProvider } from './providers/RestBacktestProvider';
import { LocalBacktestProvider } from './providers/LocalBacktestProvider';

export * from './interfaces';
export * from './protocol';
export * from './apiClient';
export * from './providers/RestMarketDataProvider';
export * from './providers/MockMarketDataProvider';
export * from './providers/WebSocketMarketDataProvider';
export * from './providers/RestBacktestProvider';
export * from './providers/LocalBacktestProvider';

/**
 * Unified Quant API Service Container using the Provider Pattern.
 * Completely decouples UI/business logic components from transport/backend implementations.
 * Switch providers dynamically via setMode('REST' | 'MOCK' | 'WEBSOCKET') or setMarketDataProvider().
 */
export class QuantApiProviderContainer implements IQuantApiProvider {
  private _mode: ProviderMode = 'REST';
  public marketData: IMarketDataProvider;
  public backtest: IBacktestProvider;

  constructor(initialMode: ProviderMode = 'REST') {
    this._mode = initialMode;
    this.marketData = this.createMarketDataProvider(initialMode);
    this.backtest = this.createBacktestProvider(initialMode);
  }

  get mode(): ProviderMode {
    return this._mode;
  }

  public setMode(mode: ProviderMode): void {
    this._mode = mode;
    this.marketData = this.createMarketDataProvider(mode);
    this.backtest = this.createBacktestProvider(mode);
    console.info(`[QuantApiProvider] Switched API Provider mode to: ${mode}`);
  }

  public setMarketDataProvider(provider: IMarketDataProvider): void {
    this.marketData = provider;
  }

  public setBacktestProvider(provider: IBacktestProvider): void {
    this.backtest = provider;
  }

  private createMarketDataProvider(mode: ProviderMode): IMarketDataProvider {
    switch (mode) {
      case 'WEBSOCKET':
        return new WebSocketMarketDataProvider();
      case 'MOCK':
        return new MockMarketDataProvider();
      case 'REST':
      default:
        return new RestMarketDataProvider();
    }
  }

  private createBacktestProvider(mode: ProviderMode): IBacktestProvider {
    switch (mode) {
      case 'MOCK':
        return new LocalBacktestProvider();
      case 'REST':
      case 'WEBSOCKET':
      default:
        return new RestBacktestProvider();
    }
  }
}

/**
 * Singleton instance exposed for application components.
 * UI components simply invoke `apiService.marketData` and `apiService.backtest`.
 */
export const apiService: IQuantApiProvider = new QuantApiProviderContainer('REST');
