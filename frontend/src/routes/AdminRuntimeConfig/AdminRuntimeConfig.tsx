import { Fragment, useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { adminApi } from '../../api/client';
import { RUNTIME_STATE_REPO_DEFAULT } from '../../_generated/sharedConstants';
import { ADMIN_GENERIC_ERROR, ADMIN_LOADING_LABEL } from '../../constants/admin';
import { API, QUERY_KEYS } from '../../constants/api';
import { UI_STATE } from '../../constants/core';
import {
  RUNTIME_AREAS,
  RUNTIME_CONFIG_COPY,
  RUNTIME_FIELDS,
  RUNTIME_STATE_ORPHANED,
  RUNTIME_STATE_STAMPS,
  RUNTIME_TALLY,
  RUNTIME_TOAST_CLEAR_DELAY_MS,
  type RuntimeState,
} from '../../constants/runtimeConfig';
import PageState from '../../components/PageState';
import Toast from '../../components/Toast';
import Toggle from '../../components/Toggle';
import { storedOf, useRuntimeValueWrites, type RuntimeWrite } from '../../hooks/useRuntimeValueWrites';
import { useToast } from '../../hooks/useToast';
import {
  describeApplied,
  formatRuntimeValue,
  isPrivate,
  isSwitch,
  type OrphanedOverride,
  type RuntimeConfigResponse,
  type RuntimeValue,
} from '../../lib/runtimeConfig';
import { apiErrorMessage } from '../../utils/apiErrors';
import ConflictDialog from './ConflictDialog';
import RuntimeValuePanel from './RuntimeValuePanel';
import StepUpDialog from './StepUpDialog';
import styles from './AdminRuntimeConfig.module.css';

interface LedgerRow {
  key: string;
  label?: string;
  state: RuntimeState;
  value: unknown;
  warning?: string | null;
  /** The last cell: what an admin can do with this row. */
  action?: ReactNode;
  /** The open row's editor, in a row of its own underneath. */
  panel?: ReactNode;
}

/** What a landed write did, and when it applies. */
function savedMessage({ kind, row, value }: RuntimeWrite): string {
  const { toast } = RUNTIME_CONFIG_COPY;
  const area = RUNTIME_AREAS[row.area];
  const verb = value === null
    ? (isPrivate(row) ? toast.clear : toast.reset)
    : isSwitch(row) ? (value ? toast.on : toast.off) : toast[kind];
  return `${verb}: ${row.label}. ${RUNTIME_FIELDS[row.key]?.applies ?? (value === null ? area?.removed : area?.saved) ?? ''}`.trim();
}

const panelId = (key: string) => `runtime-value-${key}`;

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
            <th scope="col">{RUNTIME_CONFIG_COPY.actionColumn}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <Fragment key={row.key}>
            <tr className={row.panel ? styles.open : undefined}>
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
                  <div className={styles.value}>{formatRuntimeValue(row.value)}</div>
                )}
                {row.warning && <p className={styles.warning}><span aria-hidden>⚠ </span>{row.warning}</p>}
              </td>
              <td className={styles.actionCell}>{row.action}</td>
            </tr>
            {row.panel && (
              <tr id={panelId(row.key)}>
                <td colSpan={4} className={styles.panelCell}>{row.panel}</td>
              </tr>
            )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </section>
  );
}

// Runtime config (#694, #695): every value an admin can change without a deploy,
// with what applies now. A row opens in place; a switch saves from the row itself (#698).
export default function AdminRuntimeConfig() {
  const queryClient = useQueryClient();
  const { toast, showToast } = useToast();
  const [openKey, setOpenKey] = useState<string | null>(null);
  const writes = useRuntimeValueWrites(
    (write) => showToast(UI_STATE.success, savedMessage(write), RUNTIME_TOAST_CLEAR_DELAY_MS),
    (message) => showToast(UI_STATE.error, message),
  );
  const deleteOrphan = useMutation({
    mutationFn: ({ key, updated_at }: OrphanedOverride) =>
      adminApi.delete(API.adminRuntimeValue(key), { expected_updated_at: updated_at }),
    onSuccess: (_, { key }) => showToast(UI_STATE.success, RUNTIME_CONFIG_COPY.deleted(key)),
    onError: (err) => showToast(UI_STATE.error, apiErrorMessage(err, ADMIN_GENERIC_ERROR)),
    onSettled: () => queryClient.invalidateQueries({ queryKey: [QUERY_KEYS.adminRuntimeConfig] }),
  });
  const { data, isLoading, isError } = useQuery({
    queryKey: [QUERY_KEYS.adminRuntimeConfig],
    queryFn: () => adminApi.get<RuntimeConfigResponse>(API.adminRuntimeConfig),
  });
  const areas = [...new Set(data?.values.map((v) => v.area))];

  function valueRow(row: RuntimeValue): LedgerRow {
    const { key, label, state } = row;
    const open = openKey === key;
    const closed = isSwitch(row) ? RUNTIME_CONFIG_COPY.details : RUNTIME_CONFIG_COPY.edit;
    const action = open ? RUNTIME_CONFIG_COPY.close : closed;
    return {
      key,
      label,
      state,
      value: describeApplied(row),
      warning: row.warning,
      action: (
        <div className={styles.actions}>
          {isSwitch(row) && (
            <Toggle
              on={row.value === true}
              ariaLabel={label}
              disabled={writes.isSaving}
              onChange={(next) => writes.request({ kind: 'save', row, value: next, base: storedOf(row) })}
            />
          )}
          <button
            type="button"
            className={styles.rowButton}
            aria-expanded={open}
            aria-controls={open ? panelId(key) : undefined}
            aria-label={`${action} ${label}`}
            onClick={() => setOpenKey(open ? null : key)}
          >
            {action}
          </button>
        </div>
      ),
      panel: open && <RuntimeValuePanel row={row} writes={writes} />,
    };
  }

  function orphanRow(orphan: OrphanedOverride): LedgerRow {
    return {
      key: orphan.key,
      state: RUNTIME_STATE_ORPHANED,
      value: orphan.override,
      action: (
        <button
          type="button"
          className={styles.deleteButton}
          aria-label={`${RUNTIME_CONFIG_COPY.delete} ${orphan.key}`}
          disabled={deleteOrphan.isPending}
          onClick={() => deleteOrphan.mutate(orphan)}
        >
          {RUNTIME_CONFIG_COPY.delete}
        </button>
      ),
    };
  }

  return (
    <div className={styles.page}>
      {toast.status !== UI_STATE.idle && <Toast opaque status={toast.status} message={toast.message} />}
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
              rows={data.values.filter((v) => v.area === area).map(valueRow)}
            />
          ))}
          {data.orphaned.length > 0 && (
            <Ledger
              id="orphaned-overrides"
              heading={RUNTIME_CONFIG_COPY.orphanedHeading}
              note={RUNTIME_CONFIG_COPY.orphanedNote}
              valueColumn={RUNTIME_CONFIG_COPY.storedColumn}
              rows={data.orphaned.map(orphanRow)}
            />
          )}
        </>
      )}

      {writes.pending && (
        <StepUpDialog
          write={writes.pending}
          isSaving={writes.isSaving}
          error={writes.promptError}
          onConfirm={writes.confirm}
          onCancel={writes.cancel}
        />
      )}
      {writes.conflict && (
        <ConflictDialog
          row={writes.conflict.write.row}
          theirs={writes.conflict.theirs.value}
          mine={writes.conflict.write.value}
          onKeepTheirs={writes.keepTheirs}
          onKeepEditing={writes.keepEditing}
          onSaveMine={writes.saveMine}
        />
      )}
    </div>
  );
}
