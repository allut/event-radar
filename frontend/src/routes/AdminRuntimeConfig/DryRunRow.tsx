import type { ReactNode } from 'react';
import { RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import styles from './DryRunRows.module.css';

interface DryRunRowProps {
  /** The stamp's text and its look: a class of DryRunRows.module.css, or none. */
  stamp?: string;
  tone: string;
  label: string;
  note: string | null;
  open?: boolean;
  children: ReactNode;
}

/** One line of a dry run's result, opening to what is behind it. */
export default function DryRunRow({ stamp, tone, label, note, open, children }: DryRunRowProps) {
  return (
    <li>
      <details open={open}>
        <summary className={styles.summary}>
          <span>
            <span className={`${styles.stamp} ${styles[tone] ?? ''}`}>{stamp}</span>
          </span>
          <span>
            <span className={styles.label}>{label}</span>
            <span className={styles.note}>{note}</span>
          </span>
          <span className={styles.toggle} aria-hidden>
            <span className={styles.show}>{COPY.show}</span>
            <span className={styles.hide}>{COPY.hide}</span>
          </span>
        </summary>
        {children}
      </details>
    </li>
  );
}
