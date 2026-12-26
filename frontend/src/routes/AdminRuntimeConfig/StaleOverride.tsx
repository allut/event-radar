import { RUNTIME_STATE_STALE } from '../../_generated/sharedConstants';
import { RUNTIME_CONFIG_COPY as COPY, RUNTIME_STATE_STAMPS } from '../../constants/runtimeConfig';
import { describeStale, formatRuntimeValue, isLongText, sameValue, type RuntimeValue } from '../../lib/runtimeConfig';
import LineDiff from './LineDiff';
import styles from './RuntimeValuePanel.module.css';

interface StaleOverrideProps {
  row: RuntimeValue;
  disabled: boolean;
  onKeepMine: () => void;
  onUseNewDefault: () => void;
  onStartAgain: () => void;
}

/** The repo default changed under an override: shows both defaults against it,
 * and the ways to reconcile them. An override that already says what the new
 * default does has only one: a save would drop it too. A long text shows what the
 * default changed; what the override changes is beside the editor. */
export default function StaleOverride({ row, disabled, onKeepMine, onUseNewDefault, onStartAgain }: StaleOverrideProps) {
  const redundant = sameValue(row.override, row.default);
  return (
    <div role="group" aria-label={RUNTIME_STATE_STAMPS[RUNTIME_STATE_STALE]}>
      {isLongText(row) ? (
        <div className={styles.compared}>
          <h3 className={styles.label}>{COPY.staleDiff}</h3>
          <LineDiff label={COPY.staleDiff} from={formatRuntimeValue(row.written_against)} to={formatRuntimeValue(row.default)} />
        </div>
      ) : (
        <StaleVersions row={row} />
      )}
      <div className={styles.buttons}>
        {!redundant && (
          <button type="button" className={styles.plainButton} disabled={disabled} onClick={onKeepMine}>{COPY.keepMine}</button>
        )}
        <button type="button" className={styles.plainButton} disabled={disabled} onClick={onUseNewDefault}>
          {COPY.useNewDefault}
        </button>
        {!redundant && (
          <button type="button" className={styles.plainButton} disabled={disabled} onClick={onStartAgain}>{COPY.startAgain}</button>
        )}
      </div>
    </div>
  );
}

function StaleVersions({ row }: { row: RuntimeValue }) {
  const versions = describeStale(row);
  return (
    <dl className={styles.versions}>
      <div>
        <dt className={styles.label}>{COPY.staleThen}</dt>
        <dd className={styles.version}>{versions.then}</dd>
      </div>
      <div>
        <dt className={styles.label}>{COPY.staleNow}</dt>
        <dd className={styles.version}>{versions.now}</dd>
      </div>
      <div>
        <dt className={styles.label}>{COPY.staleOverride}</dt>
        <dd className={styles.version}>{versions.override}</dd>
      </div>
    </dl>
  );
}
