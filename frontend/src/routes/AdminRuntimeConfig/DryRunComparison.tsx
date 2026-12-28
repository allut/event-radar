import type { ReactNode } from 'react';
import { RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import styles from './DryRunRows.module.css';

type Values = Record<string, unknown>;

interface DryRunComparisonProps {
  /** What each side found, by field name; null when it found nothing at all. */
  stored: Values | null;
  draft: Values | null;
  /** The fields that differ, shown first. */
  changed: string[];
  storedHeading: string;
  /** Stands in for a side that is null. */
  nothing: string;
  fieldLabel: (name: string) => string;
  describe: (value: unknown, name: string) => ReactNode;
}

/** The stored values beside the draft's, a row for each field. */
export default function DryRunComparison({
  stored, draft, changed, storedHeading, nothing, fieldLabel, describe,
}: DryRunComparisonProps) {
  const names = Object.keys({ ...stored, ...draft });
  const ordered = [...names.filter((name) => changed.includes(name)), ...names.filter((name) => !changed.includes(name))];
  const cell = (side: Values | null, name: string, index: number) => {
    if (side) return <td>{describe(side[name], name)}</td>;
    return index === 0 && <td rowSpan={ordered.length} className={styles.noAnswer}>{nothing}</td>;
  };
  return (
    <table className={styles.comparison}>
      <thead>
        <tr>
          <th scope="col">{COPY.tryField}</th>
          <th scope="col">{storedHeading}</th>
          <th scope="col">{COPY.tryDrafted}</th>
        </tr>
      </thead>
      <tbody>
        {ordered.map((name, index) => (
          <tr key={name} className={changed.includes(name) ? styles.changed : undefined}>
            <th scope="row">{fieldLabel(name)}</th>
            {cell(stored, name, index)}
            {cell(draft, name, index)}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
