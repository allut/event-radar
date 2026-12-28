import type { ReactNode } from 'react';
import { useMutation } from '@tanstack/react-query';
import { StatusCodes } from 'http-status-codes';
import { ApiError, adminApi } from '../../api/client';
import { API } from '../../constants/api';
import { RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import { sameValue } from '../../lib/runtimeConfig';
import styles from './TryDraft.module.css';

interface TryDraftProps<Result> {
  valueKey: string;
  /** The draft, in the form a save would send. */
  value: unknown;
  /** What a run does. */
  hint: string;
  /** What it is doing while it runs. */
  running: string;
  /** Shows a result; `outdated` once the draft has changed since its run. */
  children: (result: Result, outdated: boolean) => ReactNode;
}

function failure(error: Error): string {
  if (!(error instanceof ApiError)) return COPY.tryFailed;
  if (error.status === StatusCodes.TOO_MANY_REQUESTS) return COPY.tryLimited;
  if (error.status === StatusCodes.BAD_GATEWAY) return COPY.trySiteDown(error.message);
  return error.status === StatusCodes.UNPROCESSABLE_ENTITY ? error.message : COPY.tryFailed;
}

/** The dry-run slot under a value's Save (#701): tries the draft on real input. It
 * saves nothing and never holds up a save. */
export default function TryDraft<Result>({ valueKey, value, hint, running, children }: TryDraftProps<Result>) {
  const run = useMutation({
    mutationFn: (draft: unknown) => adminApi.post<Result>(API.adminRuntimeValueDryRun(valueKey), { value: draft }),
  });
  const outdated = run.isSuccess && !sameValue(run.variables, value);

  return (
    <section className={styles.slot} aria-label={COPY.tryDraft}>
      <div className={styles.head}>
        <p className={styles.hint}>{hint}</p>
        <button
          type="button"
          className={styles.button}
          disabled={run.isPending || value === ''}
          onClick={() => run.mutate(value)}
        >
          {run.isPending ? COPY.tryingDraft : COPY.tryDraft}
        </button>
      </div>
      {run.isPending && <p className={styles.running} role="status">{running}</p>}
      {run.isError && <p className={styles.error} role="alert">{failure(run.error)}</p>}
      {run.isSuccess && children(run.data, outdated)}
    </section>
  );
}
