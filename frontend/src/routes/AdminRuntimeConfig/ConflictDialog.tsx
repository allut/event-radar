import { LOCALE_EN } from '../../_generated/sharedConstants';
import { RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import Modal from '../../components/Modal';
import { describeOverride, isSwitch, type RuntimeValue } from '../../lib/runtimeConfig';
import styles from './RuntimeDialogs.module.css';

interface ConflictDialogProps {
  row: RuntimeValue;
  theirs: unknown;
  mine: unknown;
  onKeepTheirs: () => void;
  onKeepEditing: () => void;
  onSaveMine: () => void;
}

/** Someone else saved the value first: shows theirs against mine. Dismissing it
 * keeps the draft, so no choice is made by accident. A switch has no draft to edit. */
export default function ConflictDialog({ row, theirs, mine, onKeepTheirs, onKeepEditing, onSaveMine }: ConflictDialogProps) {
  return (
    <Modal admin wide open onClose={onKeepEditing} title={COPY.conflictTitle(row.label)} locale={LOCALE_EN}>
      <div className={styles.body}>
        <p className={styles.lead}>{COPY.conflictLead}</p>
        <dl className={styles.versions}>
          <div>
            <dt>{COPY.conflictTheirs}</dt>
            <dd>{describeOverride(row, theirs)}</dd>
          </div>
          <div>
            <dt>{COPY.conflictMine}</dt>
            <dd>{describeOverride(row, mine)}</dd>
          </div>
        </dl>
        <div className={styles.buttons}>
          <button type="button" className={styles.plainButton} onClick={onKeepTheirs}>{COPY.keepTheirs}</button>
          {!isSwitch(row) && (
            <button type="button" className={styles.plainButton} onClick={onKeepEditing}>{COPY.keepEditing}</button>
          )}
          <button type="button" className={styles.primaryButton} onClick={onSaveMine}>{COPY.saveMine}</button>
        </div>
      </div>
    </Modal>
  );
}
