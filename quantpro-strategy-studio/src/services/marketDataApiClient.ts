import { IMarketDataProvider } from './interfaces';
import { RestMarketDataProvider } from './providers/RestMarketDataProvider';

export type IMarketDataApiClient = IMarketDataProvider;
export const RestMarketDataApiClient = RestMarketDataProvider;
export const marketDataApiClient = new RestMarketDataProvider();
