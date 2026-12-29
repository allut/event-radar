import { useId, useRef, type ChangeEvent, type FormEvent } from 'react';
import { RUNTIME_STATE_STALE } from '../../_generated/sharedConstants';
import { RUNTIME_CONFIG_COPY as COPY, RUNTIME_FIELDS, SELECTOR_LISTING_FIELD } from '../../constants/runtimeConfig';
import { storedOf, type RuntimeValueWrites, type RuntimeWrite } from '../../hooks/useRuntimeValueWrites';
import {
  describeValue,
  editorValue,
  formatRuntimeValue,
  isForm,
  isLongText,
  isNumber,
  isPrivate,
  isProvider,
  isRepaired,
  isSelectors,
  isSwitch,
  isWeights,
  sameValue,
  savedValue,
  stateLine,
  weightsSum,
  type FieldTexts,
  type PromptDryRun,
  type ProviderDryRun,
  type RuntimeValue,
} from '../../lib/runtimeConfig';
import type { SelectorDryRun } from '../../lib/selectorDryRun';
import ChainEditor from './ChainEditor';
import LineDiff from './LineDiff';
import RuntimeValueHistory from './RuntimeValueHistory';
import PromptSamples from './PromptSamples';
import ProviderSamples from './ProviderSamples';
import SelectorCards from './SelectorCards';
import StaleOverride from './StaleOverride';
import TryDraft from './TryDraft';
import ValueFields from './ValueFields';
import WeightsBar from './WeightsBar';
import WeightsEditor from './WeightsEditor';
import styles from './RuntimeValuePanel.module.css';

interface RuntimeValuePanelProps {
  row: RuntimeValue;
  writes: RuntimeValueWrites;
}

/** An open row: what its state means, the editor with its actions, its repo
 * default and its history. A switch has no editor: its toggle is in the row. */
export default function RuntimeValuePanel({ row, writes }: RuntimeValuePanelProps) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const list = useRef<HTMLOListElement>(null);
  const { key, label, state, updated_at } = row;
  const field = RUNTIME_FIELDS[key];
  const editable = !isSwitch(row);
  const stale = state === RUNTIME_STATE_STALE;
  const saving = writes.isSaving;
  const { value: draft, base } = writes.draftOf(row);
  const dirty = writes.isDirty(key);
  const savable = dirty || isRepaired(row);
  const value = savedValue(row, draft);
  const malformed = dirty && typeof value === 'string' && value && field?.format && !field.format.re.test(value) ? field.format.message : undefined;
  // Fienta lists over an API: it has no card to select, only an event page.
  const listed = isSelectors(row) && row.fields.some(({ name }) => name === SELECTOR_LISTING_FIELD);
  const sum = isWeights(row) ? weightsSum(draft as FieldTexts) : null;
  // Not a falsy check: 0 is a value.
  const ready = savable && value !== '' && !malformed && sum?.ok !== false;
  const error = malformed ?? writes.refusalOf(key);

  /** Writes over what is stored now, whatever the draft says. */
  const writeStored = (kind: RuntimeWrite['kind'], next: unknown) =>
    writes.request({ kind, row, value: next, base: storedOf(row) });
  const removeOverride = () => writeStored('clear', null);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (ready) writes.request({ kind: 'save', row, value, base });
  }

  function startAgain() {
    writes.setDraft(row, editorValue(row, null));
    (textarea.current ?? input.current ?? list.current)?.focus();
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
          {field?.shownOn && ` ${COPY.shownOn(field.shownOn)}`}
          {field?.applies && ` ${field.applies}`}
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
                ) : isNumber(row) ? (
                  <div className={styles.number}>
                    <input ref={input} type="text" inputMode="decimal" className={`${styles.input} ${styles.numberInput}`} autoComplete="off" {...textBox} />
                    {field?.unit && <span className={styles.hint}>{field.unit}</span>}
                  </div>
                ) : (
                  <input ref={input} type="text" className={styles.input} autoComplete="off" {...textBox} />
                )}
              </>
            ) : Array.isArray(draft) ? (
              <>
                <span className={styles.label}>{label}</span>
                <ChainEditor
                  label={label}
                  noteId={`${id}-note`}
                  providers={row.fields}
                  chain={draft}
                  readOnly={saving}
                  listRef={list}
                  onChange={(next) => writes.setDraft(row, next)}
                />
              </>
            ) : sum ? (
              <WeightsEditor
                label={label}
                noteId={`${id}-note`}
                fields={row.fields}
                texts={draft}
                sum={sum}
                readOnly={saving}
                firstInput={input}
                onChange={(next) => writes.setDraft(row, next)}
              />
            ) : (
              <ValueFields
                label={label}
                noteId={`${id}-note`}
                fields={row.fields}
                texts={draft}
                defaults={editorValue(row, null) as FieldTexts}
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
            <button type="submit" className={styles.primaryButton} disabled={saving || !ready}>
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
        {isLongText(row) && (
          <TryDraft<PromptDryRun> valueKey={key} value={value} hint={COPY.tryPrompt} running={COPY.tryRunning}>
            {(result, outdated) => <PromptSamples samples={result.samples} outdated={outdated} />}
          </TryDraft>
        )}
        {isProvider(row) && (
          <TryDraft<ProviderDryRun>
            valueKey={key}
            value={value}
            hint={COPY.tryProvider(label)}
            running={COPY.tryProviderRunning(label)}
          >
            {(result, outdated) => <ProviderSamples result={result} outdated={outdated} />}
          </TryDraft>
        )}
        {isSelectors(row) && (
          <TryDraft<SelectorDryRun>
            valueKey={key}
            value={value}
            hint={listed ? COPY.trySelectors : COPY.tryEventSelectors}
            running={COPY.trySiteRunning}
          >
            {(result, outdated) => <SelectorCards result={result} listed={listed} outdated={outdated} />}
          </TryDraft>
        )}
      </form>
      <div className={styles.side}>
        {/* Each field of a form shows its own, where it differs. */}
        {!isPrivate(row) && !isForm(row) && (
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
function RepoDefault({ row, draft }: { row: RuntimeValue; draft: unknown }) {
  const repoDefault = describeValue(row, row.default);
  if (!isLongText(row)) {
    return (
      <div>
        <h3 className={styles.label}>{COPY.repoDefault}</h3>
        {isWeights(row) && <WeightsBar fields={row.fields} texts={editorValue(row, null) as FieldTexts} />}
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
