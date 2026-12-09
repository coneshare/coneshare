import Link from 'next/link';

const SITE_URL = 'https://www.coneshare.com';

export const metadata = {
  title: 'DocSend Alternative: Self-Hosted Secure Sharing | Coneshare',
  description:
    'Looking for a DocSend alternative? Coneshare provides secure sharing, document tracking, and data room workflows on your own infrastructure.',
  keywords: [
    'docsend alternative',
    'open source docsend alternative',
    'self hosted document sharing',
    'secure document sharing with tracking',
  ],
  alternates: {
    canonical: '/alternatives/docsend',
  },
};

export default function DocsendAlternativePage() {
  const faqJsonLd = {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: [
      {
        '@type': 'Question',
        name: 'What is a good alternative to DocSend?',
        acceptedAnswer: {
          '@type': 'Answer',
          text:
            'A good DocSend alternative depends on your operating model. Coneshare is designed for teams that need secure sharing and tracking while keeping deployment and data control in their own environment.',
        },
      },
      {
        '@type': 'Question',
        name: 'Is there an open-source alternative to DocSend?',
        acceptedAnswer: {
          '@type': 'Answer',
          text:
            'Yes. Coneshare is open-source and supports secure document sharing, engagement visibility, and data room workflows.',
        },
      },
      {
        '@type': 'Question',
        name: 'Can I use existing storage with a DocSend alternative?',
        acceptedAnswer: {
          '@type': 'Answer',
          text:
            'With Coneshare, you can keep your existing storage workflow and add controlled sharing, tracking, and data room workflows for selected external distribution.',
        },
      },
      {
        '@type': 'Question',
        name: 'Is Coneshare self-hosted?',
        acceptedAnswer: {
          '@type': 'Answer',
          text:
            'Coneshare is designed for self-hosted deployment so teams can run document sharing workflows within their own infrastructure boundary.',
        },
      },
    ],
  };

  return (
    <div className="bg-white py-24 sm:py-32">
      <div className="mx-auto max-w-6xl px-6 lg:px-8">
        <div className="mx-auto max-w-3xl text-center">
          <p className="text-sm font-semibold uppercase tracking-wide text-gray-600">DocSend Alternative</p>
          <h1 className="mt-3 text-4xl font-bold tracking-tight text-gray-900 sm:text-5xl">
            A DocSend alternative for secure, trackable document sharing
          </h1>
          <p className="mt-6 text-lg leading-8 text-gray-600">
            Coneshare lets teams keep existing storage workflows while adding secure sharing, document tracking, and
            data room workflows for controlled external distribution.
          </p>
          <p className="mt-3 text-base text-gray-600">Works with Google Drive, Dropbox, and Nextcloud.</p>
          <div className="mt-10 flex flex-wrap items-center justify-center gap-5">
            <Link href="/demo" className="rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-gray-800">
              View live demo
            </Link>
            <Link
              href="/pricing"
              className="rounded-md border border-gray-300 bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-50"
            >
              See pricing ($0 self-hosted · $299 setup)
            </Link>
            <Link href="/integrations/nextcloud" className="text-sm font-semibold text-gray-900 hover:text-gray-700">
              See Nextcloud integration <span aria-hidden="true">→</span>
            </Link>
          </div>
        </div>

        <div className="mx-auto mt-16 max-w-4xl border-t border-gray-200 pt-12">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">Why teams look for a DocSend alternative</h2>
            <p>Many teams start with DocSend for document tracking. Over time, common constraints emerge.</p>
            <ul>
              <li>Per-seat pricing adds up quickly, especially once you need Virtual Data Rooms, NDA gates, or dynamic watermarks</li>
              <li>Documents are uploaded into a third-party multi-tenant SaaS cloud</li>
              <li>Sensitive file distribution may fall outside GDPR or regional data residency boundaries</li>
              <li>Workflow flexibility and self-hosted customization options are limited</li>
            </ul>
          </div>
        </div>

        <section className="mx-auto mt-12 max-w-4xl">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">What makes a strong DocSend alternative?</h2>
            <p>Teams usually evaluate alternatives across five areas:</p>
            <ul>
              <li>Secure link-based sharing with granular controls</li>
              <li>Document tracking and engagement visibility</li>
              <li>Virtual data room organization and access workflows</li>
              <li>Compatibility with existing storage workflows</li>
              <li>Deployment and data control options</li>
            </ul>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">Coneshare takes a different approach</h2>
            <p>
              You do not need to replace your storage workflow. You need to control distribution and understand engagement
              after sharing. Coneshare adds a control and intelligence layer for selected external document workflows.
            </p>
            <p>
              If you want to build a secure dataroom, start with the <Link href="/virtual-dataroom">Virtual Dataroom page</Link>. You can also review
              the <Link href="/integrations/nextcloud">Nextcloud integration details</Link>.
            </p>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">Feature layers</h2>
          </div>
          <div className="mt-6 grid grid-cols-1 gap-8 md:grid-cols-3">
            <div>
              <h3 className="text-lg font-semibold text-gray-900">Secure sharing</h3>
              <ul className="mt-3 space-y-2 text-base leading-7 text-gray-700">
                <li>Password protection</li>
                <li>Expiration dates</li>
                <li>Email verification</li>
                <li>Download restrictions</li>
              </ul>
            </div>
            <div>
              <h3 className="text-lg font-semibold text-gray-900">Document tracking</h3>
              <ul className="mt-3 space-y-2 text-base leading-7 text-gray-700">
                <li>Viewer activity timelines</li>
                <li>Return-visit patterns</li>
                <li>Page-level engagement context</li>
              </ul>
            </div>
            <div>
              <h3 className="text-lg font-semibold text-gray-900">Workflow actions</h3>
              <ul className="mt-3 space-y-2 text-base leading-7 text-gray-700">
                <li>Real-time notifications</li>
                <li>Slack and webhook routing</li>
                <li>Event-driven follow-up workflows</li>
              </ul>
            </div>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">Coneshare vs DocSend</h2>
          <div className="mt-6 overflow-x-auto rounded-xl border border-gray-200">
            <table className="min-w-full divide-y divide-gray-200 text-left text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-4 py-3 font-semibold text-gray-900">Dimension</th>
                  <th className="px-4 py-3 font-semibold text-gray-900">DocSend</th>
                  <th className="px-4 py-3 font-semibold text-gray-900">Coneshare</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white">
                <tr>
                  <td className="px-4 py-3 text-gray-700">Pricing &amp; team seats</td>
                  <td className="px-4 py-3 text-gray-700">Per-seat subscription ($15–$250+/user/mo for full VDR)</td>
                  <td className="px-4 py-3 font-medium text-gray-900">Free MIT open-source (unlimited seats); optional $299 turnkey setup or $199/mo Managed BYOC</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 text-gray-700">Data ownership posture</td>
                  <td className="px-4 py-3 text-gray-700">Vendor-managed multi-tenant SaaS cloud</td>
                  <td className="px-4 py-3 text-gray-700">100% on your own server or private cloud</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 text-gray-700">NDA gates &amp; dynamic watermarks</td>
                  <td className="px-4 py-3 text-gray-700">Locked behind higher-tier plans</td>
                  <td className="px-4 py-3 text-gray-700">Included out of the box across PDFs, Office docs, spreadsheets &amp; video</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 text-gray-700">Storage &amp; cloud import</td>
                  <td className="px-4 py-3 text-gray-700">Upload into separate SaaS workspace</td>
                  <td className="px-4 py-3 text-gray-700">Store directly on your own server, or import from Nextcloud, Google Drive &amp; Dropbox</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 text-gray-700">Flexibility &amp; automation</td>
                  <td className="px-4 py-3 text-gray-700">Product-defined workflow boundaries</td>
                  <td className="px-4 py-3 text-gray-700">Slack, webhooks, REST API, and native remote MCP server</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">Who should use Coneshare?</h2>
            <ul>
              <li>Teams that prefer deployment and data control inside their own environment</li>
              <li>Organizations sharing sensitive fundraising, sales, legal, or diligence documents</li>
              <li>Teams that need measurable engagement signals and operational follow-up paths</li>
            </ul>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">FAQ</h2>
            <h3>What is a good alternative to DocSend?</h3>
            <p>
              A good DocSend alternative depends on your operating model. Coneshare is suited for teams that need secure sharing
              and tracking while keeping deployment and data control in their own environment.
            </p>
            <h3>Is there an open-source alternative to DocSend?</h3>
            <p>
              Yes. Coneshare is open-source and provides secure sharing controls, engagement visibility, and data room workflows.
            </p>
            <h3>Can I use my existing storage with a DocSend alternative?</h3>
            <p>
              With Coneshare, you can keep existing storage workflows and add secure distribution controls and tracking for selected external sharing.
            </p>
            <h3>Is Coneshare self-hosted?</h3>
            <p>
              Coneshare is designed for self-hosted deployment, allowing teams to operate document sharing within their own
              infrastructure boundary.
            </p>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl rounded-2xl border border-gray-200 bg-gray-50 p-8">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">No IT team? Go live in 1–2 business days</h2>
          <p className="mt-4 text-base leading-7 text-gray-700">
            You do not need an in-house DevOps engineer to own your private data room. Even if you do not have a cloud server yet, we can walk you through spinning up a ~$20/mo VPS in minutes and handle custom domain, SSL, email delivery, and storage setup end-to-end for a <strong>$299 one-time Done-For-You Setup</strong> — or manage updates and backups for you with <strong>Managed BYOC ($199/mo)</strong>.
          </p>
          <div className="mt-6 flex flex-wrap items-center gap-6">
            <Link href="/pricing" className="rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-gray-800">
              Compare Setup &amp; Managed BYOC
            </Link>
            <Link href="/virtual-dataroom" className="text-sm font-semibold text-gray-900 hover:text-gray-700">
              Explore Virtual Datarooms <span aria-hidden="true">→</span>
            </Link>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl rounded-2xl bg-gray-900 px-8 py-10 text-center text-white">
          <h2 className="text-2xl font-bold tracking-tight sm:text-3xl">Looking for a DocSend alternative without per-seat fees?</h2>
          <p className="mt-4 text-base text-gray-200">Own your deal rooms on your own server — free via Docker or deployed turnkey by our team.</p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-6">
            <Link href="/demo" className="rounded-md bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-100">
              View live demo
            </Link>
            <Link href="/pricing" className="text-sm font-semibold text-white hover:text-gray-200">
              View pricing &amp; turnkey setup <span aria-hidden="true">→</span>
            </Link>
          </div>
        </section>

        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(faqJsonLd) }}
        />
      </div>
    </div>
  );
}
