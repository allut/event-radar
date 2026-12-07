import { StatusCodes } from 'http-status-codes';

/** A backend answer held as plain data, not a Playwright response, so any
 * worker's page can fulfill it after the page that fetched it has closed. */
export interface MemoizedResponse {
  status: number;
  /** Absent when the backend sent no Content-Type. */
  contentType?: string;
  body: Buffer;
}

export interface ResponseMemo {
  get(key: string): Promise<MemoizedResponse>;
}

/** Memoizes `load` per key for one prerender run (issue #726). Concurrent
 * requests for a key share one in-flight load. Only a 200 is kept: a non-OK
 * answer (a 429) or a failed load is handed to its waiters, then dropped so
 * the next request loads again. */
export function createResponseMemo(load: (key: string) => Promise<MemoizedResponse>): ResponseMemo {
  const entries = new Map<string, Promise<MemoizedResponse>>();
  return {
    get(key) {
      let entry = entries.get(key);
      if (entry === undefined) {
        entry = load(key);
        entries.set(key, entry);
        entry.then(
          (res) => {
            if (res.status !== StatusCodes.OK) entries.delete(key);
          },
          () => entries.delete(key),
        );
      }
      return entry;
    },
  };
}
