import { Fragment } from 'react';
import { DRY_RUN_VERDICT_PASS } from '../../_generated/sharedConstants';
import { DRY_RUN_VERDICTS, LLM_ANSWER_FIELDS, RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import { describeAnswer, type PromptSample } from '../../lib/runtimeConfig';
import DryRunComparison from './DryRunComparison';
import DryRunRow from './DryRunRow';
import styles from './DryRunRows.module.css';

const answerLabel = (name: string) => LLM_ANSWER_FIELDS[name] ?? name;

function sampleNote({ draft, changed, error }: PromptSample): string | null {
  if (!draft) return error;
  return changed.length > 0 ? COPY.tryChanged(changed.map(answerLabel)) : COPY.trySame;
}

/** What a draft prompt made of each stored input, next to the stored answer. */
export default function PromptSamples({ samples, outdated }: { samples: PromptSample[]; outdated: boolean }) {
  if (samples.length === 0) return <p className={styles.hint} role="status">{COPY.tryNoSamples}</p>;
  const firstToRead = samples.findIndex(({ verdict }) => verdict !== DRY_RUN_VERDICT_PASS);
  return (
    <>
      <p className={styles.tally} role="status">
        {DRY_RUN_VERDICTS.map(({ verdict, tally }, index) => (
          <Fragment key={verdict}>
            {index > 0 && ' · '}
            <b>{samples.filter((sample) => sample.verdict === verdict).length}</b> {tally}
          </Fragment>
        ))}
      </p>
      {outdated && <p className={styles.outdatedNote}>{COPY.tryOutdated}</p>}
      <ul className={`${styles.samples} ${outdated ? styles.outdated : ''}`}>
        {samples.map((sample, index) => (
          <DryRunRow
            key={sample.id}
            stamp={DRY_RUN_VERDICTS.find(({ verdict }) => verdict === sample.verdict)?.stamp}
            tone={sample.verdict}
            label={sample.label}
            note={sampleNote(sample)}
            open={index === firstToRead}
          >
            <DryRunComparison
              stored={sample.stored}
              draft={sample.draft}
              changed={sample.changed}
              storedHeading={COPY.tryStored}
              nothing={COPY.tryNoAnswer}
              fieldLabel={answerLabel}
              describe={describeAnswer}
            />
          </DryRunRow>
        ))}
      </ul>
    </>
  );
}
