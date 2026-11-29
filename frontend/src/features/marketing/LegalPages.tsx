import type { ReactNode } from "react";
import { CONTACT_EMAIL, FEEDBACK_URL } from "./contact";
import { SiteShell } from "./SiteShell";
import { useSiteLang } from "./useSiteLang";

function Page({ title, updated, children }: { title: string; updated?: string; children: ReactNode }) {
  const { t } = useSiteLang();
  return (
    <SiteShell>
      <article lang="en" className="mx-auto max-w-3xl px-4 py-12 sm:py-16">
        {t.auth.englishOnly ? (
          <p lang="hi" className="mb-4 rounded-lg bg-accent-50 px-3 py-2 text-stone-800" data-testid="english-only-note">
            {t.auth.englishOnly}
          </p>
        ) : null}
        <h1 className="text-4xl font-bold tracking-tight text-stone-900" tabIndex={-1}>
          {title}
        </h1>
        {updated ? <p className="mt-2 text-sm text-stone-600">Last updated {updated}</p> : null}
        <div className="mt-8 flex flex-col gap-8 text-lg leading-relaxed text-stone-700">{children}</div>
      </article>
    </SiteShell>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="text-2xl font-bold text-stone-900">{title}</h2>
      <div className="mt-3 flex flex-col gap-3">{children}</div>
    </section>
  );
}

function IssuesLink({ children = "GitHub issues page" }: { children?: ReactNode }) {
  return (
    <a href={FEEDBACK_URL} className="font-semibold text-brand-900 underline underline-offset-4" rel="noopener noreferrer">
      {children}
    </a>
  );
}

function PrivacyContact() {
  if (!CONTACT_EMAIL) return <span data-testid="privacy-contact">a contact email will be published before launch</span>;
  return (
    <span data-testid="privacy-contact">
      email us at{" "}
      <a href={`mailto:${CONTACT_EMAIL}`} className="font-semibold text-brand-900 underline underline-offset-4">
        {CONTACT_EMAIL}
      </a>
    </span>
  );
}

export function PrivacyPage() {
  return (
    <Page title="Privacy" updated="29 November 2026">
      <p>
        TradeScribe keeps the books of your business. This page explains, in plain words, what we store and why. It applies to the pilot
        service.
      </p>
      <Block title="What we collect">
        <ul className="list-disc space-y-2 pl-6">
          <li>
            Your email address and an optional name, to recognise your account and let you log in. Your password is stored only as a secure
            one-way hash: we never store or see the password itself. We do not send you marketing email.
          </li>
          <li>Your business records: business name, farmers and buyers you add, lots, sales, payments, settlements and statements.</li>
          <li>
            Voice notes and typed messages you send to the assistant, kept with the records they produced so you can see what was said.
          </li>
          <li>Basic technical logs needed to keep the service secure and working (for example sign-in attempts).</li>
        </ul>
      </Block>
      <Block title="How voice notes are processed">
        <p>
          To turn a voice note into a draft, the audio is sent to <strong>Sarvam AI</strong> for speech-to-text, and the text is sent to{" "}
          <strong>Google Gemini</strong> to understand what you meant. Their output is only a suggestion: amounts and stock are calculated by
          TradeScribe, and nothing changes your books until you confirm the preview.
        </p>
      </Block>
      <Block title="WhatsApp (coming soon)">
        <p>
          WhatsApp is not switched on yet; everything works in the website today. If a WhatsApp channel is enabled in future and you choose to
          link it, messages you send to TradeScribe on WhatsApp would pass through <strong>Meta&apos;s WhatsApp Business Platform</strong>. We
          will update this page before that happens.
        </p>
      </Block>
      <Block title="Where it is stored">
        <p>
          Records are stored in the <strong>United States</strong>: in our database (Neon) and private file storage. The app is hosted on
          Render once deployed. Each business&apos;s records are kept separate; one business cannot see another&apos;s, and staff see only what
          their role allows.
        </p>
      </Block>
      <Block title="What we do not do">
        <ul className="list-disc space-y-2 pl-6">
          <li>We do not sell your data or share it for advertising.</li>
          <li>We do not message your farmers or buyers.</li>
          <li>We do not move money. TradeScribe records payments; it does not make them.</li>
        </ul>
      </Block>
      <Block title="Your choices">
        <p>
          You can ask for a copy of your business records (reports and CSV exports are available in the app) or ask us to delete your account.
          Financial history is kept as an append-only record while your account exists, so corrections are added rather than erased.
        </p>
        <p>
          For privacy questions, a copy of your data or account deletion, <PrivacyContact />. Please do not post personal data in public
          places.
        </p>
        <p>
          General feedback about the product is welcome on our <IssuesLink />.
        </p>
      </Block>
    </Page>
  );
}

export function TermsPage() {
  return (
    <Page title="Terms of use" updated="29 November 2026">
      <p>These short terms apply while TradeScribe is in its pilot. By creating an account you agree to them.</p>
      <Block title="The service">
        <p>
          TradeScribe helps commission agents, munims and brokers record lots, sales, payments and statements. It is free during the pilot.
          Features may change as we learn from use.
        </p>
      </Block>
      <Block title="You stay in control">
        <p>
          The assistant prepares drafts; you are responsible for checking each preview before you confirm it. Confirmed entries are your
          business records. TradeScribe does not run auctions, find buyers, verify spoken claims or transfer money.
        </p>
      </Block>
      <Block title="Accounts and staff">
        <p>
          Keep your password private and do not share your login. Owners decide who joins their business and with which role, and can remove access at any time. Do not
          enter records for a business you are not authorised to keep books for.
        </p>
      </Block>
      <Block title="Availability">
        <p>
          We work to keep the service available and your records safe, but during the pilot it is provided as is, without guarantees. Keep
          your own copies of important statements using the PDF and CSV downloads.
        </p>
      </Block>
      <Block title="Contact">
        <p>
          For account or data requests, <PrivacyContact />. For general feedback, use our <IssuesLink />.
        </p>
      </Block>
    </Page>
  );
}

export function ContactPage() {
  return (
    <Page title="Contact">
      <p>TradeScribe is built by Team Dhwani. We read every report during the pilot.</p>
      <Block title="Privacy and account requests">
        <p>
          For a copy of your data, account deletion or any privacy question, <PrivacyContact />.
        </p>
      </Block>
      <Block title="Forgot your password?">
        <p>
          We cannot send password-reset emails yet. To get back into your account, <PrivacyContact /> from the email address you signed up
          with, and we will help you reset it after checking it is you.
        </p>
      </Block>
      <Block title="General feedback and ideas">
        <p>
          Open an issue on our <IssuesLink>GitHub issues page</IssuesLink>. It is public, so please do not include email addresses, phone numbers, farmer names
          or amounts from your books.
        </p>
        <p>
          <a
            href={FEEDBACK_URL}
            rel="noopener noreferrer"
            className="inline-flex min-h-12 items-center justify-center rounded-xl bg-brand-800 px-6 font-semibold text-white hover:bg-brand-900"
          >
            Open the issues page
          </a>
        </p>
      </Block>
      <Block title="Using the app">
        <p>Inside the app, every screen shows what will happen before you confirm. If something looks wrong, cancel the draft — nothing is saved.</p>
      </Block>
    </Page>
  );
}
