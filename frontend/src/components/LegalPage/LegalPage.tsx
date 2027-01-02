import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { t, ti } from '../../i18n';
import { titleWithBrand } from '../../utils/locale';
import { useAuth } from '../../hooks/useAuth';
import { useLogout } from '../../hooks/useLogout';
import { useLocaleMutation } from '../../hooks/useLocaleMutation';
import { useSeoMeta } from '../../hooks/useSeoMeta';
import { LEGAL_LOADERS, type LegalDocId } from '../../content/legal/loaders';
import { resolveLegalDoc } from '../../content/slotsGate';
import type { LegalDoc } from '../../content/legal/types';
import { FALLBACK_LOCALE, UI_STATE } from '../../constants/core';
import { isPromotionsSlotsEnabled } from '../../constants/sponsored';
import DocBlocks from '../DocBlocks';
import TopBar from '../TopBar';
import PageState from '../PageState';
import SeoTags from '../SeoTags';
import styles from './LegalPage.module.css';

const BLOCK_CLASSES = {
  paragraph: styles.body,
  link: styles.link,
  list: styles.list,
  orderedList: styles.orderedList,
  placeholder: styles.placeholder,
};

interface LegalPageProps {
  docId: LegalDocId;
  /** i18n key for the short page title (footer nav label / loading heading). */
  titleKey: string;
}

/** Structured legal-document page (Privacy, Terms). Lazy-loads the LegalDoc for
 * the active locale (falling back to the default locale), mirroring StaticPage's
 * TopBar + locale-mutation wiring but rendering rich sections instead of flat
 * paragraphs. */
export default function LegalPage({ docId, titleKey }: LegalPageProps) {
  const authed = useAuth();
  const handleLogout = useLogout();
  // No server data keyed to locale — the doc is re-loaded by the effect below —
  // so the invalidation key is an inert sentinel (matches StaticPage).
  const { locale, handleLocaleChange } = useLocaleMutation();
  const { pathname, hash } = useLocation();
  const seoMeta = useSeoMeta({ title: titleWithBrand(t(titleKey, locale), locale), locale, path: pathname });
  // Keyed by `${docId}:${locale}` so a stale-key load renders as loading without
  // a synchronous setState(null) in the effect (react-hooks/set-state-in-effect).
  const [result, setResult] = useState<
    { key: string; doc: LegalDoc } | { key: string; error: true } | null
  >(null);
  const currentKey = `${docId}:${locale}`;

  useEffect(() => {
    let active = true;
    const loaders = LEGAL_LOADERS[docId];
    // Load the active locale's chunk, falling back to the default locale's chunk
    // if it fails. A single outer .catch() surfaces an error state when even the
    // fallback fails (e.g. a stale dynamic-import chunk hash after a deploy) —
    // otherwise the rejection is unhandled and the page spins forever.
    const loadDoc = async (): Promise<LegalDoc> => {
      try {
        return resolveLegalDoc((await (loaders[locale] ?? loaders[FALLBACK_LOCALE])()).default, isPromotionsSlotsEnabled());
      } catch (err) {
        if (locale === FALLBACK_LOCALE) throw err;
        return resolveLegalDoc((await loaders[FALLBACK_LOCALE]()).default, isPromotionsSlotsEnabled());
      }
    };
    loadDoc()
      .then((doc) => {
        if (active) setResult({ key: currentKey, doc });
      })
      .catch(() => {
        if (active) setResult({ key: currentKey, error: true });
      });
    return () => {
      active = false;
    };
  }, [docId, locale, currentKey]);

  const current = result?.key === currentKey ? result : null;
  const doc = current && 'doc' in current ? current.doc : null;

  // createRoot replaces the prerendered DOM and the doc loads lazily, so the
  // browser's own hash jump fires before the sections exist (/ranking#relevance).
  useEffect(() => {
    if (!doc || !hash) return;
    document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [doc, hash]);
  const failed = current != null && 'error' in current;

  return (
    <div className={styles.page}>
      <SeoTags meta={seoMeta} />
      <TopBar
        locale={locale}
        onLocaleChange={handleLocaleChange}
        onLogout={handleLogout}
        authed={authed}
      />

      <main className={styles.main}>
        {failed ? (
          <PageState kind={UI_STATE.error} message={t('generic_error', locale)} />
        ) : doc === null ? (
          <PageState kind={UI_STATE.loading} message={t(titleKey, locale)} />
        ) : (
          <>
            {doc.draft && (
              <div className={styles.draft} role="note">
                <strong>{t('legal_draft_title', locale)}</strong>
                <span>{t('legal_draft_body', locale)}</span>
              </div>
            )}
            <h1 className={styles.title}>{doc.title}</h1>
            <p className={styles.lastUpdated}>
              {ti('legal_last_updated', locale, { date: doc.lastUpdated })}
            </p>
            <DocBlocks blocks={doc.intro} locale={locale} classes={BLOCK_CLASSES} />
            {doc.sections.map((section) => (
              <section key={section.heading} id={section.id} className={styles.section}>
                <h2 className={styles.h2}>{section.heading}</h2>
                <DocBlocks blocks={section.blocks} locale={locale} classes={BLOCK_CLASSES} />
              </section>
            ))}
          </>
        )}
      </main>
    </div>
  );
}
