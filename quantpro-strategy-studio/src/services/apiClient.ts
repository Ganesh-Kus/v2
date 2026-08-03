import { ApiResponse } from './protocol';

export class ApiClient {
  private baseUrl: string;

  constructor(baseUrl: string = '') {
    this.baseUrl = baseUrl;
  }

  public async get<T>(endpoint: string, params?: Record<string, string | number>): Promise<T> {
    let url = `${this.baseUrl}${endpoint}`;
    if (params) {
      const searchParams = new URLSearchParams();
      Object.entries(params).forEach(([key, val]) => {
        if (val !== undefined && val !== null) {
          searchParams.append(key, String(val));
        }
      });
      const queryString = searchParams.toString();
      if (queryString) {
        url += `?${queryString}`;
      }
    }

    try {
      const response = await fetch(url, {
        method: 'GET',
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'application/json',
        },
      });

      if (!response.ok) {
        throw new Error(`HTTP Error ${response.status}: ${response.statusText}`);
      }

      const body: ApiResponse<T> = await response.json();

      // Support both standardized protocol envelopes { success, data } and raw responses
      if (body && typeof body === 'object' && 'success' in body) {
        if (!body.success) {
          throw new Error(body.error?.message || 'API request returned unsuccessful status');
        }
        return body.data as T;
      }

      return body as unknown as T;
    } catch (err: any) {
      console.warn(`[ApiClient] GET ${endpoint} failed:`, err.message);
      throw err;
    }
  }

  public async post<T>(endpoint: string, payload: any): Promise<T> {
    const url = `${this.baseUrl}${endpoint}`;

    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'application/json',
        },
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
        throw new Error(`HTTP Error ${response.status}: ${response.statusText}`);
      }

      const body: ApiResponse<T> = await response.json();

      if (body && typeof body === 'object' && 'success' in body) {
        if (!body.success) {
          throw new Error(body.error?.message || 'API request returned unsuccessful status');
        }
        return body.data as T;
      }

      return body as unknown as T;
    } catch (err: any) {
      console.warn(`[ApiClient] POST ${endpoint} failed:`, err.message);
      throw err;
    }
  }
}

export const defaultApiClient = new ApiClient();
