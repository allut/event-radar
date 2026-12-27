import { useId, useRef, type ChangeEvent, type FormEvent } from 'react';
import { RUNTIME_STATE_STALE } from '../../_generated/sharedConstants';
import { RUNTIME_CONFIG_COPY as COPY, RUNTIME_FIELDS } from '../../constants/runtimeConfig';
import { storedOf, type RuntimeValueWrites, type RuntimeWrite } from '../../hooks/useRuntimeValueWrites';
import {
  editorValue,
  formatRuntimeValue,
  isLongText,
  isPrivate,
  isRepaired,
  isSelectors,
  isSwitch,
  sameValue,
  stateLine,
  type EditorValue,
  type RuntimeValue,
  type SelectorSet,
} from '../../lib/runtimeConfig';
import LineDiff from './LineDiff';
import RuntimeValueHistory from './RuntimeValueHistory';
import SelectorFields from './SelectorFields';
import StaleOverride from './StaleOverride';
import styles from './RuntimeValuePanel.module.css';

interface RuntimeValuePanelProps {
  row: RuntimeValue;
  writes: RuntimeValueWrites;
}

/** What a save sends: the editor's value without the spaces around it. */
function trimmed(value: EditorValue): EditorValue {
  if (typeof value === 'string') return value.trim();
  return Object.fromEntries(Object.entries(value).map(([name, selector]) => [name, selector.trim()]));
}

/** An open row: what its state means, the editor with its actions, its repo
 * default and its history. A switch has no editor: its toggle is in the row. */
export default function RuntimeValuePanel({ row, writes }: RuntimeValuePanelProps) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const { key, label, state, updated_at } = row;
  const field = RUNTIME_FIELDS[key];
  const editable = !isSwitch(row);
  const stale = state === RUNTIME_STATE_STALE;
  const saving = writes.isSaving;
  const { value: draft, base } = writes.draftOf(row);
  const dirty = writes.isDirty(key);
  const savable = dirty || isRepaired(row);
  const value = trimmed(draft);
  const malformed = dirty && typeof value === 'string' && value && field?.format && !field.format.re.test(value) ? field.format.message : undefined;
  const error = malformed ?? writes.refusalOf(key);

  /** Writes over what is stored now, whatever the draft says. */
  const writeStored = (kind: RuntimeWrite['kind'], next: unknown) =>
    writes.request({ kind, row, value: next, base: storedOf(row) });
  const removeOverride = () => writeStored('clear', null);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (savable && value && !malformed) writes.request({ kind: 'save', row, value, base });
  }

  function startAgain() {
    writes.setDraft(row, editorValue(row, null));
    (textarea.current ?? input.current)?.focus();
  }

  const textBox = {
    id: `${id}-value`,
    value: formatRuntimeValue(draft),
    readOnly: saving,
    'aria-invalid': error ? true : undefined,
    'aria-describedby': `${id}-note`,
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => writes.setDraft(row, e.target.value),
  };

  return (
    <div className={styles.panel}>
      <form className={`${styles.editor} ${styles[state] ?? ''}`} onSubmit={submit} noValidate>
        <p className={styles.stateLine}>
          {stateLine(row)}
          {field && ` ${COPY.shownOn(field.shownOn)}`}
        </p>
        {stale && (
          <StaleOverride
            row={row}
            disabled={saving}
            onKeepMine={() => writeStored('save', row.override)}
            onUseNewDefault={removeOverride}
            onStartAgain={startAgain}
          />
        )}
        {editable && (
          <div>
            {typeof draft === 'string' ? (
              <>
                <label className={styles.label} htmlFor={`${id}-value`}>{label}</label>
                {isLongText(row) ? (
                  <textarea ref={textarea} className={`${styles.input} ${styles.longText}`} spellCheck={false} {...textBox} />
                ) : (
                  <input ref={input} type="text" className={styles.input} autoComplete="off" {...textBox} />
                )}
              </>
            ) : (
              <SelectorFields
                label={label}
                noteId={`${id}-note`}
                fields={row.fields}
                selectors={draft}
                defaults={row.default as SelectorSet}
                readOnly={saving}
                firstInput={input}
                onChange={(next) => writes.setDraft(row, next)}
              />
            )}
            <div id={`${id}-note`} className={styles.note}>
              <p className={error ? styles.error : styles.hint}>{error ?? field?.hint}</p>
            </div>
          </div>
        )}
        <div className={styles.buttons}>
          {editable && (
            <button type="submit" className={styles.primaryButton} disabled={saving || !savable || !value || Boolean(malformed)}>
              {COPY.save}
            </button>
          )}
          {dirty && (
            <button type="button" className={styles.plainButton} disabled={saving} onClick={() => writes.discard(key)}>
              {COPY.discard}
            </button>
          )}
          {/* A stale override resets with "Use the new default". */}
          {updated_at && !stale && (
            <button
              type="button"
              className={isPrivate(row) ? styles.dangerButton : styles.plainButton}
              disabled={saving}
              onClick={removeOverride}
            >
              {isPrivate(row) ? COPY.clear : COPY.reset}
            </button>
          )}
        </div>
      </form>
      <div className={styles.side}>
        {/* Each selector shows its own, where it differs. */}
        {!isPrivate(row) && !isSelectors(row) && (
          <RepoDefault row={row} draft={value} />
        )}
        <RuntimeValueHistory
          row={row}
          disabled={saving}
          onRestore={(old) => writeStored(old === null ? 'clear' : 'restore', old)}
        />
      </div>
    </div>
  );
}

/** The repo default: for a long text, what the draft changes in it. */
function RepoDefault({ row, draft }: { row: RuntimeValue; draft: EditorValue }) {
  const repoDefault = formatRuntimeValue(row.default);
  if (!isLongText(row)) {
    return (
      <div>
        <h3 className={styles.label}>{COPY.repoDefault}</h3>
        <p className={styles.version}>{repoDefault}</p>
      </div>
    );
  }
  return (
    <div>
      <h3 className={styles.label}>{COPY.draftDiff}</h3>
      {sameValue(draft, row.default) ? (
        <p className={styles.hint}>{COPY.sameAsDefault}</p>
      ) : (
        <LineDiff label={COPY.draftDiff} from={repoDefault} to={formatRuntimeValue(draft)} />
      )}
    </div>
  );
}
