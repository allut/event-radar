import { UI_STATE } from '../../constants/core';
import styles from './Toast.module.css';

interface ToastProps {
  status: typeof UI_STATE.success | typeof UI_STATE.error;
  message: string;
  /** An opaque ground, for a message long enough to cover the page title. */
  opaque?: boolean;
}

export default function Toast({ status, message, opaque }: ToastProps) {
  const ground = opaque ? ` ${styles.opaque}` : '';
  if (status === UI_STATE.success) {
    return <div className={`${styles.toastSuccess}${ground}`} role="status">{message}</div>;
  }
  return <div className={`${styles.toastError}${ground}`} role="alert">{message}</div>;
}
