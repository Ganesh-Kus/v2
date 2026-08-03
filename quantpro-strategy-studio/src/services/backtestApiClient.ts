import { IBacktestProvider } from './interfaces';
import { RestBacktestProvider } from './providers/RestBacktestProvider';

export type IBacktestApiClient = IBacktestProvider;
export const RestBacktestApiClient = RestBacktestProvider;
export const backtestApiClient = new RestBacktestProvider();
