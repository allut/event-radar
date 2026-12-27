import { useCallback, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { StatusCodes } from 'http-status-codes';
import { ApiError, adminApi } from '../api/client';
import { ADMIN_GENERIC_ERROR } from '../constants/admin';
import { API, QUERY_KEYS } from '../constants/api';
import {
  overrideOrDefault,
  editorValue,
  isPrivate,
  isSwitch,
  sameValue,
  type EditorValue,
  type RuntimeValue,
  type StoredOverride,
} from '../lib/runtimeConfig';
import { apiErrorMessage } from '../utils/apiErrors';

/** One write to a value. A `null` value removes the override. */
export interface RuntimeWrite {
  kind: 'save' | 'clear' | 'restore';
  row: RuntimeValue;
  value: unknown;
  /** The stored override this write replaces, as the admin last saw it. */
  base: StoredOverride;
}

interface Draft {
  value: EditorValue;
  base: StoredOverride;
}

function without<T>(record: Record<string, T>, key: string): Record<string, T> {
  const rest = { ...record };
  delete rest[key];
  return rest;
}

/** The row's stored override, as a write's `base`. */
export const storedOf = (row: RuntimeValue): StoredOverride => ({ value: row.override, updated_at: row.updated_at });

/** A draft that says what is already stored is no draft. */
function withDraft(all: Record<string, Draft>, row: RuntimeValue, draft: Draft): Record<string, Draft> {
  return sameValue(draft.value, editorValue(row, draft.base.value)) ? without(all, row.key) : { ...all, [row.key]: draft };
}

/** Whether the store already holds the outcome `write` asked for: someone else
 * removed the override too, or set a switch the same way. */
function alreadyDone({ row, value }: RuntimeWrite, theirs: StoredOverride): boolean {
  if (value === null && theirs.updated_at === null) return true;
  return isSwitch(row) && overrideOrDefault(row, value) === overrideOrDefault(row, theirs.value);
}

/** Drafts and writes of runtime values. A write to a private value waits for a
 * TOTP code; one to a tunable goes out at once. It then lands, fails, or becomes
 * a conflict when someone else saved first. */
export function useRuntimeValueWrites(
  onSaved: (write: RuntimeWrite) => void,
  /** A tunable's failure: it has no open prompt to show it in. */
  onFailed: (message: string) => void,
) {
  const queryClient = useQueryClient();
  // Only values the admin has changed. A draft keeps the version it started
  // from, so a refetch behind it can't hide someone else's save.
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [refusals, setRefusals] = useState<Record<string, string>>({});
  const [pending, setPending] = useState<RuntimeWrite | null>(null);
  const [conflict, setConflict] = useState<{ write: RuntimeWrite; theirs: StoredOverride } | null>(null);

  const refetch = () => queryClient.invalidateQueries({ queryKey: [QUERY_KEYS.adminRuntimeConfig] });

  async function finish(write: RuntimeWrite) {
    // Refetch first, so dropping the draft never flashes the old value.
    await refetch();
    discard(write.row.key);
    setPending(null);
    onSaved(write);
  }

  const mutation = useMutation({
    mutationFn: ({ write, code }: { write: RuntimeWrite; code?: string }) => {
      const body = { expected_updated_at: write.base.updated_at, ...(code !== undefined && { totp_code: code }) };
      const path = API.adminRuntimeValue(write.row.key);
      return write.value === null
        ? adminApi.delete(path, body)
        : adminApi.put(path, { ...body, value: write.value });
    },
    onSuccess: (_, { write }) => finish(write),
    onError: (err, { write }) => {
      const status = err instanceof ApiError ? err.status : null;
      const theirs = err instanceof ApiError ? (err.detail?.current as StoredOverride | undefined) : undefined;
      if (status === StatusCodes.CONFLICT && theirs) {
        if (alreadyDone(write, theirs)) return finish(write);
        setPending(null);
        setConflict({ write, theirs });
        void refetch();
      } else if (status === StatusCodes.UNPROCESSABLE_ENTITY && !isSwitch(write.row)) {
        setPending(null);
        setRefusals((all) => ({ ...all, [write.row.key]: apiErrorMessage(err, ADMIN_GENERIC_ERROR) }));
      } else if (!isPrivate(write.row)) {
        onFailed(apiErrorMessage(err, ADMIN_GENERIC_ERROR));
      }
      // A private value's other failures, a rejected code included, show in the open prompt.
    },
  });
  const { mutate, reset } = mutation;

  function setDraft(row: RuntimeValue, value: EditorValue) {
    setRefusals((all) => without(all, row.key));
    setDrafts((all) => withDraft(all, row, { value, base: all[row.key]?.base ?? storedOf(row) }));
  }

  function discard(key: string) {
    setRefusals((all) => without(all, key));
    setDrafts((all) => without(all, key));
  }

  function request(write: RuntimeWrite) {
    if (isPrivate(write.row)) {
      reset();
      setPending(write);
    } else if (!mutation.isPending) {
      // A second click would name the version the first one is replacing.
      mutate({ write });
    }
  }

  const cancel = useCallback(() => setPending(null), []);

  /** Moves the draft onto the version the admin has just seen. A conflicting
   * restore becomes the draft only when there was none; a clear or a switch leaves none. */
  const keepEditing = useCallback(() => {
    if (!conflict) return;
    const { write: { row, value: mine }, theirs } = conflict;
    setDrafts((all) => {
      const value = all[row.key]?.value ?? (mine === null || isSwitch(row) ? null : editorValue(row, mine));
      return value === null ? all : withDraft(all, row, { value, base: theirs });
    });
    setConflict(null);
  }, [conflict]);

  function keepTheirs() {
    if (conflict) discard(conflict.write.row.key);
    setConflict(null);
  }

  function saveMine() {
    if (!conflict) return;
    keepEditing();
    request({ ...conflict.write, base: conflict.theirs });
  }

  return {
    draftOf: (row: RuntimeValue) => drafts[row.key] ?? { value: editorValue(row, row.override), base: storedOf(row) },
    isDirty: (key: string) => key in drafts,
    refusalOf: (key: string): string | undefined => refusals[key],
    setDraft,
    discard,
    request,
    pending,
    confirm: (code: string) => pending && mutate({ write: pending, code }),
    cancel,
    isSaving: mutation.isPending,
    promptError: mutation.isError ? apiErrorMessage(mutation.error, ADMIN_GENERIC_ERROR) : null,
    conflict,
    keepTheirs,
    keepEditing,
    saveMine,
  };
}

export type RuntimeValueWrites = ReturnType<typeof useRuntimeValueWrites>;
