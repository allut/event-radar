import { useQuery } from '@tanstack/react-query';
import { adminApi } from '../../api/client';
import { RUNTIME_STATE_REPO_DEFAULT } from '../../_generated/sharedConstants';
import { ADMIN_LOADING_LABEL } from '../../constants/admin';
import { API, QUERY_KEYS } from '../../constants/api';
import { UI_STATE } from '../../constants/core';
import {
  RUNTIME_AREAS,
  RUNTIME_CONFIG_COPY,
  RUNTIME_STATE_ORPHANED,
  RUNTIME_STATE_STAMPS,
  RUNTIME_TALLY,
  type RuntimeState,
} from '../../constants/runtimeConfig';
import PageState from '../../components/PageState';
import styles from './AdminRuntimeConfig.module.css';

interface RuntimeValue {
  key: string;
  area: string;
  label: string;
  state: Exclude<RuntimeState, typeof RUNTIME_STATE_ORPHANED>;
  value: unknown;
}

interface OrphanedOverride {
  key: string;
  override: unknown;
}

interface RuntimeConfigResponse {
  values: RuntimeValue[];
  orphaned: OrphanedOverride[];
}

interface LedgerRow {
  key: string;
  label?: string;
  state: RuntimeState;
  value: unknown;
}

function formatValue(value: unknown): string {
  if (typeof value === 'string') return value;
  if (typeof value === 'boolean') return value ? RUNTIME_CONFIG_COPY.on : RUNTIME_CONFIG_COPY.off;
  return JSON.stringify(value);
}

function Tally({ values, orphaned }: RuntimeConfigResponse) {
  const counts = new Map<RuntimeState, number>([[RUNTIME_STATE_ORPHANED, orphaned.length]]);
  for (const { state } of values) counts.set(state, (counts.get(state) ?? 0) + 1);
  return (
    <ul className={styles.tally} aria-label={RUNTIME_CONFIG_COPY.tally}>
      {RUNTIME_TALLY.filter(({ state }) => state === RUNTIME_STATE_REPO_DEFAULT || counts.get(state)).map(({ state, label }) => (
        <li key={state}><b>{counts.get(state) ?? 0}</b> {label}</li>
      ))}
    </ul>
  );
}

function Ledger({ id, heading, note, valueColumn, rows }: {
  id: string;
  heading: string;
  note?: string;
  valueColumn: string;
  rows: LedgerRow[];
}) {
  return (
    <section>
      <header className={styles.areaHead}>
        <h2 id={id} className={styles.areaTitle}>{heading}</h2>
        {note && <p className={styles.areaNote}>{note}</p>}
      </header>
      <table className={styles.ledger} aria-labelledby={id}>
        <thead className={styles.srOnly}>
          <tr>
            <th scope="col">{RUNTIME_CONFIG_COPY.nameColumn}</th>
            <th scope="col">{RUNTIME_CONFIG_COPY.stateColumn}</th>
            <th scope="col">{valueColumn}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <td className={styles.nameCell}>
                {row.label && <div>{row.label}</div>}
                <div className={styles.key}>{row.key}</div>
              </td>
              <td className={styles.stateCell}>
                <span className={`${styles.stamp} ${styles[row.state]}`}>{RUNTIME_STATE_STAMPS[row.state]}</span>
              </td>
              <td>
                {row.value === null && row.state !== RUNTIME_STATE_ORPHANED ? (
                  <div className={`${styles.value} ${styles.placeholder}`}>{RUNTIME_CONFIG_COPY.notSupplied}</div>
                ) : (
                  <div className={styles.value}>{formatValue(row.value)}</div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

// Runtime config (#694): every value an admin can change without a deploy, with
// what applies now. Read-only until the write path lands.
export default function AdminRuntimeConfig() {
  const { data, isLoading, isError } = useQuery({
    queryKey: [QUERY_KEYS.adminRuntimeConfig],
    queryFn: () => adminApi.get<RuntimeConfigResponse>(API.adminRuntimeConfig),
  });
  const areas = [...new Set(data?.values.map((v) => v.area))];

  return (
    <div className={styles.page}>
      <div className={styles.head}>
        <div>
          <p className={styles.eyebrow}>{RUNTIME_CONFIG_COPY.eyebrow}</p>
          <h1 className={styles.title}>{RUNTIME_CONFIG_COPY.title}</h1>
          <p className={styles.lede}>{RUNTIME_CONFIG_COPY.lede}</p>
        </div>
        {data && <Tally {...data} />}
      </div>

      {isLoading ? (
        <PageState kind={UI_STATE.loading} message={ADMIN_LOADING_LABEL} inline />
      ) : isError || !data ? (
        <PageState kind={UI_STATE.error} message={RUNTIME_CONFIG_COPY.loadFailed} inline />
      ) : (
        <>
          {areas.map((area) => (
            <Ledger
              key={area}
              id={`area-${area}`}
              heading={RUNTIME_AREAS[area]?.label ?? area}
              note={RUNTIME_AREAS[area]?.note}
              valueColumn={RUNTIME_CONFIG_COPY.appliesColumn}
              rows={data.values.filter((v) => v.area === area)}
            />
          ))}
          {data.orphaned.length > 0 && (
            <Ledger
              id="orphaned-overrides"
              heading={RUNTIME_CONFIG_COPY.orphanedHeading}
              note={RUNTIME_CONFIG_COPY.orphanedNote}
              valueColumn={RUNTIME_CONFIG_COPY.storedColumn}
              rows={data.orphaned.map(({ key, override }) => ({ key, state: RUNTIME_STATE_ORPHANED, value: override }))}
            />
          )}
        </>
      )}
    </div>
  );
}
