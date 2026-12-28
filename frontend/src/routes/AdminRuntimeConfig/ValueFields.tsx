import { useId, useRef, type ChangeEvent, type RefObject } from 'react';
import { RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import type { FieldTexts, RuntimeValueField } from '../../lib/runtimeConfig';
import styles from './RuntimeValuePanel.module.css';

interface ValueFieldsProps {
  label: string;
  /** The element that says why the server refused them. */
  noteId: string;
  fields: RuntimeValueField[];
  texts: FieldTexts;
  /** The repo default, shown under each field that differs from it. */
  defaults: FieldTexts;
  readOnly: boolean;
  firstInput: RefObject<HTMLInputElement>;
  onChange: (texts: FieldTexts) => void;
}

/** A value that is an object, such as a source's scrape selectors: an input for
 * each field, or a dropdown where only some texts do, saved together as one value. */
export default function ValueFields({
  label, noteId, fields, texts, defaults, readOnly, firstInput, onChange,
}: ValueFieldsProps) {
  return (
    <div role="group" aria-label={label} aria-describedby={noteId} className={styles.fields}>
      {fields.map((field, index) => (
        <ValueField
          key={field.name}
          field={field}
          value={texts[field.name]}
          repoDefault={defaults[field.name]}
          readOnly={readOnly}
          inputRef={index === 0 ? firstInput : undefined}
          onChange={(value) => onChange({ ...texts, [field.name]: value })}
        />
      ))}
    </div>
  );
}

function ValueField({ field, value, repoDefault, readOnly, inputRef, onChange }: {
  field: RuntimeValueField;
  value: string;
  repoDefault: string;
  readOnly: boolean;
  inputRef?: RefObject<HTMLInputElement>;
  onChange: (value: string) => void;
}) {
  const id = useId();
  const own = useRef<HTMLInputElement>(null);
  const input = inputRef ?? own;
  const select = useRef<HTMLSelectElement>(null);
  const changed = value.trim() !== repoDefault;

  function goBack() {
    onChange(repoDefault);
    // The button goes away with the difference, and would take the focus with it.
    (input.current ?? select.current)?.focus();
  }

  const control = {
    id,
    className: `${styles.input} ${styles.fieldInput}`,
    value,
    'aria-describedby': changed ? `${id}-default` : undefined,
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) => onChange(e.target.value),
  };

  return (
    <div className={`${styles.field} ${changed ? styles.changed : ''}`}>
      <label className={styles.fieldName} htmlFor={id}>
        {field.label}
        {!field.required && <span className={styles.optional}> {COPY.optional}</span>}
      </label>
      {field.choices.length > 0 ? (
        <select ref={select} disabled={readOnly} {...control}>
          {!field.required && <option value="">{COPY.none}</option>}
          {field.choices.map((choice) => <option key={choice} value={choice}>{choice}</option>)}
        </select>
      ) : (
        <input
          ref={input}
          type="text"
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          readOnly={readOnly}
          {...control}
        />
      )}
      {changed && (
        <p id={`${id}-default`} className={styles.fieldDefault}>
          {COPY.repoDefault}: <span className={styles.version}>{repoDefault || COPY.none}</span>{' '}
          <button
            type="button"
            className={styles.restore}
            disabled={readOnly}
            aria-label={COPY.backToDefaultLabel(field.label)}
            onClick={goBack}
          >
            {COPY.backToDefault}
          </button>
        </p>
      )}
    </div>
  );
}
