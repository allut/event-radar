import { RUNTIME_CONFIG_COPY as COPY, RUNTIME_DIFF_LONGEST_RUN, RUNTIME_DIFF_MARKS } from '../../constants/runtimeConfig';
import { foldUnchanged, lineDiff } from '../../utils/lineDiff';
import styles from './LineDiff.module.css';

interface LineDiffProps {
  label: string;
  from: string;
  to: string;
}

/** What turns `from` into `to`, line by line. */
export default function LineDiff({ label, from, to }: LineDiffProps) {
  return (
    // Focusable, so the keyboard can scroll it.
    <div role="group" aria-label={label} tabIndex={0} className={styles.diff}>
      <ol className={styles.lines}>
        {foldUnchanged(lineDiff(from, to), RUNTIME_DIFF_LONGEST_RUN).map((line) => (
          <li key={line.id} className={styles[line.kind]}>
            {RUNTIME_DIFF_MARKS[line.kind]}{line.kind === 'fold' ? COPY.diffFold(line.count) : line.text}
          </li>
        ))}
      </ol>
    </div>
  );
}
