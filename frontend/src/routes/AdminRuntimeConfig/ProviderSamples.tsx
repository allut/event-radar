import { DRY_RUN_VERDICT_TRUNCATED, LOCALE_EN } from '../../_generated/sharedConstants';
import { PROVIDER_VERDICTS, RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import type { ProviderDryRun, ProviderSample } from '../../lib/runtimeConfig';
import { formatCount } from '../../utils/intlFormat';
import DryRunTally from './DryRunTally';
import rows from './DryRunRows.module.css';
import styles from './ProviderSamples.module.css';

const count = (n: number) => formatCount(n, LOCALE_EN);

/** What the provider says about the model and the account, where it says anything. */
function reportedFacts({ context_window, requests_today, tokens_this_minute }: ProviderDryRun): [string, string][] {
  const facts: [string, string | null][] = [
    [COPY.tryContextWindow, context_window !== null ? COPY.tryTokens(count(context_window)) : null],
    [COPY.tryRequestsToday, requests_today ? COPY.tryLeft(count(requests_today.left), count(requests_today.limit)) : null],
    [
      COPY.tryTokensThisMinute,
      tokens_this_minute ? COPY.tryLeft(count(tokens_this_minute.left), count(tokens_this_minute.limit)) : null,
    ],
  ];
  return facts.filter((fact): fact is [string, string] => fact[1] !== null);
}

/** How a draft of an LLM provider's settings did on each stored input. */
export default function ProviderSamples({ result, outdated }: { result: ProviderDryRun; outdated: boolean }) {
  const { samples } = result;
  if (samples.length === 0) return <p className={rows.hint} role="status">{COPY.tryProviderNoSamples}</p>;
  const facts = reportedFacts(result);
  const dimmed = outdated ? rows.outdated : '';
  return (
    <>
      <DryRunTally verdicts={PROVIDER_VERDICTS} samples={samples} />
      {outdated && <p className={rows.outdatedNote}>{COPY.tryOutdated}</p>}
      <ul className={`${rows.samples} ${dimmed}`}>
        {samples.map((sample) => <SampleRow key={sample.id} sample={sample} />)}
      </ul>
      {facts.length > 0 && (
        <dl className={`${styles.facts} ${dimmed}`}>
          {facts.map(([name, value]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </>
  );
}

function SampleRow({ sample }: { sample: ProviderSample }) {
  const { verdict, label, completion_tokens: tokens, max_tokens: max, error } = sample;
  const truncated = verdict === DRY_RUN_VERDICT_TRUNCATED;
  const note = truncated ? COPY.tryCutOff : error;
  return (
    <li className={`${styles.row} ${truncated ? styles.cutOff : ''}`}>
      <span>
        <span className={`${rows.stamp} ${rows[verdict]}`}>
          {PROVIDER_VERDICTS.find((texts) => texts.verdict === verdict)?.stamp}
        </span>
      </span>
      <span>
        <span className={rows.label}>{label}</span>
        {note && <span className={rows.note}>{note}</span>}
      </span>
      {tokens !== null && (
        <span className={styles.usage}>
          <span className={styles.tokens}><b>{count(tokens)}</b>{COPY.tryOfTokens(count(max))}</span>
          <span className={styles.gauge} aria-hidden>
            <span style={{ width: `${Math.min(tokens / max, 1) * 100}%` }} />
          </span>
        </span>
      )}
    </li>
  );
}
