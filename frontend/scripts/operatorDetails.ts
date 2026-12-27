/**
 * Bakes the Operator details into the website bundle, so an API outage can never put
 * a placeholder on a legal page. The repo holds none of them: each build and each
 * dev-server start asks the backend. src/lib/operatorDetails.ts exposes the result.
 */
import type { ConfigEnv, Plugin } from 'vite';
import { API } from '../src/constants/api.ts';
import { OPERATOR_DETAILS_FETCH_TIMEOUT_MS } from '../src/constants/prerender.ts';
import { NO_OPERATOR_DETAILS, type OperatorDetails } from '../src/lib/operatorDetails.ts';
import { isReleaseBuild } from './pagesBuild.ts';

interface Origins {
  dev: string;
  build: string;
}

function textOrNull(body: Record<string, unknown>, key: string): string | null {
  const value = body[key];
  if (value !== null && typeof value !== 'string') throw new Error(`no usable ${key} in the answer`);
  return value;
}

async function fetchOperatorDetails(url: string): Promise<OperatorDetails> {
  const res = await fetch(url, { signal: AbortSignal.timeout(OPERATOR_DETAILS_FETCH_TIMEOUT_MS) });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const body = (await res.json()) as Record<string, unknown>;
  return {
    name: textOrNull(body, 'name'),
    registryCode: textOrNull(body, 'registry_code'),
    seat: textOrNull(body, 'seat'),
    vatNumber: textOrNull(body, 'vat_number'),
  };
}

/** The Vite `define` entry that carries the details. A failed fetch fails a release
 * build; any other build and the dev server warn and carry none. */
export async function operatorDetailsDefine(
  { command, isPreview }: Pick<ConfigEnv, 'command' | 'isPreview'>,
  origins: Origins,
  env: NodeJS.ProcessEnv = process.env,
): Promise<Record<string, string>> {
  if (isPreview) return {};
  const url = `${command === 'serve' ? origins.dev : origins.build}${API.publicOperatorDetails}`;
  let details = NO_OPERATOR_DETAILS;
  try {
    details = await fetchOperatorDetails(url);
  } catch (err) {
    const message = `operator details: ${url} failed (${err instanceof Error ? err.message : String(err)})`;
    if (command === 'build' && isReleaseBuild(env)) throw new Error(message);
    console.warn(`${message}; the legal pages will show placeholders`);
  }
  return { __OPERATOR_DETAILS__: JSON.stringify(details) };
}

export function operatorDetailsPlugin(origins: Origins): Plugin {
  return {
    name: 'operator-details',
    config: async (_config, env) => ({ define: await operatorDetailsDefine(env, origins) }),
  };
}
