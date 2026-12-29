import { Fragment } from 'react';
import type { VerdictTexts } from '../../constants/runtimeConfig';
import styles from './DryRunRows.module.css';

interface DryRunTallyProps<Verdict extends string> {
  verdicts: readonly VerdictTexts<Verdict>[];
  samples: { verdict: Verdict }[];
}

/** How many samples got each verdict. */
export default function DryRunTally<Verdict extends string>({ verdicts, samples }: DryRunTallyProps<Verdict>) {
  return (
    <p className={styles.tally} role="status">
      {verdicts.map(({ verdict, tally }, index) => (
        <Fragment key={verdict}>
          {index > 0 && ' · '}
          <b>{samples.filter((sample) => sample.verdict === verdict).length}</b> {tally}
        </Fragment>
      ))}
    </p>
  );
}
