import { useId, useRef, type RefObject } from 'react';
import { RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import type { RuntimeValueField, SelectorSet } from '../../lib/runtimeConfig';
import styles from './RuntimeValuePanel.module.css';

interface SelectorFieldsProps {
  label: string;
  /** The element that says why the server refused them. */
  noteId: string;
  fields: RuntimeValueField[];
  selectors: SelectorSet;
  /** The repo default, shown under each selector that differs from it. */
  defaults: SelectorSet;
  readOnly: boolean;
  firstInput: RefObject<HTMLInputElement>;
  onChange: (selectors: SelectorSet) => void;
}

/** One source's scrape selectors: an input each, saved together as one value. */
export default function SelectorFields({
  label, noteId, fields, selectors, defaults, readOnly, firstInput, onChange,
}: SelectorFieldsProps) {
  return (
    <div role="group" aria-label={label} aria-describedby={noteId} className={styles.fields}>
      {fields.map((field, index) => (
        <SelectorField
          key={field.name}
          field={field}
          value={selectors[field.name]}
          repoDefault={defaults[field.name]}
          readOnly={readOnly}
          inputRef={index === 0 ? firstInput : undefined}
          onChange={(value) => onChange({ ...selectors, [field.name]: value })}
        />
      ))}
    </div>
  );
}

function SelectorField({ field, value, repoDefault, readOnly, inputRef, onChange }: {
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
  const changed = value.trim() !== repoDefault;

  function goBack() {
    onChange(repoDefault);
    // The button goes away with the difference, and would take the focus with it.
    input.current?.focus();
  }

  return (
    <div className={`${styles.field} ${changed ? styles.changed : ''}`}>
      <label className={styles.fieldName} htmlFor={id}>
        {field.label}
        {!field.required && <span className={styles.optional}> {COPY.optional}</span>}
      </label>
      <input
        ref={input}
        id={id}
        type="text"
        className={`${styles.input} ${styles.selector}`}
        autoComplete="off"
        autoCapitalize="off"
        spellCheck={false}
        value={value}
        readOnly={readOnly}
        aria-describedby={changed ? `${id}-default` : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
      {changed && (
        <p id={`${id}-default`} className={styles.fieldDefault}>
          {COPY.repoDefault}: <span className={styles.version}>{repoDefault}</span>{' '}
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
