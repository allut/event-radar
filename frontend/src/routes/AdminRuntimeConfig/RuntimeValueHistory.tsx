import { useId } from 'react';
import { useQuery } from '@tanstack/react-query';
import { adminApi } from '../../api/client';
import { ADMIN_LOADING_LABEL } from '../../constants/admin';
import { API, QUERY_KEYS } from '../../constants/api';
import { RUNTIME_CONFIG_COPY as COPY } from '../../constants/runtimeConfig';
import { describeOverride, type RuntimeHistoryEntry } from '../../lib/runtimeConfig';
import { formatAdminTimestamp } from '../../utils/intlFormat';
import styles from './RuntimeValuePanel.module.css';

interface RuntimeValueHistoryProps {
  valueKey: string;
  /** What the store holds now. Setting it again would change nothing. */
  current: unknown;
  onRestore: (value: unknown) => void;
}

export default function RuntimeValueHistory({ valueKey, current, onRestore }: RuntimeValueHistoryProps) {
  const headingId = useId();
  const { data, isError } = useQuery({
    queryKey: [QUERY_KEYS.adminRuntimeConfig, valueKey],
    queryFn: () => adminApi.get<{ history: RuntimeHistoryEntry[] }>(API.adminRuntimeValueHistory(valueKey)),
  });
  const entries = data?.history;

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
              const setTo = describeOverride(entry.new);
              return (
                <tr key={entry.id}>
                  <td>{when}</td>
                  <td>{entry.new === null ? COPY.historyCleared : COPY.historySaved}</td>
                  <td className={styles.setTo}>{setTo}</td>
                  <td className={styles.restoreCell}>
                    {JSON.stringify(entry.new) === JSON.stringify(current) ? (
                      index === 0 && <span className={styles.current}>{COPY.historyCurrent}</span>
                    ) : (
                      <button
                        type="button"
                        className={styles.restore}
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
