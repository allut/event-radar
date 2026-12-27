import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { LOCALE_EN } from '../../_generated/sharedConstants';
import { TOTP_CODE_LENGTH } from '../../constants/auth';
import { RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import Modal from '../../components/Modal';
import type { RuntimeWrite } from '../../hooks/useRuntimeValueWrites';
import styles from './RuntimeDialogs.module.css';

interface StepUpDialogProps {
  write: RuntimeWrite;
  isSaving: boolean;
  error: string | null;
  onConfirm: (code: string) => void;
  onCancel: () => void;
}

/** Asks for a fresh authenticator code before a write to a private value. */
export default function StepUpDialog({ write, isSaving, error, onConfirm, onCancel }: StepUpDialogProps) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [code, setCode] = useState('');

  useEffect(() => {
    if (error) input.current?.focus();
  }, [error]);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (code.length < TOTP_CODE_LENGTH || isSaving) return;
    onConfirm(code);
    setCode(''); // a rejected code can't work a second time
  }

  return (
    <Modal admin open onClose={onCancel} title={COPY.stepUpTitle} locale={LOCALE_EN} initialFocusRef={input}>
      <form className={styles.body} onSubmit={submit} noValidate>
        <p className={styles.lead}>{COPY.stepUpLead[write.kind](write.row.label)}</p>
        <input
          ref={input}
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          className={`${styles.input} ${styles.code}`}
          aria-label={COPY.stepUpCode}
          aria-invalid={error ? true : undefined}
          aria-describedby={`${id}-error`}
          placeholder={'0'.repeat(TOTP_CODE_LENGTH)}
          maxLength={TOTP_CODE_LENGTH}
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
        />
        <p id={`${id}-error`} className={styles.error} role="alert">{error}</p>
        <div className={styles.buttons}>
          <button type="button" className={styles.plainButton} onClick={onCancel}>{COPY.cancel}</button>
          <button type="submit" className={styles.primaryButton} disabled={code.length < TOTP_CODE_LENGTH || isSaving}>
            {COPY.stepUpConfirm}
          </button>
        </div>
      </form>
    </Modal>
  );
}
