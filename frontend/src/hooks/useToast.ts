import { useRef, useState } from 'react';
import { SAVE_MSG_CLEAR_DELAY_MS, UI_STATE, TOAST_IDLE, type ToastState } from '../constants/core';

export interface UseToastResult {
  toast: ToastState;
  showToast: (status: typeof UI_STATE.success | typeof UI_STATE.error, message: string, clearAfterMs?: number) => void;
}

/** Local toast state with auto-clear, shared by any page that needs a
 * transient success/error confirmation (mirrors the pattern Settings used
 * inline before it was promoted here). */
export function useToast(): UseToastResult {
  const [toast, setToast] = useState<ToastState>(TOAST_IDLE);
  const clearTimer = useRef<ReturnType<typeof setTimeout>>(undefined);

  function showToast(status: typeof UI_STATE.success | typeof UI_STATE.error, message: string, clearAfterMs = SAVE_MSG_CLEAR_DELAY_MS) {
    // An earlier success must not clear this message when its time is up.
    clearTimeout(clearTimer.current);
    setToast({ status, message });
    if (status === UI_STATE.success) {
      clearTimer.current = setTimeout(() => setToast(TOAST_IDLE), clearAfterMs);
    }
  }

  return { toast, showToast };
}
