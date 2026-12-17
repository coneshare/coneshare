import Link from 'next/link';

export const metadata = {
  title: 'Nextcloud Virtual Data Room & Document Tracking | Coneshare',
  description:
    'Add an open-source virtual data room layer to Nextcloud. Import files for dynamic PDF watermarks, NDA gates, and page-by-page tracking with zero seat fees.',
  keywords: [
    'nextcloud virtual data room',
    'nextcloud track pdf views',
    'nextcloud dynamic watermark',
    'nextcloud docsend alternative',
    'nextcloud document tracking',
    'nextcloud secure external sharing',
  ],
  alternates: {
    canonical: '/integrations/nextcloud',
  },
};

export default function NextcloudIntegrationPage() {
  const faqItems = [
    {
      question: 'Does Coneshare replace Nextcloud or work alongside it?',
      answer:
        'Coneshare works alongside your existing Nextcloud instance. Keep Nextcloud for internal storage and team collaboration, and import selected files into Coneshare via OAuth/API whenever you need controlled external sharing. When a source file changes in Nextcloud, refresh it into a new version in one click without breaking existing share links.',
    },
    {
      question: 'Can I track who viewed PDFs shared from Nextcloud and how long they spent on each page?',
      answer:
        'Yes. Once imported into Coneshare, every share link captures verified viewer emails, revisit patterns, second-by-second page dwell time, and video playback segments, with optional email, Slack, or webhook notifications.',
    },
    {
      question: 'Can non-technical teams deploy Coneshare next to Nextcloud?',
      answer:
        'Yes. Technical teams can self-host the open-source edition for free with Docker Compose, or you can book our $299 one-time Done-For-You Setup (1 to 2 business days) or $199/mo Managed BYOC ongoing hosting with unlimited seats.',
    },
  ];

  const faqJsonLd = {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: faqItems.map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: {
        '@type': 'Answer',
        text: item.answer,
      },
    })),
  };

  return (
    <div className="bg-white py-24 sm:py-32">
      <div className="mx-auto max-w-6xl px-6 lg:px-8">
        <div className="mx-auto max-w-3xl text-center">
          <p className="text-sm font-semibold uppercase tracking-wide text-gray-600">Nextcloud Integration</p>
          <h1 className="mt-3 text-4xl font-bold tracking-tight text-gray-900 sm:text-5xl">
            Add a Virtual Data Room and Document Tracking to Nextcloud
          </h1>
          <p className="mt-6 text-lg leading-8 text-gray-600">
            Keep Nextcloud as your internal workspace, and import selected files into self-hosted Coneshare
            for dynamic PDF watermarks, NDA gates, page-by-page analytics, and one-click version refresh.
          </p>
          <div className="mt-10 flex items-center justify-center gap-5">
            <Link href="/demo" className="rounded-md bg-gray-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-gray-800">
              View live demo
            </Link>
            <Link href="/blog/nextcloud-virtual-data-room-guide" className="text-sm font-semibold text-gray-900 hover:text-gray-700">
              See Nextcloud VDR Guide <span aria-hidden="true">→</span>
            </Link>
          </div>
        </div>

        <div className="mx-auto mt-16 max-w-4xl border-t border-gray-200 pt-12">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">What this integration does</h2>
            <p>
              Nextcloud already provides strong internal storage and file sync. This integration adds the missing
              external sharing layer: virtual data rooms, server-burned dynamic PDF watermarks, page-by-page
              reading analytics, and event-driven notifications.
            </p>
            <p><strong>Instead of replacing Nextcloud, Coneshare adds controlled external sharing workflows around it.</strong></p>
          </div>
        </div>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">How it fits your architecture</h2>
          <ul className="mt-5 space-y-3 text-base leading-7 text-gray-700">
            <li>Nextcloud remains your internal document and team sync workspace</li>
            <li>Coneshare imports selected files onto your own server storage for controlled external sharing</li>
            <li>One-click version refresh pulls updated Nextcloud drafts without changing active share links</li>
            <li>No full storage migration required and existing collaboration workflows stay unchanged</li>
          </ul>
          <p className="mt-6 text-base leading-7 text-gray-700">
            Coneshare handles secure link generation, NDA gates, dynamic watermarking, page-level engagement tracking, and workflow triggers.
          </p>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">Capability layers</h2>
          <div className="mt-6 grid grid-cols-1 gap-8 md:grid-cols-3">
            <div>
              <h3 className="text-lg font-semibold text-gray-900">Control layer</h3>
              <p className="mt-2 text-base leading-7 text-gray-700">
                Restrict external access with password protection, expiry, email verification, NDA gates, download controls, and server-burned dynamic PDF watermarks.
              </p>
            </div>
            <div>
              <h3 className="text-lg font-semibold text-gray-900">Intelligence layer</h3>
              <p className="mt-2 text-base leading-7 text-gray-700">
                See who viewed shared content, when activity happened, revisit patterns, and second-by-second page-level engagement context.
              </p>
            </div>
            <div>
              <h3 className="text-lg font-semibold text-gray-900">Action layer</h3>
              <p className="mt-2 text-base leading-7 text-gray-700">
                Trigger email, Slack, or webhook workflows the moment external viewers open, re-open, or download documents.
              </p>
            </div>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">Integration workflow</h2>
          <ol className="mt-6 space-y-5 text-base leading-7 text-gray-700">
            <li><strong>1. Connect Nextcloud</strong> (OAuth/API connection)</li>
            <li><strong>2. Import selected files</strong> (with one-click version refresh whenever drafts change)</li>
            <li><strong>3. Apply sharing controls</strong> (virtual data rooms, watermarks, NDA gates, link expiry)</li>
            <li><strong>4. Monitor usage</strong> (page-by-page dwell time and visitor session timelines)</li>
            <li><strong>5. Trigger actions</strong> (email, Slack, or webhook alerts)</li>
          </ol>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">When should you use this integration?</h2>
          <ul className="mt-5 space-y-3 text-base leading-7 text-gray-700">
            <li>You already use Nextcloud for internal file storage and sync</li>
            <li>You share proposals, contracts, or diligence folders externally with clients, investors, or partners</li>
            <li>You need viewer-specific PDF watermarks, NDA sign-offs, and per-link folder permissions</li>
            <li>You want page-by-page reading analytics instead of blind public links</li>
          </ul>
          <p className="mt-6 text-base leading-7 text-gray-700">
            <strong>Not ideal if:</strong> you only share files internally and do not need engagement tracking or controlled external distribution.
          </p>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">Native Nextcloud vs with Coneshare</h2>
          <div className="mt-6 overflow-x-auto rounded-xl border border-gray-200">
            <table className="min-w-full divide-y divide-gray-200 text-left text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-4 py-3 font-semibold text-gray-900">Capability</th>
                  <th className="px-4 py-3 font-semibold text-gray-900">Native Nextcloud</th>
                  <th className="px-4 py-3 font-semibold text-gray-900">With Coneshare</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white">
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Self-hosted storage &amp; data sovereignty</td>
                  <td className="px-4 py-3 text-gray-700">Yes</td>
                  <td className="px-4 py-3 text-gray-700">Yes (local disk on your own server)</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Dynamic PDF watermarks (preview &amp; downloads)</td>
                  <td className="px-4 py-3 text-gray-700">Not built-in for viewer-specific burn-in</td>
                  <td className="px-4 py-3 text-gray-700">Server-burned email, IP, and timestamp watermarks</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Page-by-page reading time analytics</td>
                  <td className="px-4 py-3 text-gray-700">Basic access logs only</td>
                  <td className="px-4 py-3 text-gray-700">Per-page dwell time, revisits, and video segment tracking</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">NDA gates &amp; isolated link-scoped Q&amp;A</td>
                  <td className="px-4 py-3 text-gray-700">Not built-in</td>
                  <td className="px-4 py-3 text-gray-700">Included free in open source</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Version updates without breaking links</td>
                  <td className="px-4 py-3 text-gray-700">Manual re-sharing across external rooms</td>
                  <td className="px-4 py-3 text-gray-700">One-click refresh from Nextcloud into existing share links</td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-gray-900">Multi-link folder scoping per counterparty</td>
                  <td className="px-4 py-3 text-gray-700">Basic folder shares</td>
                  <td className="px-4 py-3 text-gray-700">Independent permissions, passwords, and watermarks per link</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">Related setups</h2>
            <ul>
              <li><Link href="https://docs.coneshare.com/en/nextcloud-integration-guide/" target="_blank" rel="noopener noreferrer">Nextcloud integration guide</Link></li>
              <li><Link href="/integrations/google-drive">Compare with Google Drive integration</Link></li>
              <li><Link href="/integrations/dropbox">Compare with Dropbox integration</Link></li>
              <li><Link href="/virtual-dataroom">Explore Open-Source Virtual Data Rooms</Link></li>
            </ul>
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl">
          <div className="prose prose-lg max-w-none text-gray-700">
            <h2 className="text-gray-900">FAQ</h2>
            {faqItems.map((item) => (
              <div key={item.question}>
                <h3>{item.question}</h3>
                <p>{item.answer}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mx-auto mt-12 max-w-4xl rounded-2xl bg-gray-900 px-8 py-10 text-center text-white">
          <h2 className="text-2xl font-bold tracking-tight sm:text-3xl">Add secure sharing and visibility to Nextcloud</h2>
          <p className="mt-4 text-base text-gray-200">
            Keep Nextcloud as your internal workspace and add external data rooms, NDA gates, and page-level analytics, free via Docker or deployed turnkey ($299).
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-6">
            <Link href="/demo" className="rounded-md bg-white px-4 py-2.5 text-sm font-semibold text-gray-900 hover:bg-gray-100">
              View live demo
            </Link>
            <Link href="/pricing" className="text-sm font-semibold text-white hover:text-gray-200">
              Turnkey setup &amp; pricing <span aria-hidden="true">→</span>
            </Link>
            <Link href="/virtual-dataroom" className="text-sm font-semibold text-white hover:text-gray-200">
              Explore VDR features <span aria-hidden="true">→</span>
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
