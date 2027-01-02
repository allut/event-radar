import { Fragment } from 'react';
import { Link } from 'react-router-dom';
import { CONTENT_LINK_SCHEMES, FALLBACK_LOCALE } from '../../constants/core';
import { OPERATOR_FIELD_LABELS, OPERATOR_IDENTITY } from '../../constants/operator';
import type { LegalBlock, LegalInline } from '../../content/legal/types';
import { useLocalePath } from '../../hooks/useLocalePath';
import { inlineText, safeUrl } from '../../utils/html';

interface DocBlocksProps {
  /** A resolved doc's blocks: every list item is a bare inline run. */
  blocks: LegalBlock[];
  locale: string;
  /** The page's own classes; the blocks have no look of their own. */
  classes: { paragraph: string; link: string; list: string; orderedList?: string; placeholder?: string };
}

/** The paragraphs and lists of a structured first-party doc (legal pages, FAQ
 * answers). Inline content is structured data, never raw HTML, so it needs no
 * sanitization. */
export default function DocBlocks({ blocks, locale, classes }: DocBlocksProps) {
  const localePath = useLocalePath();

  /** One inline run: text, a locale-prefixed router link (`to`), an external
   * link (`href`) or an Operator identity field. */
  function inline(part: LegalInline): React.ReactNode {
    if (typeof part === 'string') return <Fragment key={`t:${part}`}>{part}</Fragment>;
    if ('operator' in part) {
      const value = OPERATOR_IDENTITY[part.operator];
      if (value !== null) return <Fragment key={`o:${part.operator}`}>{value}</Fragment>;
      const label = OPERATOR_FIELD_LABELS[part.operator][locale] ?? OPERATOR_FIELD_LABELS[part.operator][FALLBACK_LOCALE];
      return (
        <mark key={`o:${part.operator}`} className={classes.placeholder} data-operator-field={part.operator}>
          {`\u27E8${label}\u27E9`}
        </mark>
      );
    }
    if ('to' in part) {
      return (
        <Link key={`l:${part.to}:${part.text}`} className={classes.link} to={localePath(part.to)}>
          {part.text}
        </Link>
      );
    }
    const href = safeUrl(part.href, CONTENT_LINK_SCHEMES);
    if (!href) return <Fragment key={`a:${part.href}`}>{part.text}</Fragment>;
    return (
      <a key={`a:${part.href}`} className={classes.link} href={href} rel="noopener noreferrer">
        {part.text}
      </a>
    );
  }

  return (
    <>
      {blocks.map((block) => {
        if (block.kind === 'p') {
          return (
            <p key={`p:${inlineText(block.content)}`} className={classes.paragraph}>
              {block.content.map(inline)}
            </p>
          );
        }
        const List = block.kind;
        const items = block.items as LegalInline[][];
        return (
          <List
            key={`${block.kind}:${inlineText(items[0] ?? [])}`}
            className={block.kind === 'ol' ? classes.orderedList : classes.list}
          >
            {items.map((item) => (
              <li key={inlineText(item)}>{item.map(inline)}</li>
            ))}
          </List>
        );
      })}
    </>
  );
}
