/**
 * Hand-run: signs in to the local admin console, opens one route and saves a
 * screenshot, so checking an admin change needs no throwaway Playwright script.
 *
 * Usage: npx tsx scripts/admin-shot.ts <route> <out.png> [--dark] [--full] [--mock <file.json>] [--click <button name> | --fill <label>=<value>]...
 * Clicks and fills run in the order given. A label must match in full.
 * Example: npx tsx scripts/admin-shot.ts /admin/runtime-config /tmp/shot.png --dark \
 *   --click "Edit Kumu" --fill "Title=h2.title" --click Save
 *
 * A clicked button is a real one: "Save" writes to the local database, unless
 * --mock answers its request.
 *
 * --full captures the whole page, not just the first screen. --mock answers API
 * calls from a JSON file, for a state the local database isn't in: a list of
 * { "path": "/admin/runtime-config", "body": {...} }, each with an optional
 * "method" (GET) and "status" (200). Paths are as in src/constants/api.ts.
 *
 * Restart the frontend dev server after the last edit: Vite may still serve the
 * old module. The script waits for the server to come up.
 */
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { chromium } from 'playwright';
import { TOTP_CODE_LENGTH } from '../src/constants/auth';
import { ROUTES } from '../src/constants/routes';

const ORIGIN = 'http://localhost:5173';
const ENV_PATH = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend', '.env');
// Covers the server's start and a first page load off the slow devcontainer mount.
const SERVER_WAIT_MS = 60_000;
const ACTION_TIMEOUT_MS = 10_000;
// Lets fonts, queries and transitions finish.
const SETTLE_MS = 500;

interface MockedCall {
  path: string;
  method?: string;
  status?: number;
  body: unknown;
}

function readEnv(name: string): string {
  const value = new RegExp(`^${name}=(.*)$`, 'm').exec(readFileSync(ENV_PATH, 'utf8'))?.[1]?.trim();
  if (!value) throw new Error(`${name} is missing from backend/.env`);
  return value.replace(/^(["'])(.*)\1$/, '$2');
}

async function waitForServers(): Promise<void> {
  const deadline = Date.now() + SERVER_WAIT_MS;
  for (const url of [ORIGIN, `${ORIGIN}/api/health`]) {
    while (!(await fetch(url).then((r) => r.ok, () => false))) {
      if (Date.now() > deadline) throw new Error(`${url} did not answer in ${SERVER_WAIT_MS / 1000} s`);
      await sleep(500);
    }
  }
}

const USAGE =
  'Usage: npx tsx scripts/admin-shot.ts <route> <out.png> [--dark] [--full] [--mock <file.json>] [--click <button name> | --fill <label>=<value>]...';

const { values, positionals, tokens } = parseArgs({
  allowPositionals: true,
  // The parsed values lose the order in which --click and --fill were given.
  tokens: true,
  options: {
    dark: { type: 'boolean', default: false },
    full: { type: 'boolean', default: false },
    mock: { type: 'string' },
    click: { type: 'string', multiple: true },
    fill: { type: 'string', multiple: true },
  },
});
const [route, out] = positionals;
if (!route || !out || values.fill?.some((field) => !/^[^=]+=/.test(field))) {
  console.error(USAGE);
  process.exit(1);
}

const mocks: MockedCall[] = values.mock ? JSON.parse(readFileSync(values.mock, 'utf8')) : [];

await waitForServers();
const browser = await chromium.launch();
try {
  // Without a stored override the console follows the device theme.
  const page = await browser.newPage({ colorScheme: values.dark ? 'dark' : 'light', viewport: { width: 1360, height: 860 } });
  page.setDefaultTimeout(ACTION_TIMEOUT_MS);
  page.setDefaultNavigationTimeout(SERVER_WAIT_MS);
  page.on('pageerror', (err) => console.error(`page error: ${err.message}`));

  await page.goto(ORIGIN + ROUTES.adminLogin);
  await page.getByLabel('Username').fill(readEnv('ADMIN_USERNAME'));
  await page.getByLabel('Password').fill(readEnv('ADMIN_PASSWORD'));
  // With ALLOW_INSECURE_DEV and no ADMIN_TOTP_SECRET, any code passes.
  await page.getByLabel('TOTP code').fill('0'.repeat(TOTP_CODE_LENGTH));
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.waitForURL((url) => url.pathname !== ROUTES.adminLogin);

  for (const { path: apiPath, method = 'GET', status = 200, body } of mocks) {
    await page.route((url) => url.pathname === `/api${apiPath}`, (call) =>
      call.request().method() === method ? call.fulfill({ status, json: body }) : call.fallback());
  }
  await page.goto(ORIGIN + route);
  for (const token of tokens) {
    if (token.kind !== 'option' || !token.value) continue;
    if (token.name === 'click') {
      await page.getByRole('button', { name: token.value }).first().click();
    } else if (token.name === 'fill') {
      const split = token.value.indexOf('=');
      await page.getByLabel(token.value.slice(0, split), { exact: true }).fill(token.value.slice(split + 1));
    }
  }
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(SETTLE_MS);
  await page.screenshot({ path: out, fullPage: values.full });
  console.log(`Wrote ${out}`);
} finally {
  await browser.close();
}
