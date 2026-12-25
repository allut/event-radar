import { useCallback, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { StatusCodes } from 'http-status-codes';
import { ApiError, adminApi } from '../api/client';
import { ADMIN_GENERIC_ERROR } from '../constants/admin';
import { API, QUERY_KEYS } from '../constants/api';
import { editorText, type RuntimeValue, type StoredOverride } from '../lib/runtimeConfig';
import { apiErrorMessage } from '../utils/apiErrors';

/** A write waiting for its authenticator code. A `null` value removes the override. */
export interface RuntimeWrite {
  kind: 'save' | 'clear' | 'restore';
  key: string;
  label: string;
  value: unknown;
  /** The stored override this write replaces, as the admin last saw it. */
  base: StoredOverride;
}

interface Draft {
  text: string;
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
function withDraft(all: Record<string, Draft>, key: string, draft: Draft): Record<string, Draft> {
  return draft.text === editorText(draft.base.value) ? without(all, key) : { ...all, [key]: draft };
}

/** Drafts and writes of private runtime values: each write waits for a TOTP
 * code, then either lands, stays in the prompt, or becomes a conflict when
 * someone else saved first. */
export function useRuntimeValueWrites(onSaved: (write: RuntimeWrite) => void) {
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
    setDrafts((all) => without(all, write.key));
    setPending(null);
    onSaved(write);
  }

  const mutation = useMutation({
    mutationFn: ({ write, code }: { write: RuntimeWrite; code: string }) => {
      const body = { expected_updated_at: write.base.updated_at, totp_code: code };
      const path = API.adminRuntimeValue(write.key);
      return write.value === null
        ? adminApi.delete(path, body)
        : adminApi.put(path, { ...body, value: write.value });
    },
    onSuccess: (_, { write }) => finish(write),
    onError: (err, { write }) => {
      const status = err instanceof ApiError ? err.status : null;
      const theirs = err instanceof ApiError ? (err.detail?.current as StoredOverride | undefined) : undefined;
      if (status === StatusCodes.CONFLICT && theirs) {
        // Someone else already removed it: the outcome this write asked for.
        if (write.value === null && theirs.updated_at === null) return finish(write);
        setPending(null);
        setConflict({ write, theirs });
        void refetch();
      } else if (status === StatusCodes.UNPROCESSABLE_ENTITY) {
        setPending(null);
        setRefusals((all) => ({ ...all, [write.key]: apiErrorMessage(err, ADMIN_GENERIC_ERROR) }));
      }
      // Anything else, a rejected code included, shows in the open prompt.
    },
  });
  const { mutate, reset } = mutation;

  function setDraft(row: RuntimeValue, text: string) {
    setRefusals((all) => without(all, row.key));
    setDrafts((all) => withDraft(all, row.key, { text, base: all[row.key]?.base ?? storedOf(row) }));
  }

  function discard(key: string) {
    setRefusals((all) => without(all, key));
    setDrafts((all) => without(all, key));
  }

  function request(write: RuntimeWrite) {
    reset();
    setPending(write);
  }

  const cancel = useCallback(() => setPending(null), []);

  /** Moves the draft onto the version the admin has just seen. A conflicting
   * restore becomes the draft only when there was none; a clear leaves none. */
  const keepEditing = useCallback(() => {
    if (!conflict) return;
    const { write, theirs } = conflict;
    setDrafts((all) => {
      const text = all[write.key]?.text ?? (write.value === null ? null : editorText(write.value));
      return text === null ? all : withDraft(all, write.key, { text, base: theirs });
    });
    setConflict(null);
  }, [conflict]);

  function keepTheirs() {
    if (conflict) discard(conflict.write.key);
    setConflict(null);
  }

  function saveMine() {
    if (!conflict) return;
    keepEditing();
    request({ ...conflict.write, base: conflict.theirs });
  }

  return {
    draftOf: (row: RuntimeValue) => drafts[row.key] ?? { text: editorText(row.override), base: storedOf(row) },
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
