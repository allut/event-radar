import { useId } from 'react';
import { useQuery } from '@tanstack/react-query';
import { adminApi } from '../../api/client';
import { ADMIN_LOADING_LABEL } from '../../constants/admin';
import { API, QUERY_KEYS } from '../../constants/api';
import { RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import { describeOverride, isPrivate, type RuntimeHistoryEntry, type RuntimeValue } from '../../lib/runtimeConfig';
import { formatAdminTimestamp } from '../../utils/intlFormat';
import styles from './RuntimeValuePanel.module.css';

interface RuntimeValueHistoryProps {
  row: RuntimeValue;
  disabled: boolean;
  onRestore: (value: unknown) => void;
}

export default function RuntimeValueHistory({ row, disabled, onRestore }: RuntimeValueHistoryProps) {
  const headingId = useId();
  const { data, isError } = useQuery({
    queryKey: [QUERY_KEYS.adminRuntimeConfig, row.key],
    queryFn: () => adminApi.get<{ history: RuntimeHistoryEntry[] }>(API.adminRuntimeValueHistory(row.key)),
  });
  const entries = data?.history;
  const removed = isPrivate(row) ? COPY.historyCleared : COPY.historyReset;

  return (
    <div>
      <h3 id={headingId} className={styles.label}>{COPY.history}</h3>
      {entries && entries.length > 0 ? (
        <table className={styles.history} aria-labelledby={headingId}>
          <thead>
            <tr>
              <th scope="col">{COPY.historyWhen}</th>
              <th scope="col">{COPY.historyChange}</th>
              <th scope="col">{COPY.historySetTo}</th>
              <th scope="col"><span className={styles.srOnly}>{COPY.actionColumn}</span></th>
            </tr>
          </thead>
          <tbody>
            {entries.map((entry, index) => {
              const when = formatAdminTimestamp(entry.created_at);
              const setTo = describeOverride(row, entry.new);
              return (
                <tr key={entry.id}>
                  <td>{when}</td>
                  <td>{entry.new === null ? removed : COPY.historySaved}</td>
                  <td className={styles.setTo}>{setTo}</td>
                  <td className={styles.restoreCell}>
                    {/* Setting what the store already holds would change nothing. */}
                    {JSON.stringify(entry.new) === JSON.stringify(row.override) ? (
                      index === 0 && <span className={styles.current}>{COPY.historyCurrent}</span>
                    ) : (
                      <button
                        type="button"
                        className={styles.restore}
                        disabled={disabled}
                        aria-label={COPY.restoreLabel(setTo, when)}
                        onClick={() => onRestore(entry.new)}
                      >
                        {COPY.restore}
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <p className={styles.hint}>
          {isError ? COPY.historyFailed : entries ? COPY.historyEmpty : ADMIN_LOADING_LABEL}
        </p>
      )}
    </div>
  );
}
