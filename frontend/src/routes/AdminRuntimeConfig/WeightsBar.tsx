import { typedNumber, type FieldTexts, type RuntimeValueField } from '../../lib/runtimeConfig';
import styles from './RuntimeValuePanel.module.css';

/** Each weight's share as a stacked bar. The numbers beside it say the same. */
export default function WeightsBar({ fields, texts }: { fields: RuntimeValueField[]; texts: FieldTexts }) {
  return (
    <div className={styles.weightsBar} aria-hidden>
      {fields.map(({ name }, index) => (
        <span key={name} className={styles[`weight${index}`]} style={{ width: `${(typedNumber(texts[name]) ?? 0) * 100}%` }} />
      ))}
    </div>
  );
}
