import { AKI_URL, CONTACT_EMAIL, CONTACT_MAILTO } from '../../constants/core';
import type { LegalDoc } from './types';

const doc: LegalDoc = {
  title: 'Privacy Policy',
  lastUpdated: '2027-01-01',
  lastUpdatedSlots: '2027-01-01',
  intro: [
    {
      kind: 'p',
      content: [
        'Event Radar ("we", "us", "the Service") is an event-discovery service for Tallinn, Estonia. This policy explains what personal data we collect, why, how long we keep it, who we share it with, and the rights you have under the EU General Data Protection Regulation (GDPR).',
      ],
    },
  ],
  sections: [
    {
      heading: '1. Who is responsible for your data (Controller)',
      blocks: [
        {
          kind: 'p',
          content: [
            'The data controller is ',
            { operator: 'name' },
            ', ',
            { operator: 'seat' },
            '. For any privacy question or to exercise your rights, contact ',
            { text: CONTACT_EMAIL, href: CONTACT_MAILTO },
            '.',
          ],
        },
      ],
    },
    {
      heading: '2. What we collect',
      blocks: [
        {
          kind: 'ul',
          items: [
            ['Your email address — you sign in with a one-time "magic link"; we use no passwords.'],
            ['Your preferences — interface language (Estonian, English or Russian) and, optionally, your home city.'],
            ['Your taste profile — the personas you pick during onboarding, used to personalise your feed.'],
            ['Your activity in the app — the events you like, dislike, bookmark, view, or whose ticket links you click. We use these signals to rank and personalise your "Daily 5".'],
            ['Email digest preference — whether you have opted in to the daily email digest.'],
            ['If you sign in with Google — your Google account identifier and the email address and verification status Google reports; we never request or receive your name or photo.'],
            ['Technical data — your IP address and standard request information, processed transiently for security, rate-limiting and abuse prevention, and short-lived server logs.'],
            {
              content: [
                'Your Email ad consent record, if you turn it on or off: whether it is on, when you gave or withdrew it, which wording you agreed to, where you did it (Settings, an email link or a digest unsubscribe) and your language.',
              ],
              gate: 'slotsOn',
            },
            {
              content: [
                'Which ad your Daily 5 was assigned each day: the ad and the date. We use it to keep the ad steady through the day, to rest it for three days and to count how many people an ad reached.',
              ],
              gate: 'slotsOn',
            },
          ],
        },
        {
          kind: 'p',
          content: [
            'We do not collect passwords, payment data, precise/GPS location, or special-category (sensitive) data such as health, religion or ethnicity.',
          ],
        },
      ],
    },
    {
      heading: '3. Why we process it, and our legal basis (GDPR Art. 6)',
      blocks: [
        {
          kind: 'ul',
          items: [
            ['To provide the Service — sign-in, your account, and the personalised feed: performance of a contract and our legitimate interest in operating the Service (Art. 6(1)(b),(f)).'],
            ['The email digest, for accounts created on or after 15 October 2026 — your consent (Art. 6(1)(a)); opt-in, and withdrawable at any time.'],
            ['The email digest, for accounts created before 15 October 2026 — these accounts were subscribed by default, so we rely on our legitimate interest in keeping existing users informed (Art. 6(1)(f)) and the existing-customer exception in § 103¹ of the Estonian Information Society Services Act. Every digest email has an unsubscribe link, and you can switch the digest off in Settings at any time.'],
            {
              content: [
                'Showing ads on Explore and the Daily 5 — Sponsored slots are chosen by context, never by your interests. For the Daily 5 slot we store, per user and day, which ad you were assigned, and we apply your own exclusions (events you disliked, reported, saved or liked) and a three-day rest before the same ad can return. Our legitimate interest is delivering the ads organizers pay for without showing you an event you already rejected or the same ad too often (Art. 6(1)(f)).',
              ],
              gate: 'slotsOn',
            },
            {
              content: [
                'Measuring ads — we count how often each ad was shown and opened, as daily totals per ad that contain nothing about you. Our legitimate interest is delivering and reporting the ads organizers pay for (Art. 6(1)(f)).',
              ],
              gate: 'slotsOn',
            },
            {
              content: [
                'Ads in the digest email — your separate consent (Art. 6(1)(a); § 103¹ of the Estonian Information Society Services Act). Off unless you turn it on, and withdrawable from Settings or any email that carries an ad.',
              ],
              gate: 'slotsOn',
            },
            {
              content: [
                'We choose which ad you see from the day and the ads available, never from your activity or interests.',
              ],
              gate: 'slotsOn',
            },
            ['Security, rate-limiting, abuse prevention and logging — our legitimate interest in keeping the Service safe and available (Art. 6(1)(f)).'],
          ],
        },
      ],
    },
    {
      heading: '4. Cookies, local storage and device access',
      blocks: [
        {
          kind: 'p',
          content: [
            'We use one strictly-necessary cookie: a signed, httpOnly session cookie that keeps you signed in. It carries no advertising or tracking purpose and cannot be read by scripts running on the page. Because it is strictly necessary for the Service to function, no cookie-consent banner is required. If you sign in with Google, we also set a second strictly-necessary cookie for the few minutes it takes to complete sign-in — a signed, httpOnly, single-use state cookie that protects the sign-in against cross-site request forgery; it is deleted as soon as sign-in finishes, whether it succeeds or fails, and no Google-set cookie ever touches our site. Your language choice, and a boolean "you’re signed in" flag that carries no credential, are stored in your browser’s local storage. We run no analytics or advertising trackers: no third-party analytics script loads, and nothing is stored on or read from your device for measurement. When you are signed in, the app tells our own server which events you view and whose ticket links you click; that feeds your personalised “Daily 5”, which you asked for by signing in, and is strictly necessary for that feature.',
          ],
        },
        {
          kind: 'p',
          content: [
            'We do not track whether you open our emails: they contain no tracking pixel and no links that identify you. When you follow an ad to its event page, that visit is added to an anonymous daily total for the ad. It is not linked to you or your email address.',
          ],
          gate: 'slotsOn',
        },
      ],
    },
    {
      heading: '5. Who we share data with (processors and recipients)',
      blocks: [
        {
          kind: 'p',
          content: [
            'We never sell your data or share it with advertisers. We use a small set of service providers who process data only on our instructions, under data-processing agreements:',
          ],
          gate: 'slotsOff',
        },
        {
          kind: 'p',
          content: [
            'We never sell your personal data or share it with advertisers. Organizers who pay for an ad receive only anonymous daily totals of how often it was shown and opened, never who saw or clicked it. We use a small set of service providers who process data only on our instructions, under data-processing agreements:',
          ],
          gate: 'slotsOn',
        },
        {
          kind: 'ul',
          items: [
            ['Neon — database hosting (EU region, Frankfurt, Germany).'],
            ['Render — backend application hosting.'],
            ['Cloudflare — frontend hosting (Cloudflare Pages).'],
            ['Google — if you use Google sign-in, verification of your sign-in identity. For sign-in, Google acts in two capacities: as our processor when it issues the token, and independently — in its own capacity as an identity provider, not on our instructions — when it vouches for who you are.'],
            ['Resend — delivery of sign-in and digest emails.'],
          ],
        },
        {
          kind: 'p',
          content: [
            'Providers that process event data only, never your personal data: our language-model providers (Groq, Cloudflare Workers AI) classify public event listings; OpenStreetMap Nominatim geocodes event venue addresses; cron-job.org starts a rebuild and a check of our website once a day. We may also disclose data where required by law.',
          ],
        },
      ],
    },
    {
      heading: '6. International transfers',
      blocks: [
        {
          kind: 'p',
          content: [
            'Your core account data is stored in the EU (Frankfurt, Germany). Some providers (e.g. Render, Cloudflare) are US-based; where personal data is transferred outside the EEA, it is protected by the European Commission’s Standard Contractual Clauses and the providers’ data-processing terms.',
          ],
        },
      ],
    },
    {
      heading: '7. How long we keep it',
      blocks: [
        {
          kind: 'ul',
          items: [
            ['Sign-in (session) tokens: 2 days; they are signed, not stored on our servers.'],
            ['Magic-link tokens: 7 days, single-use.'],
            ['Technical/audit records (raw ingest data, request/processing logs): up to 90 days.'],
            ['Feed snapshots and cached ranking scores: up to 30 days.'],
            ['Account data (email, preferences, taste profile, feedback): kept while your account is active, and deleted on request (see below). We keep event listings indefinitely, but these are public event information, not personal data about you.'],
            {
              content: [
                'Email ad consent record: kept while your account exists and deleted with it.',
              ],
              gate: 'slotsOn',
            },
            {
              content: ['Which ad your Daily 5 was assigned each day: up to 30 days.'],
              gate: 'slotsOn',
            },
            {
              content: [
                'Anonymous daily ad totals: kept without a time limit. They contain no personal data.',
              ],
              gate: 'slotsOn',
            },
          ],
        },
      ],
    },
    {
      heading: '8. Your rights',
      blocks: [
        {
          kind: 'p',
          content: [
            'Under the GDPR you have the right to: access your data; rectify inaccurate data; erase your data ("right to be forgotten"); restrict or object to processing; data portability; and to withdraw consent at any time (this does not affect processing already carried out). You can unsubscribe from the digest from any digest email or from the unsubscribe page. To exercise any right, email ',
            { text: CONTACT_EMAIL, href: CONTACT_MAILTO },
            '; we respond within one month. You also have the right to lodge a complaint with your supervisory authority — in Estonia, the Andmekaitse Inspektsioon (Estonian Data Protection Inspectorate), ',
            { text: AKI_URL, href: AKI_URL },
            '.',
          ],
        },
        {
          kind: 'p',
          content: [
            'You can withdraw your Email ad consent at any time in Settings, or without signing in from "Stop ads in this email" in any email that carries an ad. Unsubscribing from the digest also withdraws it; if you subscribe again, ads stay off until you turn them on in Settings.',
          ],
          gate: 'slotsOn',
        },
      ],
    },
    {
      heading: '9. How we protect your data',
      blocks: [
        {
          kind: 'p',
          content: [
            'Data is encrypted in transit (HTTPS/TLS) and stored in an EU-hosted database. Magic-link tokens are hashed and single-use; session tokens are signed and can be revoked. We follow OWASP security practices and apply access controls. If a data breach is likely to risk your rights, we will notify the supervisory authority within 72 hours and, where required, inform you.',
          ],
        },
      ],
    },
    {
      heading: '10. Children',
      blocks: [
        {
          kind: 'p',
          content: [
            'The Service is not directed at children under 13 (the age of digital consent in Estonia). We do not knowingly collect data from children; if you believe a child has provided us data, contact us and we will delete it.',
          ],
        },
      ],
    },
    {
      heading: '11. Changes to this policy',
      blocks: [
        {
          kind: 'p',
          content: [
            'We may update this policy; the "Last updated" date shows the current version. Material changes will be signalled in the app.',
          ],
        },
      ],
    },
    {
      heading: '12. Contact',
      blocks: [
        {
          kind: 'p',
          content: [
            'Questions or requests: ',
            { text: CONTACT_EMAIL, href: CONTACT_MAILTO },
            '.',
          ],
        },
      ],
    },
  ],
};

export default doc;
