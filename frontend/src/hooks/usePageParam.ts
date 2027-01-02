import { useCallback, useEffect, useRef } from 'react';
import { useSearchParams } from 'react-router-dom';
import { PAGE_QUERY_PARAM, PAGER_NAV_STATE } from '../constants/api';

/** Parses the raw `?page` value. Only a plain integer ≥ 2 is a real page:
 * `0`, negatives, non-integers and an explicit `1` are all malformed and
 * normalize to page 1 (with the param dropped) — page 1 omits it. */
export function parsePageParam(raw: string | null): { page: number; malformed: boolean } {
  if (raw === null) return { page: 1, malformed: false };
  if (/^[1-9]\d*$/.test(raw)) {
    const n = Number(raw);
    if (n >= 2 && Number.isSafeInteger(n)) return { page: n, malformed: false };
  }
  return { page: 1, malformed: true };
}

/** True when a router location's `state` marks it as a <Pager> link push. */
export function isPagerNavigation(state: unknown): boolean {
  return typeof state === 'object' && state !== null && PAGER_NAV_STATE in state;
}

export interface UsePageParamOptions {
  /** `{ name: defaultValue }` for the route's params: a param left at its
   * default is dropped from the URL by setListParams. A route whose own
   * serializer already omits defaults can skip this. */
  defaults?: Record<string, string>;
  /** The list's page param. A second paged list on one screen names its own. */
  pageParam?: string;
}

export type ListParamsUpdater = (params: URLSearchParams) => URLSearchParams;

/** URL state for a paged list (spec #551). Reads and normalizes `?page`
 * (a malformed value `replace`s to page 1 with the param dropped), and
 * returns `setListParams`, the single writer for every filter, sort, search
 * or tab param: it drops `page` and default-valued params, and lands as one
 * push (or nothing, when the list params would not change). */
export function usePageParam({ defaults, pageParam = PAGE_QUERY_PARAM }: UsePageParamOptions = {}): {
  page: number;
  /** True while a malformed `?page` is being replaced; nothing should fetch. */
  malformed: boolean;
  /** Returns whether it pushed (false when the list params would not change). */
  setListParams: (updater: ListParamsUpdater) => boolean;
} {
  const [searchParams, setSearchParams] = useSearchParams();
  const { page, malformed } = parsePageParam(searchParams.get(pageParam));

  useEffect(() => {
    if (!malformed) return;
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete(pageParam);
        return next;
      },
      { replace: true },
    );
  }, [malformed, pageParam, setSearchParams]);

  const defaultsRef = useRef(defaults);
  useEffect(() => {
    defaultsRef.current = defaults;
  });

  const setListParams = useCallback(
    (updater: ListParamsUpdater) => {
      const listParams = (params: URLSearchParams) => {
        params.delete(pageParam);
        for (const [name, value] of Object.entries(defaultsRef.current ?? {})) {
          if (params.get(name) === value) params.delete(name);
        }
        return params;
      };
      const next = listParams(updater(new URLSearchParams(searchParams)));
      // Re-picking the option already active (a tab, sort or preset) changes
      // nothing: stay on this page and push no duplicate history entry.
      const sorted = (params: URLSearchParams) => {
        const copy = new URLSearchParams(params);
        copy.sort();
        return copy.toString();
      };
      if (sorted(next) === sorted(listParams(new URLSearchParams(searchParams)))) return false;
      setSearchParams(next);
      return true;
    },
    [pageParam, searchParams, setSearchParams],
  );

  return { page, malformed, setListParams };
}
