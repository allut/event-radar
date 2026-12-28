import { Fragment } from 'react';
import { DRY_RUN_VERDICT_PASS } from '../../_generated/sharedConstants';
import { DRY_RUN_VERDICTS, LLM_ANSWER_FIELDS, RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import { describeAnswer, type PromptSample } from '../../lib/runtimeConfig';
import styles from './PromptSamples.module.css';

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
          <li key={sample.id}>
            <details open={index === firstToRead}>
              <summary className={styles.summary}>
                <span>
                  <span className={`${styles.stamp} ${styles[sample.verdict]}`}>
                    {DRY_RUN_VERDICTS.find(({ verdict }) => verdict === sample.verdict)?.stamp}
                  </span>
                </span>
                <span>
                  <span className={styles.label}>{sample.label}</span>
                  <span className={styles.note}>{sampleNote(sample)}</span>
                </span>
                <span className={styles.toggle} aria-hidden>
                  <span className={styles.show}>{COPY.show}</span>
                  <span className={styles.hide}>{COPY.hide}</span>
                </span>
              </summary>
              <Comparison sample={sample} />
            </details>
          </li>
        ))}
      </ul>
    </>
  );
}

function Comparison({ sample: { stored, draft, changed } }: { sample: PromptSample }) {
  const names = Object.keys({ ...stored, ...draft });
  const ordered = [...names.filter((name) => changed.includes(name)), ...names.filter((name) => !changed.includes(name))];
  return (
    <table className={styles.comparison}>
      <thead>
        <tr>
          <th scope="col">{COPY.tryField}</th>
          <th scope="col">{COPY.tryStored}</th>
          <th scope="col">{COPY.tryDrafted}</th>
        </tr>
      </thead>
      <tbody>
        {ordered.map((name, index) => (
          <tr key={name} className={changed.includes(name) ? styles.changed : undefined}>
            <th scope="row">{answerLabel(name)}</th>
            <td>{describeAnswer(stored[name])}</td>
            {draft ? (
              <td>{describeAnswer(draft[name])}</td>
            ) : (
              index === 0 && <td rowSpan={ordered.length} className={styles.noAnswer}>{COPY.tryNoAnswer}</td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
