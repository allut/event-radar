import {
  CARD_OUTCOME_STAMPS,
  LISTING_CARD_FIELDS,
  RUNTIME_CONFIG_COPY as COPY,
  SELECTOR_CARD_FIELDS,
  SELECTOR_URL_FIELDS,
  SELECTOR_VERDICT_STAMPS,
} from '../../constants/runtimeConfig';
import {
  cardNote,
  cardOutcome,
  describeCardField,
  foundOn,
  groupCards,
  verdictReasons,
  type SelectorCard,
  type SelectorDryRun,
} from '../../lib/selectorDryRun';
import { safeUrl } from '../../utils/html';
import DryRunComparison from './DryRunComparison';
import DryRunRow from './DryRunRow';
import styles from './DryRunRows.module.css';

interface SelectorCardsProps {
  result: SelectorDryRun;
  /** Whether the source's listing page was tried, or only one event's page. */
  listed: boolean;
  outdated: boolean;
}

/** What the draft selectors found on the live site, next to the stored ones (#703). */
export default function SelectorCards({ result, listed, outdated }: SelectorCardsProps) {
  const { verdict, cards } = result;
  if (verdict === null) return <p className={styles.hint} role="status">{COPY.tryNoEvent}</p>;
  const [first, ...others] = cards;
  return (
    <>
      <div className={styles.verdict} role="status">
        <span>
          <span className={`${styles.stamp} ${styles[verdict]}`}>{SELECTOR_VERDICT_STAMPS[verdict]}</span>
        </span>
        <div>
          {verdictReasons(result, listed).map((reason) => <p key={reason} className={styles.reason}>{reason}</p>)}
        </div>
      </div>
      {outdated && <p className={styles.outdatedNote}>{COPY.tryOutdated}</p>}
      <div className={outdated ? styles.outdated : undefined}>
        {listed && <Coverage result={result} />}
        <ul className={styles.samples}>
          {first && <CardRow card={first} open />}
          {groupCards(others).map((group) => <CardGroup key={cardOutcome(group[0]) + cardNote(group[0])} cards={group} />)}
        </ul>
      </div>
    </>
  );
}

/** How many cards each field was found on: a dead selector stands out as a drop. */
function Coverage({ result }: { result: SelectorDryRun }) {
  const rows: [string, number, number][] = [
    [COPY.tryCards, result.stored_count, result.draft_count],
    ...LISTING_CARD_FIELDS.map((name): [string, number, number] =>
      [SELECTOR_CARD_FIELDS[name], foundOn(result, 'stored', name), foundOn(result, 'draft', name)]),
  ];
  return (
    <table className={styles.coverage}>
      <thead>
        <tr>
          <th scope="col">{COPY.tryFoundOn}</th>
          <th scope="col">{COPY.tryStoredSelectors}</th>
          <th scope="col">{COPY.tryDrafted}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, stored, draft]) => (
          <tr key={label} className={draft < stored ? styles.worse : draft > stored ? styles.better : undefined}>
            <th scope="row">{label}</th>
            <td>{stored}</td>
            <td>{draft}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Cards that came out the same way, on one line. */
function CardGroup({ cards }: { cards: SelectorCard[] }) {
  const [first] = cards;
  if (cards.length === 1) return <CardRow card={first} />;
  const outcome = cardOutcome(first);
  return (
    <DryRunRow
      stamp={CARD_OUTCOME_STAMPS[outcome]}
      tone={outcome}
      label={COPY.tryMoreCards(cards.length)}
      note={cardNote(first, cards.length)}
    >
      <ul className={`${styles.samples} ${styles.group}`}>
        {cards.map((card) => <CardRow key={card.id} card={card} />)}
      </ul>
    </DryRunRow>
  );
}

function CardRow({ card, open }: { card: SelectorCard; open?: boolean }) {
  const outcome = cardOutcome(card);
  return (
    <DryRunRow
      stamp={CARD_OUTCOME_STAMPS[outcome]}
      tone={outcome}
      label={card.label ?? COPY.tryNoTitle}
      note={cardNote(card)}
      open={open}
    >
      <DryRunComparison
        stored={card.stored}
        draft={card.draft}
        changed={card.changed}
        storedHeading={COPY.tryStoredSelectors}
        nothing={COPY.tryNoCard}
        fieldLabel={(name) => SELECTOR_CARD_FIELDS[name] ?? name}
        describe={(value, name) => (
          <CardValue value={value as string | null} name={name} lost={value === null && card.newly_missing.includes(name)} />
        )}
      />
    </DryRunRow>
  );
}

function CardValue({ value, name, lost }: { value: string | null; name: string; lost: boolean }) {
  const text = describeCardField(name, value);
  if (lost) return <span className={styles.lostValue}>{text}</span>;
  // Scraped, so it may hold any scheme.
  const href = SELECTOR_URL_FIELDS.includes(name) ? safeUrl(value) : null;
  return href ? <a className={styles.link} href={href} target="_blank" rel="noopener noreferrer">{text}</a> : text;
}
