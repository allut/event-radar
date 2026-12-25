import { useId, type FormEvent } from 'react';
import { RUNTIME_CONFIG_COPY as COPY, RUNTIME_FIELDS } from '../../constants/runtimeConfig';
import { storedOf, type RuntimeValueWrites } from '../../hooks/useRuntimeValueWrites';
import type { RuntimeValue } from '../../lib/runtimeConfig';
import { relativeTimeFromNow } from '../../utils/intlFormat';
import RuntimeValueHistory from './RuntimeValueHistory';
import styles from './RuntimeValuePanel.module.css';

interface RuntimeValuePanelProps {
  row: RuntimeValue;
  writes: RuntimeValueWrites;
}

/** An open row: what its state means, the field with its actions, and its history. */
export default function RuntimeValuePanel({ row, writes }: RuntimeValuePanelProps) {
  const id = useId();
  const { key, label, state, updated_at } = row;
  const field = RUNTIME_FIELDS[key];
  const { text, base } = writes.draftOf(row);
  const dirty = writes.isDirty(key);
  const value = text.trim();
  const malformed = dirty && value && field?.format && !field.format.re.test(value) ? field.format.message : undefined;
  const error = malformed ?? writes.refusalOf(key);
  const stored = storedOf(row);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (dirty && value && !malformed) writes.request({ kind: 'save', key, label, value, base });
  }

  return (
    <div className={styles.panel}>
      <form className={`${styles.editor} ${styles[state] ?? ''}`} onSubmit={submit} noValidate>
        <p className={styles.stateLine}>
          {COPY.stateLine[state] ?? (updated_at && COPY.suppliedLine(relativeTimeFromNow(updated_at)))}
          {field && ` ${COPY.shownOn(field.shownOn)}`}
        </p>
        <div>
          <label className={styles.label} htmlFor={`${id}-value`}>{label}</label>
          <input
            id={`${id}-value`}
            type="text"
            className={styles.input}
            autoComplete="off"
            value={text}
            aria-invalid={error ? true : undefined}
            aria-describedby={`${id}-note`}
            onChange={(e) => writes.setDraft(row, e.target.value)}
          />
          <div id={`${id}-note`} className={styles.note}>
            <p className={error ? styles.error : styles.hint}>{error ?? field?.hint}</p>
          </div>
        </div>
        <div className={styles.buttons}>
          <button type="submit" className={styles.primaryButton} disabled={!dirty || !value || Boolean(malformed)}>
            {COPY.save}
          </button>
          {dirty && (
            <button type="button" className={styles.plainButton} onClick={() => writes.discard(key)}>{COPY.discard}</button>
          )}
          {updated_at && (
            <button
              type="button"
              className={styles.dangerButton}
              onClick={() => writes.request({ kind: 'clear', key, label, value: null, base: stored })}
            >
              {COPY.clear}
            </button>
          )}
        </div>
      </form>
      <RuntimeValueHistory
        valueKey={key}
        current={row.override}
        onRestore={(old) => writes.request({ kind: old === null ? 'clear' : 'restore', key, label, value: old, base: stored })}
      />
    </div>
  );
}
