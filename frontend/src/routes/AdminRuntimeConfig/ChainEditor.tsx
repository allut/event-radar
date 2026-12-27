import { useEffect, useRef, type RefObject } from 'react';
import { RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import { fieldLabel, type RuntimeValueField } from '../../lib/runtimeConfig';
import styles from './RuntimeValuePanel.module.css';

interface ChainEditorProps {
  label: string;
  /** The element that says why the server refused it. */
  noteId: string;
  /** Every provider Event Radar defines, in the chain or not. */
  providers: RuntimeValueField[];
  chain: string[];
  readOnly: boolean;
  listRef: RefObject<HTMLOListElement>;
  onChange: (chain: string[]) => void;
}

// A row's buttons, in the order they stand.
const UP = 0;
const DOWN = 1;
const DROP = 2;

/** The LLM provider chain: an ordered list whose providers move and drop out. It
 * can't add one, and it keeps the last one. */
export default function ChainEditor({ label, noteId, providers, chain, readOnly, listRef, onChange }: ChainEditorProps) {
  // The button to focus once the list has changed: the one just pressed moves with
  // its row, or goes away with it.
  const focusNext = useRef<{ row: number; button: number } | null>(null);
  const labelOf = (name: string) => fieldLabel(providers, name);
  const off = providers.filter(({ name }) => !chain.includes(name));

  useEffect(() => {
    if (!focusNext.current) return;
    const { row, button } = focusNext.current;
    focusNext.current = null;
    const buttons = [...(listRef.current?.children[row]?.querySelectorAll('button') ?? [])];
    const target = buttons[button]?.disabled ? buttons.find((other) => !other.disabled) : buttons[button];
    (target ?? listRef.current)?.focus();
  }, [chain, listRef]);

  function move(from: number, button: typeof UP | typeof DOWN) {
    const to = button === UP ? from - 1 : from + 1;
    const next = [...chain];
    [next[from], next[to]] = [next[to], next[from]];
    focusNext.current = { row: to, button };
    onChange(next);
  }

  function drop(at: number) {
    // The row that takes its place, or the new last one.
    focusNext.current = { row: Math.min(at, chain.length - 2), button: DROP };
    onChange(chain.filter((_, index) => index !== at));
  }

  return (
    <>
      <ol ref={listRef} tabIndex={-1} className={styles.chain} aria-label={label} aria-describedby={noteId}>
        {chain.map((name, index) => (
          <li key={name} className={styles.chainItem}>
            <span className={styles.chainName}>{labelOf(name)}</span>
            <span className={styles.chainButtons}>
              <button
                type="button"
                className={styles.chainButton}
                aria-label={COPY.moveUpLabel(labelOf(name))}
                disabled={readOnly || index === 0}
                onClick={() => move(index, UP)}
              >
                {COPY.moveUp}
              </button>
              <button
                type="button"
                className={styles.chainButton}
                aria-label={COPY.moveDownLabel(labelOf(name))}
                disabled={readOnly || index === chain.length - 1}
                onClick={() => move(index, DOWN)}
              >
                {COPY.moveDown}
              </button>
              <button
                type="button"
                className={styles.chainButton}
                aria-label={COPY.dropLabel(labelOf(name))}
                disabled={readOnly || chain.length === 1}
                onClick={() => drop(index)}
              >
                {COPY.drop}
              </button>
            </span>
          </li>
        ))}
      </ol>
      {off.length > 0 && <p className={styles.chainOff}>{COPY.chainOff(off.map((provider) => provider.label))}</p>}
    </>
  );
}
