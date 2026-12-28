import { useId, type RefObject } from 'react';
import type { FieldTexts, RuntimeValueField } from '../../lib/runtimeConfig';
import WeightsBar from './WeightsBar';
import styles from './RuntimeValuePanel.module.css';

interface WeightsEditorProps {
  label: string;
  /** The element that says why the server refused them. */
  noteId: string;
  fields: RuntimeValueField[];
  texts: FieldTexts;
  /** Whether they add up, and the line that says so. */
  sum: { ok: boolean; line: string };
  readOnly: boolean;
  firstInput: RefObject<HTMLInputElement>;
  onChange: (texts: FieldTexts) => void;
}

/** The score weights: an input for each under a bar of their shares, saved together
 * as one value once they add up to 1. */
export default function WeightsEditor({
  label, noteId, fields, texts, sum, readOnly, firstInput, onChange,
}: WeightsEditorProps) {
  const id = useId();
  return (
    <div role="group" aria-label={label} aria-describedby={`${id}-sum ${noteId}`}>
      <WeightsBar fields={fields} texts={texts} />
      <div className={styles.weights}>
        {fields.map((field, index) => (
          <div key={field.name} className={styles.weight}>
            <label className={styles.label} htmlFor={`${id}-${field.name}`}>
              <span className={`${styles.weightKey} ${styles[`weight${index}`]}`} aria-hidden />
              {field.label}
            </label>
            <input
              ref={index === 0 ? firstInput : undefined}
              id={`${id}-${field.name}`}
              type="text"
              inputMode="decimal"
              autoComplete="off"
              className={`${styles.input} ${styles.fieldInput}`}
              value={texts[field.name]}
              readOnly={readOnly}
              onChange={(e) => onChange({ ...texts, [field.name]: e.target.value })}
            />
          </div>
        ))}
      </div>
      <p id={`${id}-sum`} className={`${styles.sum} ${sum.ok ? styles.ok : ''}`} aria-live="polite">{sum.line}</p>
    </div>
  );
}
