/// <reference types="node" />
// Vitest global setup: a full run waits for any other heavy run. Together they can use up
// the memory of a small machine. backend/scripts/scratch-test.sh and a local
// scripts/prerender.ts take the same lock. A run that names test files, or watches, skips it.
import { spawn } from 'node:child_process';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { TestProject } from 'vitest/node';

const LOCK_FILE = join(tmpdir(), 'event-radar-heavy-run.lock');

// Resolves to the release function once the lock is held. flock(1) holds it for as long as
// its child reads our pipe, so a killed run frees it too.
export async function takeHeavyRunLock(file: string = LOCK_FILE): Promise<() => Promise<void>> {
  const holder = spawn('flock', [file, 'sh', '-c', 'echo held; exec cat'], {
    stdio: ['pipe', 'pipe', 'ignore'],
  });
  const exited = new Promise<void>((resolve) => {
    holder.once('close', () => resolve());
    // No flock on this machine: run without the lock.
    holder.once('error', () => resolve());
  });
  const held = new Promise<void>((resolve) => holder.stdout.once('data', () => resolve()));
  const notice = setTimeout(
    () => console.error(`Waiting for another full test run or prerender to finish (${file})`),
    1000,
  );
  await Promise.race([held, exited]);
  clearTimeout(notice);
  return async () => {
    holder.stdin.end();
    await exited;
  };
}

export default async function setup(project: TestProject): Promise<(() => Promise<void>) | void> {
  const { config } = project.vitest;
  const namesFiles = process.argv.slice(2).some((arg) => /\.test\b|^(src|scripts|functions|tests)\//.test(arg));
  if (config.watch || namesFiles) return;
  return takeHeavyRunLock();
}
