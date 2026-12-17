import { ShieldCheck, LineChart, Droplets, HardDrive, Folders, Cloud, UploadCloud, TrendingUp, Landmark, Target, Workflow, Clock3, FileText, MessageSquare, Sliders, Palette, Link2, FlaskConical } from 'lucide-react';
import Image from 'next/image';
import Link from 'next/link';
import { ZoomableImage } from '../components/ZoomableImage';

export const features = [
  {
    slug: 'secure-sharing',
    name: 'Secure Document & Dataroom Sharing',
    menuName: 'Secure Sharing',
    menuNameZh: '受控安全外发',
    description: 'Share sensitive documents with confidence using secure links, granular access controls, and dataroom-level permissions.',
    bestFor: 'Founders, legal teams, and deal teams sharing sensitive files',
    primarySignal: 'Verified access and controlled recipient actions',
    businessOutcome: 'Protect sensitive materials without slowing deal flow',
    relatedSolutionSlugs: ['secure-fundraising', 'deal-visibility', 'biotech-dataroom'],
    workflowSteps: [
      'Set password, verification, and expiration controls on shared links.',
      'Share deck or dataroom content with external recipients.',
      'Recipients access only what their permission scope allows.',
      'Team uploads new versions without breaking active share links.',
    ],
    icon: ShieldCheck,
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Granular Access Control</h3>
        <p className="mb-4">Protect every link with robust security settings including password protection, email verification, download restrictions, and link expiration. You have full control over your shared content.</p>
        <Image src="/screenshots/feat-sharing.png" alt="Screenshot of creating a secure share link" width={1200} height={750} className="my-6 rounded-lg shadow-lg border" />

        <h3 className="text-xl font-semibold mb-4">Live Document Updates</h3>
        <p>Upload new versions without breaking links. Every shared link points to the latest Coneshare version, so recipients see updated content without resending links.</p>
        <Image src="/screenshots/feat-sharing2.png" alt="Screenshot of creating a secure share link" width={1200} height={750} className="my-6 rounded-lg shadow-lg border" />
      </div>
    )
  },
  {
    slug: 'advanced-analytics',
    name: 'Page-by-Page & Engagement Analytics',
    menuName: 'Engagement Analytics',
    menuNameZh: '逐页阅读分析',
    description: 'Track second-by-second reading time per slide, monitor buyer intent across dataroom documents, and get alerted the moment critical proposals are opened or revisited.',
    bestFor: 'Founders, deal leads, commercial sales teams, and legal counsel managing confidential reviews',
    primarySignal: 'Slide dwell time, visitor session audit logs, link clicks, and real-time viewing alerts',
    businessOutcome: 'Lead follow-up calls with exact engagement context instead of guessing buyer interest',
    relatedSolutionSlugs: ['engagement-visibility', 'timely-follow-ups'],
    workflowSteps: [
      'Share a proposal, deck, or dataroom link with prospective clients or investors.',
      'Coneshare captures per-slide dwell times, completion rates, and link clicks as they read.',
      'Review individual visitor session logs to see who visited, from which location, and what kept their focus.',
      'Receive instant Slack, email, or webhook notifications when files are opened, re-opened, or downloaded.',
    ],
    icon: LineChart,
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-3">1. Second-by-second slide and page dwell time</h3>
        <p className="mb-4">
          Standard drive links tell you nothing after a file is sent. Coneshare breaks down every reading session page by page, measuring exact viewing duration and completion rates across presentations, financial models, and legal contracts.
        </p>
        <p className="mb-4">
          By comparing time spent across slides, sales and deal teams can immediately identify high-intent hooks. If a client spends four minutes inspecting your pricing schedule and implementation roadmap while skimming past the introduction, you know precisely where to focus your follow-up conversation.
        </p>

        <h3 className="text-xl font-semibold mt-10 mb-3">2. Detailed visitor session logs and dataroom audit trails</h3>
        <p className="mb-4">
          Every document opening creates a structured session record. You can see the viewer&apos;s verified email, geographic location, IP address, device, and operating system alongside their visit timestamp.
        </p>
        <p className="mb-4">
          In virtual data rooms, Coneshare tracks navigation across the entire folder hierarchy. You can see which specific documents were inspected, which folders were explored, and whether confidential assets were downloaded or printed. When links are forwarded to unlisted colleagues, new visitor sessions appear automatically, giving your team early visibility into internal buying committees.
        </p>

        <div className="my-6">
          <ZoomableImage
            src="/screenshots/feat-visitor-sessions.png"
            alt="Visitor session logs with verification, duration, and dataroom navigation history"
            width={1512}
            height={953}
            className="rounded-lg shadow-lg border border-gray-200"
          />
          <p className="mt-2 text-center text-xs text-gray-500">
            Visitor session audit trail: inspect individual access logs, verified recipient details, completion rates, and folder activity.
          </p>
        </div>

        <h3 className="text-xl font-semibold mt-10 mb-3">3. In-document link clicks and video telemetry</h3>
        <p className="mb-4">
          Engagement tracking extends beyond static pages:
        </p>
        <ul className="list-disc pl-5 space-y-2 mb-4 text-sm text-gray-700">
          <li>
            <strong>Link click tracking:</strong> Monitor when reviewers click embedded URLs, demo links, calendar invites, or appendix references directly within your documents.
          </li>
          <li>
            <strong>Video playback telemetry:</strong> For shared walkthroughs and demo recordings, Coneshare captures playback timespans, watch duration, scrubbing intervals, audio mute states, and playback speed.
          </li>
          <li>
            <strong>Spreadsheet inspection:</strong> See when reviewers open financial sheets and tabular models without exposing raw unprotected workbooks.
          </li>
        </ul>

        <h3 className="text-xl font-semibold mt-10 mb-3">4. Real-time event alerts and team notifications</h3>
        <p className="mb-4">
          Momentum matters in competitive deals. Coneshare delivers instant alerts through email, Slack channels, and custom webhooks the second an external stakeholder interacts with your content.
        </p>
        <p className="mb-4">
          Get notified when an investor revisits your pitch deck after days of silence, when a client downloads a master agreement, or when multiple sessions originate from an unexpected corporate domain. Your team can coordinate follow-ups while your proposal is still active on their screen.
        </p>

        <div className="my-6">
          <ZoomableImage
            src="/screenshots/feat-notification.png"
            alt="Real-time document view and engagement notifications"
            width={1259}
            height={883}
            className="rounded-lg shadow-lg border border-gray-200"
          />
          <p className="mt-2 text-center text-xs text-gray-500">
            Real-time activity alerts: trigger coordinated outreach the moment external prospects review your materials.
          </p>
        </div>
      </div>
    )
  },
  {
    slug: 'dynamic-watermarking',
    name: 'Dynamic Watermarking',
    seoTitle: 'Dynamic PDF Watermarking (Open-Source) | Coneshare',
    seoDescription:
      'Stamp viewer email, IP, and timestamp onto PDF previews and server-burned downloads. Open-source, self-hosted dynamic watermarking with zero per-seat fees.',
    keywords: [
      'dynamic pdf watermarking',
      'open source dynamic watermark',
      'self hosted pdf watermark',
      'server side pdf watermark',
      'viewer specific watermark',
      'prevent pdf leaks',
    ],
    menuName: 'Dynamic Watermarking',
    menuNameZh: '防拍照动态水印',
    description: 'Prevent unauthorized sharing and protect intellectual property with dynamic watermarks that are applied on the fly.',
    bestFor: 'Security-conscious organizations sharing confidential documents',
    primarySignal: 'Viewer-specific watermark identity on preview and download',
    businessOutcome: 'Deter leaks and improve traceability of shared files',
    relatedSolutionSlugs: ['secure-fundraising', 'deal-visibility', 'biotech-dataroom'],
    workflowSteps: [
      'Configure watermark templates with viewer identity fields.',
      'Apply watermarking controls to shared documents.',
      'Recipients view or download content with embedded identity markers.',
      'Teams can trace suspected leaks back to the access source.',
    ],
    icon: Droplets,
    content: (
      <div className="space-y-12">
        <div>
          <h3 className="text-xl font-semibold mb-3">1. Viewer-Specific Dynamic Identity and Templates</h3>
          <p className="text-muted-foreground leading-relaxed mb-4">
            Static watermarks are easily ignored or covered up. Dynamic watermarking binds each document view to the specific recipient opening it. By interpolating session metadata at the moment of request, Coneshare stamps the visitor verified email, current IP address, and access timestamp directly onto every page.
          </p>
          <p className="text-muted-foreground leading-relaxed mb-4">
            Customize the watermark template with placeholder variables like recipient email and access date, or add custom confidentiality notices. When recipients know their identity is visibly branded across the screen, casual leaking, external forwarding, and unauthorized re-sharing drop significantly.
          </p>
          <ZoomableImage
            src="/screenshots/feat-watermark.png"
            alt="Dynamic watermark configuration with viewer identity fields and preview"
            width={1200}
            height={750}
            className="my-6 rounded-lg shadow-lg border"
          />
        </div>

        <div>
          <h3 className="text-xl font-semibold mb-3">2. Multi-Surface Anti-Leak Burn-In</h3>
          <p className="text-muted-foreground leading-relaxed mb-4">
            A watermark that only sits on the bottom corner of a browser window is easily cropped out. Coneshare renders watermarks using a repeating diagonal matrix across the entire document canvas. The text opacity, angle, and density are balanced to maintain complete readability while making it impossible to crop or photograph a meaningful section without capturing recipient identity.
          </p>
          <p className="text-muted-foreground leading-relaxed mb-4">
            Protection remains consistent regardless of how the file is accessed. The dynamic stamp is burned directly into vector in-browser previews as well as generated PDF downloads. Even if a viewer captures an offline snapshot, every page retains verifiable provenance that traces back to their individual viewing session.
          </p>
          <ZoomableImage
            src="/screenshots/feat-watermark2.png"
            alt="Diagonal repeating watermark rendered across document preview"
            width={1200}
            height={750}
            className="my-6 rounded-lg shadow-lg border"
          />
        </div>

        <div>
          <h3 className="text-xl font-semibold mb-3">3. Granular Link Controls and Download Locks</h3>
          <p className="text-muted-foreground leading-relaxed mb-4">
            Security requirements differ between internal advisors and external counterparties. You can toggle watermarking independently for individual links or across entire dataroom folders. Set watermarks on external pitch links while leaving clean copies for signed partners, all without duplicating underlying files.
          </p>
          <p className="text-muted-foreground leading-relaxed">
            Combine watermarking with download restrictions to create a secure preview-only environment. Recipients review high-fidelity documents directly in their browser with their identity stamped across every sheet, while raw source files remain safeguarded against offline extraction.
          </p>
        </div>
      </div>
    )
  },
  {
    slug: 'virtual-data-rooms',
    name: 'Virtual Data Rooms (VDRs)',
    menuName: 'Virtual Data Rooms',
    menuNameZh: '虚拟数据室 (VDR)',
    description: 'Share organized folders, generate separate links with independent permissions, answer diligence questions in context, and brand the room on your own terms.',
    bestFor: 'Commercial transactions, investor diligence, client deliverables, and compliance reviews',
    primarySignal: 'Views and downloads across room folders, individual links, and Q&A threads',
    businessOutcome: 'Run structured reviews without duplicating files or leaking sensitive materials to the wrong parties',
    relatedSolutionSlugs: ['deal-visibility', 'secure-fundraising', 'biotech-dataroom'],
    workflowSteps: [
      'Build a folder structure and arrange documents in diligence order.',
      'Create separate share links with their own folder rules, passwords, and watermarks.',
      'Answer questions in link-scoped threads directly alongside the files.',
      'Set room banners, brand colors, file numbers, and storage limits.',
    ],
    icon: Folders,
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-3">1. Multiple links with independent access rules</h3>
        <p className="mb-4">
          One room can serve buyers, lenders, and legal teams without copying files into separate folders. Coneshare lets you create multiple links for the same room. Each link has its own password, expiration date, and optional NDA gate.
        </p>

        <div className="my-6">
          <ZoomableImage
            src="/screenshots/feat-vdr-multi-link.png"
            alt="Managing multiple share links for a single dataroom"
            width={1524}
            height={904}
            className="rounded-lg shadow-lg border border-gray-200"
          />
          <p className="mt-2 text-center text-xs text-gray-500">
            Link manager: create separate access points with individual names, rules, and viewer counts.
          </p>
        </div>

        <p className="mb-4">
          You can adjust visibility folder by folder. A prospective partner can see the product roadmap and technical architecture while financial audits and cap tables stay hidden until contracts are signed.
        </p>

        <div className="my-6">
          <ZoomableImage
            src="/screenshots/feat-vdr-manage-perm.png"
            alt="Setting folder and document permissions per share link"
            width={1335}
            height={882}
            className="rounded-lg shadow-lg border border-gray-200"
          />
          <p className="mt-2 text-center text-xs text-gray-500">
            Permission table: set view, download, and watermark rules for each folder and file.
          </p>
        </div>

        <h3 className="text-xl font-semibold mt-10 mb-3">2. In-room questions and answers</h3>
        <p className="mb-4">
          Diligence questions often get buried in email threads or tracked in out-of-sync spreadsheets. Coneshare puts a Q&amp;A panel directly inside the data room viewer. Reviewers can ask questions about specific items, and room owners can reply from a single dashboard.
        </p>
        <p className="mb-4">
          Threads are scoped to each link. Competing buyers never see each other's questions or responses. You can also turn Q&amp;A off for specific links when a reviewer only needs view-only access.
        </p>

        <div className="my-6">
          <ZoomableImage
            src="/screenshots/feat-vdr-qna.png"
            alt="Q&A management dashboard with status tracking and thread replies"
            width={1538}
            height={951}
            className="rounded-lg shadow-lg border border-gray-200"
          />
          <p className="mt-2 text-center text-xs text-gray-500">
            Q&amp;A manager: reply to reviewer questions, track open and closed threads, and filter by share link.
          </p>
        </div>

        <h3 className="text-xl font-semibold mt-10 mb-3">3. Room branding and governance</h3>
        <p className="mb-4">
          Room settings control appearance and operational boundaries:
        </p>
        <ul className="list-disc pl-5 space-y-2 mb-4 text-sm text-gray-700">
          <li>
            <strong>Banner and colors:</strong> Upload a deal banner and match the room's header, buttons, and accents to your brand or project palette.
          </li>
          <li>
            <strong>File indexing:</strong> Turn on hierarchical outline numbers (1.0, 1.1, 2.0) across folders and documents to match legal review standards.
          </li>
          <li>
            <strong>Storage quotas:</strong> Set a maximum storage limit on each room to manage capacity on your host server or cloud bucket.
          </li>
        </ul>

        <div className="my-6">
          <ZoomableImage
            src="/screenshots/feat-vdr-settings.png"
            alt="Dataroom settings panel with custom branding, quotas, and display options"
            width={1529}
            height={963}
            className="rounded-lg shadow-lg border border-gray-200"
          />
          <p className="mt-2 text-center text-xs text-gray-500">
            Settings panel: upload banners, pick colors, set storage quotas, and toggle file index numbers.
          </p>
        </div>

        <h3 className="text-xl font-semibold mt-10 mb-3">4. Folder setup and document organization</h3>
        <p className="mb-4">
          Build and organize rooms in minutes. Import existing folders, add files in batches from your storage vaults, star important documents, and drag items to reorder the tree.
        </p>

        <div className="my-6">
          <ZoomableImage
            src="/screenshots/feat-vdr-add-content.png"
            alt="Organizing folders and documents inside the virtual dataroom"
            width={1278}
            height={913}
            className="rounded-lg shadow-lg border border-gray-200"
          />
          <p className="mt-2 text-center text-xs text-gray-500">
            Room tree: reorder folders by drag-and-drop, star key files, and import documents from local or connected cloud storage.
          </p>
        </div>
      </div>
    )
  },
  {
    slug: 'cloud-storage-integration',
    name: 'Cloud Storage Integration',
    menuName: 'Cloud Integration',
    menuNameZh: '现有网盘直连',
    description: 'Seamlessly import files from your existing cloud storage like Dropbox, Google Drive, and Nextcloud.',
    bestFor: 'Teams centralizing files from mixed cloud environments',
    primarySignal: 'Imported file activity becomes trackable in Coneshare',
    businessOutcome: 'Reduce migration friction and speed up secure sharing rollout',
    relatedSolutionSlugs: ['team-awareness', 'engagement-visibility'],
    workflowSteps: [
      'Connect Dropbox, Google Drive, or Nextcloud accounts.',
      'Select files and launch asynchronous imports.',
      'Imported files become available for secure sharing workflows.',
      'Teams track downstream engagement from a single platform.',
    ],
    icon: Cloud,
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Connect Your Accounts</h3>
        <p className="mb-4">Securely connect to popular public cloud services like Dropbox and Google Drive, as well as self-hosted private cloud platforms like Nextcloud, all via standard OAuth2.</p>
        <Image src="/screenshots/feat-cloud-import.png" alt="Screenshot of connecting cloud" width={1200} height={750} className="my-6 rounded-lg shadow-lg border" />

        <h3 className="text-xl font-semibold mb-4">Asynchronous Imports</h3>
        <p>Select files to import, and Coneshare's background workers will handle the download and processing, ensuring the UI remains responsive while you work.</p>
        <Image src="/screenshots/feat-dropbox.png" alt="Screenshot of dropbox importing" width={1200} height={750} className="my-6 rounded-lg shadow-lg border" />
      </div>
    )
  },
  {
    slug: 'workflow-automation-integration',
    name: 'Workflow Automation & Integrations',
    menuName: 'Automation & Integrations',
    menuNameZh: '企微飞书与 Webhook',
    description: 'Trigger workflows from document events and send activity to Slack, webhooks, and internal systems in real time.',
    bestFor: 'Revenue operations and teams running signal-based workflows',
    primarySignal: 'Document and dataroom event triggers routed to destinations',
    businessOutcome: 'Turn engagement events into immediate coordinated action',
    relatedSolutionSlugs: ['timely-follow-ups', 'team-awareness'],
    workflowSteps: [
      'Define event triggers and destination mappings.',
      'Coneshare emits engagement events in real time.',
      'Slack or webhook destinations receive actionable payloads.',
      'Teams execute follow-up playbooks with minimal delay.',
    ],
    icon: Workflow,
    content: (
       <div>
        <h3 className="text-xl font-semibold mb-4">Event-Driven Workflows</h3>
        <p className="mb-4">Map document events to actions so your team is alerted instantly when engagement happens. Route events to Slack channels, webhook endpoints, or downstream systems.</p>
        <Image src="/screenshots/automation-rules.png" alt="Screenshot of automation rules" width={1200} height={750} className="my-6 rounded-lg shadow-lg border" />

        <h3 className="text-xl font-semibold mb-4">Reliable Delivery Operations</h3>
        <p>Use delivery logs with retry and replay support to keep automations dependable. Configure multiple destinations for the same event stream to keep every team aligned.</p>
        <Image src="/screenshots/automation-logs.png" alt="Screenshot of automation logs" width={1200} height={750} className="my-6 rounded-lg shadow-lg border" />

      </div>
    )
  },
  {
    slug: 'file-requests',
    name: 'File Requests',
    seoTitle: 'Self-Hosted File Requests & Secure Upload Links | Coneshare',
    seoDescription:
      'Collect client files directly into private folders with no login required. Open-source, self-hosted file request links and embeddable upload forms.',
    keywords: [
      'self-hosted file request',
      'open-source file request',
      'secure file upload link',
      'client file intake portal',
      'embeddable file upload form',
      'self-hosted dropbox file request alternative',
    ],
    menuName: 'File Requests',
    menuNameZh: '安全文件收集箱',
    description: 'Securely request and receive files from anyone, directly into a designated folder, without requiring them to have an account.',
    bestFor: 'Teams collecting documents from external partners or clients',
    primarySignal: 'Uploader identity and submission activity linked to each file',
    businessOutcome: 'Collect inbound files faster with clear submission context',
    relatedSolutionSlugs: ['team-awareness', 'deal-visibility'],
    workflowSteps: [
      'Create a file request link for the target folder.',
      'External users upload files without creating accounts.',
      'Coneshare captures uploader identity on each submission.',
      'Team processes inbound files with clear provenance context.',
    ],
    icon: UploadCloud,
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Streamline Content Collection</h3>
        <p className="mb-4">
          Create a secure upload link for any folder. External collaborators can use this link to upload files directly to you, simplifying how you collect documents from clients, partners, or vendors. You can also embed upload forms directly into your client portal using our{' '}
          <Link href="/features/file-request-embed" className="font-semibold text-gray-900 underline">
            iframe embedding guide
          </Link>
          .
        </p>
        <Image src="/screenshots/feat-filerequest1.png" alt="Screenshot of creating a file request link" width={1200} height={750} className="my-6 rounded-lg shadow-lg border" />

        <h3 className="text-xl font-semibold mb-4">Track Every Submission</h3>
        <p>The external uploader's name and email are automatically captured and displayed alongside the file, so you always know who uploaded what. All files are automatically owned by you, integrating seamlessly into your existing library.</p>
        <Image src="/screenshots/feat-filerequest2.png" alt="Screenshot of a file uploaded via a file request" width={1200} height={750} className="my-6 rounded-lg shadow-lg border" />
      </div>
    )
  },
  {
    slug: 'self-hosted',
    name: 'Self-Hosted & Enterprise-Ready',
    menuName: 'Self-Hosting',
    menuNameZh: '私有化部署',
    description: 'Built for security-conscious organizations, Coneshare runs entirely on your own infrastructure, giving you total data sovereignty.',
    bestFor: 'Organizations with strict data residency and compliance requirements',
    primarySignal: 'All sharing and event telemetry stays within your infrastructure',
    businessOutcome: 'Adopt modern document workflows without losing data control',
    relatedSolutionSlugs: ['secure-fundraising', 'engagement-visibility'],
    workflowSteps: [
      'Deploy the Coneshare stack in your own environment.',
      'Configure storage, access controls, and integrations internally.',
      'Run sharing, analytics, and automation inside your boundary.',
      'Satisfy compliance and security requirements with full control.',
    ],
    icon: HardDrive,
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Total Data Sovereignty</h3>
        <p className="mb-4">With no reliance on third-party services, you have complete control over your data, supporting internal compliance objectives for frameworks like GDPR and HIPAA.</p>
        <h3 className="text-xl font-semibold mb-4">Containerized Deployment</h3>
        <p>Deploy the entire stack with ease using the provided Docker Compose configuration, giving you a production-ready system in minutes.</p>
      </div>
    )
  },
  {
    slug: 'online-document-preview',
    name: 'Multi-Format Online Preview',
    menuName: 'Online Preview',
    menuNameZh: '免安装在线预览',
    description: 'Preview PDFs, Office presentations, spreadsheets, high-efficiency images, and videos directly in any browser with zero client installs and dynamic watermark protection.',
    bestFor: 'Dealmakers, founders, legal counsel, and consultants sharing diverse file types with external stakeholders',
    primarySignal: 'Frictionless, instant browser preview across desktop, tablet, and mobile',
    businessOutcome: 'Accelerate deal and document review without requiring external parties to download files or install software',
    relatedSolutionSlugs: ['secure-fundraising', 'engagement-visibility', 'deal-visibility'],
    workflowSteps: [
      'Upload documents, spreadsheets, presentations, media, or raw datasets.',
      'Coneshare background workers automatically generate high-fidelity browser previews.',
      'External recipients view files instantly in their browser with dynamic watermarks and access rules.',
      'Optional download locks ensure proprietary files cannot be saved locally.',
    ],
    icon: FileText,
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Zero-Install Universal Viewer</h3>
        <p className="mb-4">
          External recipients do not need Microsoft Office, specialized spreadsheet tools, or proprietary media players. Every document renders vector-sharp in modern desktop and mobile browsers, ensuring immediate review without friction.
        </p>

        <h3 className="text-xl font-semibold mb-4">Comprehensive Format Support</h3>
        <p className="mb-4 text-sm text-gray-600">
          Every format renders directly in the browser with high-fidelity typography, responsive controls, and zero client installation.
        </p>

        <div className="not-prose my-6 grid grid-cols-1 sm:grid-cols-2 gap-5">
          {/* 1. PDF Documents */}
          <div className="flex flex-col justify-between rounded-xl border border-gray-200 bg-gray-50/70 p-5 shadow-sm">
            <div>
              <h4 className="text-base font-bold text-gray-900">PDF Documents</h4>
              <p className="mt-1 text-xs text-gray-600">
                Vector-sharp typography, responsive multi-page layout, and dynamic watermarks across every rendered page.
              </p>
            </div>
            {/* Screenshot: PDF */}
            <div className="mt-4 overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
              <ZoomableImage
                src="/screenshots/preview-pdf.png"
                alt="Online PDF preview with responsive pagination"
                width={1292}
                height={737}
                className="w-full h-auto object-cover rounded-lg"
              />
            </div>
          </div>

          {/* 2. Word & PowerPoint Documents */}
          <div className="flex flex-col justify-between rounded-xl border border-gray-200 bg-gray-50/70 p-5 shadow-sm">
            <div>
              <h4 className="text-base font-bold text-gray-900">Word &amp; Presentations</h4>
              <p className="mt-1 text-xs text-gray-600">
                Faithful font rendering, slide navigation, and layout preservation without requiring Microsoft Office.
              </p>
            </div>
            {/* Screenshot: DOCX */}
            <div className="mt-4 overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
              <ZoomableImage
                src="/screenshots/preview-docx.png"
                alt="Online Word document and presentation preview"
                width={1295}
                height={733}
                className="w-full h-auto object-cover rounded-lg"
              />
            </div>
          </div>

          {/* 3. Spreadsheets & CSV */}
          <div className="flex flex-col justify-between rounded-xl border border-gray-200 bg-gray-50/70 p-5 shadow-sm">
            <div>
              <h4 className="text-base font-bold text-gray-900">Spreadsheets &amp; Financials</h4>
              <p className="mt-1 text-xs text-gray-600">
                Interactive tabular browsing with multiple sheets, formula results, and freeze pane preservation.
              </p>
            </div>
            {/* Screenshot: Spreadsheet */}
            <div className="mt-4 overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
              <ZoomableImage
                src="/screenshots/preview-spreadsheet.png"
                alt="Online Excel and CSV spreadsheet preview"
                width={1296}
                height={735}
                className="w-full h-auto object-cover rounded-lg"
              />
            </div>
          </div>

          {/* 4. High-Resolution Images */}
          <div className="flex flex-col justify-between rounded-xl border border-gray-200 bg-gray-50/70 p-5 shadow-sm">
            <div>
              <h4 className="text-base font-bold text-gray-900">Images</h4>
              <p className="mt-1 text-xs text-gray-600">
                Automatic server-side decoding and optimization across standard desktop and mobile image formats.
              </p>
            </div>
            {/* Screenshot: Image */}
            <div className="mt-4 overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
              <ZoomableImage
                src="/screenshots/preview-image.png"
                alt="Online high-resolution image viewer preview"
                width={1533}
                height={819}
                className="w-full h-auto object-cover rounded-lg"
              />
            </div>
          </div>

          {/* 5. Streaming Video Player */}
          <div className="flex flex-col justify-between rounded-xl border border-gray-200 bg-gray-50/70 p-5 shadow-sm sm:col-span-2">
            <div>
              <h4 className="text-base font-bold text-gray-900">In-Browser Video Playback</h4>
              <p className="mt-1 text-xs text-gray-600">
                Stream product walkthroughs, architecture overviews, and demo clips with adaptive HTML5 controls and protected streaming.
              </p>
            </div>
            {/* Video Screenshot */}
            <div className="mt-4 overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
              <ZoomableImage
                src="/screenshots/preview-video.png"
                alt="In-browser video streaming preview"
                width={1376}
                height={761}
                className="w-full h-auto object-cover rounded-lg"
              />
            </div>
          </div>
        </div>

        <h3 className="text-xl font-semibold mb-4">Security &amp; Dynamic Watermarking on Previews</h3>
        <p className="mb-4">
          Online previewing does not mean compromising security. Coneshare renders documents server-side and dynamically stamps the viewer&apos;s verified email and timestamp diagonally across every page canvas. When download is disabled, the recipient can inspect every slide or cell, but cannot export or extract the raw underlying file.
        </p>

        <h3 className="text-xl font-semibold mb-4">Seamless Page-Level Tracking</h3>
        <p>
          Because presentations and documents are rendered slide by slide, Coneshare captures second-by-second reading time on each page. You know precisely when a reviewer reviewed the financial projections in an Excel sheet or paused on a key slide in a PowerPoint deck.
        </p>
      </div>
    )
  },
];

export const solutions = [
  {
    slug: 'secure-fundraising',
    name: 'Investor Awareness',
    seoTitle: 'Investor Data Room & Pitch Deck Tracking | Coneshare',
    seoDescription:
      'Self-hosted investor data room and pitch deck tracking with page-by-page analytics, dynamic watermarks, and instant view alerts. Zero per-seat fees.',
    menuName: 'Investor Awareness',
    description: 'Never miss the moment an investor engages with your deck. Convert viewing signals into timely follow-up actions.',
    icon: TrendingUp,
    quote: "As a VC, the decks sent via a platform like Coneshare immediately stand out. It shows the founders are serious about security and gives us confidence.",
    problem: 'Founders often learn investor interest too late, after the strongest engagement window has passed.',
    trigger: 'An investor views, revisits, or downloads a pitch deck or dataroom file.',
    action: 'Coneshare sends event signals to Slack or webhook destinations so founders and advisors can coordinate immediately.',
    outcome: 'Faster, better-timed follow-ups and more prepared investor conversations.',
    bestFor: 'Founders and fundraising teams',
    primarySignal: 'Deck open/revisit/download events',
    successMetric: 'Faster investor follow-up response time',
    storyTags: ['Investor updates', 'Fundraising', 'SaaS', 'Deck engagement', 'Global'],
    resultHighlights: [
      { value: 'Real-time', label: 'investor activity visibility' },
      { value: '<5 min', label: 'alert-to-follow-up coordination' },
      { value: 'Higher', label: 'quality of investor conversations' },
    ],
    storySections: [
      {
        title: 'Missing the momentum window',
        body: 'Investor intent is strongest right after a meaningful deck interaction, but many teams only notice engagement much later. By then, the context is stale and follow-up quality drops.',
      },
      {
        title: 'Turning document events into team awareness',
        body: 'Coneshare captures views, revisits, and downloads from pitch decks and dataroom files, then routes those signals to Slack and webhooks. Founders and advisors get the same context at the same time.',
      },
      {
        title: 'Following up with better context',
        body: 'With engagement signals and page-level context available before outreach, teams can lead with relevance instead of guesswork. The result is faster responses and stronger investor conversations.',
      },
      {
        title: 'What changed operationally',
        body: 'Instead of relying on manual updates and inbox forwarding, the fundraising motion runs on event-driven handoffs. Every key stakeholder sees the same signal and can act immediately.',
      },
    ],
    keywords: ['investor deck tracking', 'fundraising engagement alerts', 'pitch deck view notifications'],
    relatedSlugs: ['timely-follow-ups', 'deal-visibility'],
    selfHostedWhy: 'Investor materials stay inside your own infrastructure throughout sharing, tracking, and automation.',
    workflowSteps: [
      'Share pitch deck or dataroom link with secure controls.',
      'Investor activity event is captured in real time.',
      'Slack/webhook automation notifies the internal team.',
      'Founder follows up while engagement is still fresh.',
    ],
    proof: {
      src: '/screenshots/feat-notification.png',
      alt: 'Investor engagement notification example',
      caption: 'Real-time investor activity notifications trigger coordinated follow-ups.',
    },
    docsUrl: 'https://docs.coneshare.com/en/',
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Problem</h3>
        <p className="mb-4">{'Founders often learn investor interest too late, after the strongest engagement window has passed.'}</p>
        <h3 className="text-xl font-semibold mb-4">Trigger → Action</h3>
        <p className="mb-4">{'When an investor views, revisits, or downloads key materials, Coneshare can alert your team instantly through Slack or webhooks.'}</p>
        <h3 className="text-xl font-semibold mb-4">Outcome</h3>
        <p>{'Move faster with better follow-up timing and stronger investor context before each conversation.'}</p>
      </div>
    )
  },
  {
    slug: 'engagement-visibility',
    name: 'Engagement Visibility',
    menuName: 'Engagement Visibility',
    description: 'Separate real prospects from noise by tracking views, downloads, and revisits across documents and datarooms.',
    icon: Landmark,
    quote: "Our law firm can't afford client data on a multi-tenant cloud service. Coneshare gives us modern VDR features with on-premise security.",
    problem: 'Teams struggle to prioritize outreach when engagement intent is hidden across shared files.',
    trigger: 'Prospects repeatedly view, download, or re-open specific files and dataroom sections.',
    action: 'Coneshare turns these activity events into actionable signals delivered to internal systems.',
    outcome: 'Sales and deal teams focus attention on accounts showing clear engagement momentum.',
    bestFor: 'Sales ops and deal teams',
    primarySignal: 'Repeated view/download activity',
    successMetric: 'Higher conversion on high-intent accounts',
    storyTags: ['Account prioritization', 'Revenue ops', 'SaaS', 'Engagement analytics', 'Global'],
    resultHighlights: [
      { value: 'Faster', label: 'account prioritization decisions' },
      { value: 'Clearer', label: 'signal-to-noise separation' },
      { value: 'Higher', label: 'focus on high-intent prospects' },
    ],
    storySections: [
      {
        title: 'When intent signals stay hidden',
        body: 'Revenue teams often treat all pipeline accounts similarly because real engagement context is fragmented across documents, inboxes, and CRM notes. That slows prioritization and wastes outreach cycles.',
      },
      {
        title: 'Capturing behavior that indicates intent',
        body: 'Coneshare tracks repeated views, downloads, and revisit patterns across documents and dataroom content. Instead of relying on guesswork, teams can see where buying attention is actually concentrated.',
      },
      {
        title: 'Routing signals into daily workflows',
        body: 'Signals are delivered through Slack and webhooks so account owners, managers, and operations teams work from the same evidence. Prioritization can happen in real time, not at week-end review.',
      },
      {
        title: 'Operating with confidence',
        body: 'With consistent engagement visibility, teams spend less time debating pipeline quality and more time executing on opportunities that show clear momentum.',
      },
    ],
    keywords: ['document engagement visibility', 'proposal activity tracking', 'high-intent account signals'],
    relatedSlugs: ['team-awareness', 'deal-visibility'],
    selfHostedWhy: 'Sensitive engagement data remains in your environment, not in third-party multi-tenant analytics pipelines.',
    workflowSteps: [
      'Share proposals, decks, or dataroom content.',
      'Coneshare captures event-level engagement signals.',
      'Signals are routed to Slack/webhooks and internal tooling.',
      'Team prioritizes high-engagement accounts first.',
    ],
    proof: {
      src: '/screenshots/feat-analytics.png',
      alt: 'Engagement analytics view with document activity',
      caption: 'Page-level analytics and event activity provide better account prioritization.',
    },
    docsUrl: 'https://docs.coneshare.com/en/',
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Problem</h3>
        <p className="mb-4">{'Teams struggle to prioritize outreach when engagement intent is hidden across shared files.'}</p>
        <h3 className="text-xl font-semibold mb-4">Trigger → Action</h3>
        <p className="mb-4">{'Coneshare detects repeated document activity and routes the signal to Slack/webhooks so internal systems reflect real engagement quickly.'}</p>
        <h3 className="text-xl font-semibold mb-4">Outcome</h3>
        <p>{'Spend less time guessing and more time on active opportunities.'}</p>
      </div>
    )
  },
  {
    slug: 'team-awareness',
    name: 'Team Awareness',
    menuName: 'Team Awareness',
    description: 'Keep your sales team in the loop instantly when prospects open proposals or enter datarooms.',
    icon: Target,
    quote: "Before Coneshare, we sent PDFs into the void. Now, our sales team can focus on prospects who are actually engaged with our materials.",
    problem: 'Important buying signals are often trapped in one person’s inbox or discovered too late for coordinated action.',
    trigger: 'A prospect opens a proposal, revisits a deck, or enters a shared dataroom.',
    action: 'Coneshare automatically notifies account owners, managers, and support teams through shared channels.',
    outcome: 'The whole team stays aligned without manual status updates.',
    bestFor: 'Revenue and account teams',
    primarySignal: 'Proposal/dataroom access events',
    successMetric: 'Shorter internal handoff and response cycles',
    storyTags: ['Team coordination', 'Revenue teams', 'Alerts', 'Shared context', 'Global'],
    resultHighlights: [
      { value: 'Shared', label: 'visibility across account stakeholders' },
      { value: 'Shorter', label: 'handoff and response cycles' },
      { value: 'Fewer', label: 'missed engagement moments' },
    ],
    storySections: [
      {
        title: 'Signals trapped in silos',
        body: 'In many teams, prospect activity reaches one person first and everyone else learns too late. That creates uneven context and delays coordinated responses.',
      },
      {
        title: 'Broadcasting engagement to the right people',
        body: 'Coneshare automatically routes proposal and dataroom events to shared channels so account owners, managers, and supporting functions all receive the same signal.',
      },
      {
        title: 'Coordinating next steps without status churn',
        body: 'Because updates are event-driven, teams avoid manual check-ins and fragmented follow-up threads. Everyone can move with a common understanding of buyer activity.',
      },
      {
        title: 'From isolated updates to team execution',
        body: 'The motion shifts from individual awareness to collective action, improving internal alignment at exactly the moments where timing matters most.',
      },
    ],
    keywords: ['sales team alerts', 'proposal open notifications', 'team workflow automation'],
    relatedSlugs: ['engagement-visibility', 'timely-follow-ups'],
    selfHostedWhy: 'Internal deal activity can be shared across your teams while still remaining inside your infrastructure boundary.',
    workflowSteps: [
      'Sales shares proposal or dataroom link.',
      'Prospect activity event is generated instantly.',
      'Coneshare distributes alerts to team channels.',
      'Team executes next step with shared context.',
    ],
    proof: {
      src: '/screenshots/automation-rules.png',
      alt: 'Automation rules configured for team alerts',
      caption: 'Automation rules keep account teams aligned from the first engagement signal.',
    },
    docsUrl: 'https://docs.coneshare.com/en/',
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Problem</h3>
        <p className="mb-4">{'Buying signals are often isolated, slowing team response and reducing momentum.'}</p>
        <h3 className="text-xl font-semibold mb-4">Trigger → Action</h3>
        <p className="mb-4">{'Prospect engagement events automatically trigger shared alerts so everyone sees the same signal at the same time.'}</p>
        <h3 className="text-xl font-semibold mb-4">Outcome</h3>
        <p>{'Improve coordination and response speed without manual reporting loops.'}</p>
      </div>
    )
  },
  {
    slug: 'timely-follow-ups',
    name: 'Timely Follow-Ups',
    menuName: 'Timely Follow-Ups',
    description: 'Follow up when interest is highest by triggering workflows from document views and downloads.',
    icon: Clock3,
    quote: "We stopped guessing when to follow up. Coneshare gives us precise timing signals from real document activity.",
    problem: 'Follow-ups often happen too early or too late because teams rely on guesswork instead of engagement signals.',
    trigger: 'A prospect hits a meaningful event such as first open, repeat view, or download.',
    action: 'Coneshare triggers the follow-up workflow and routes it to the right destination instantly.',
    outcome: 'Outreach happens at peak interest, improving conversion likelihood.',
    bestFor: 'Outbound and closing reps',
    primarySignal: 'High-intent engagement event triggers',
    successMetric: 'Improved follow-up timing and reply rate',
    storyTags: ['Follow-up timing', 'Outbound', 'Automation', 'Revenue execution', 'Global'],
    resultHighlights: [
      { value: 'Faster', label: 'signal-to-outreach response' },
      { value: 'Better', label: 'follow-up timing precision' },
      { value: 'Stronger', label: 'reply and conversion potential' },
    ],
    storySections: [
      {
        title: 'The cost of guessing follow-up timing',
        body: 'Teams often follow up based on calendar reminders rather than live engagement, which leads to outreach that is either too early, too late, or disconnected from buyer context.',
      },
      {
        title: 'Defining high-intent trigger points',
        body: 'Coneshare lets teams map meaningful events such as first opens, repeated views, and downloads to follow-up workflows tailored to their sales process.',
      },
      {
        title: 'Automating the handoff into action',
        body: 'When triggers fire, alerts and downstream tasks are routed immediately to Slack and webhook destinations. Reps receive timing cues while buyer interest is still active.',
      },
      {
        title: 'Making timing a repeatable advantage',
        body: 'Instead of relying on rep memory or ad hoc reminders, teams run a consistent follow-up engine that improves responsiveness and reduces missed intent windows.',
      },
    ],
    keywords: ['timely follow-up automation', 'document event triggers', 'sales follow-up timing'],
    relatedSlugs: ['team-awareness', 'secure-fundraising'],
    selfHostedWhy: 'Follow-up automation can integrate with internal systems while preserving data sovereignty.',
    workflowSteps: [
      'Define event conditions for follow-up timing.',
      'Coneshare monitors document activity continuously.',
      'Matched events trigger alerts/tasks through Slack or webhooks.',
      'Rep follows up while intent is highest.',
    ],
    proof: {
      src: '/screenshots/automation-logs.png',
      alt: 'Automation delivery logs with retry and replay',
      caption: 'Delivery logs, retry, and replay keep follow-up automations dependable.',
    },
    docsUrl: 'https://docs.coneshare.com/en/',
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Problem</h3>
        <p className="mb-4">{'Without reliable engagement timing, teams miss high-intent follow-up windows.'}</p>
        <h3 className="text-xl font-semibold mb-4">Trigger → Action</h3>
        <p className="mb-4">{'Coneshare turns meaningful events into immediate workflow actions, reducing lag between signal and outreach.'}</p>
        <h3 className="text-xl font-semibold mb-4">Outcome</h3>
        <p>{'Better timing and stronger conversion performance from each follow-up attempt.'}</p>
      </div>
    )
  },
  {
    slug: 'deal-visibility',
    name: 'Deal Visibility',
    menuName: 'Deal Visibility',
    description: 'Understand how buyers explore your deal across datarooms and document interactions before every conversation.',
    icon: LineChart,
    quote: "Before each call, we know what the buyer actually reviewed and where they spent time.",
    problem: 'Deal conversations are weaker when teams lack clear visibility into buyer document behavior.',
    trigger: 'Buyers engage unevenly across dataroom folders, key files, and repeated document sections.',
    action: 'Coneshare captures these signals and shares them as pre-call context for the internal deal team.',
    outcome: 'Conversations become more relevant, evidence-based, and aligned with buyer interest.',
    bestFor: 'Dataroom and transaction teams',
    primarySignal: 'Buyer behavior across dataroom/file tree',
    successMetric: 'Higher quality deal conversations',
    storyTags: ['Deal execution', 'Datarooms', 'Transaction teams', 'Buyer behavior', 'Global'],
    resultHighlights: [
      { value: 'Deeper', label: 'pre-call buyer context' },
      { value: 'Smarter', label: 'deal conversation preparation' },
      { value: 'Higher', label: 'conversation quality and relevance' },
    ],
    storySections: [
      {
        title: 'Limited visibility before critical conversations',
        body: 'Deal teams often prepare for calls without knowing which materials buyers reviewed deeply versus skimmed. That makes discovery and objection handling less precise.',
      },
      {
        title: 'Tracking engagement across the deal room',
        body: 'Coneshare captures behavior across dataroom folders, key files, and repeated document sections, giving teams a clearer map of buyer attention.',
      },
      {
        title: 'Converting activity into call-ready context',
        body: 'Signals are surfaced internally before conversations so teams can tailor agenda, sequencing, and follow-up to what buyers actually explored.',
      },
      {
        title: 'Driving evidence-based deal execution',
        body: 'Preparation moves from assumption-driven to evidence-backed, improving discussion quality and helping teams maintain momentum across complex transactions.',
      },
    ],
    keywords: ['dataroom deal visibility', 'buyer behavior tracking', 'dataroom activity insights'],
    relatedSlugs: ['engagement-visibility', 'secure-fundraising'],
    selfHostedWhy: 'Deal activity telemetry remains private and controlled, which is critical for sensitive transactions.',
    workflowSteps: [
      'Buyer accesses shared dataroom and documents.',
      'Coneshare logs event-level engagement by file/activity.',
      'Signals are surfaced to internal teams before calls.',
      'Team adjusts conversation based on actual buyer behavior.',
    ],
    proof: {
      src: '/screenshots/feat-vdr-manage-perm.png',
      alt: 'Dataroom management and engagement context',
      caption: 'Dataroom activity and document interaction signals improve pre-call readiness.',
    },
    docsUrl: 'https://docs.coneshare.com/en/',
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Problem</h3>
        <p className="mb-4">{'Teams need better context before buyer calls than generic open-rate signals.'}</p>
        <h3 className="text-xl font-semibold mb-4">Trigger → Action</h3>
        <p className="mb-4">{'Coneshare captures dataroom and document activity and routes it to your team as actionable call preparation context.'}</p>
        <h3 className="text-xl font-semibold mb-4">Outcome</h3>
        <p>{'Drive smarter conversations and improve deal execution with evidence-backed context.'}</p>
      </div>
    )
  },
  {
    slug: 'secure-external-sharing',
    name: 'Secure External Sharing',
    seoTitle: 'Secure External Document Sharing (Self-Hosted) | Coneshare',
    seoDescription:
      'Share confidential legal and compliance files externally on your own server. Dynamic PDF watermarks, NDA gates, link expiry, and access tracking.',
    menuName: 'Secure External Sharing',
    description: 'Share sensitive documents externally with stronger access control, clearer visibility, and safer workflow governance.',
    icon: ShieldCheck,
    quote: 'We needed external sharing that stayed controlled without forcing a storage migration.',
    problem: 'Sensitive documents are often shared through plain links with limited visibility and inconsistent controls.',
    trigger: 'External stakeholders need access to confidential files across legal, procurement, or diligence workflows.',
    action: 'Coneshare applies secure link controls, tracks engagement context, and routes key sharing events to internal teams.',
    outcome: 'Teams reduce uncontrolled distribution risk and operate external sharing workflows with stronger confidence.',
    bestFor: 'Legal, security, and enterprise operations teams',
    primarySignal: 'Controlled-access events and external viewer activity',
    successMetric: 'Lower external sharing risk with stronger governance signals',
    storyTags: ['Security', 'External sharing', 'Governance', 'Legal ops', 'Enterprise'],
    resultHighlights: [
      { value: 'Stronger', label: 'external sharing control posture' },
      { value: 'Clearer', label: 'visibility into viewer activity' },
      { value: 'Safer', label: 'coordination on sensitive documents' },
    ],
    storySections: [
      {
        title: 'When external sharing outgrows plain links',
        body: 'As legal and enterprise workflows scale, teams need more than basic links. They need consistent controls, visibility, and operational handoff paths around sensitive documents.',
      },
      {
        title: 'Applying policy-oriented sharing controls',
        body: 'Coneshare adds controls such as passwords, expirations, verification requirements, and download restrictions so distribution policy can be enforced more consistently.',
      },
      {
        title: 'Adding visibility for safer decisions',
        body: 'Teams can review external engagement context and route meaningful events internally, improving response quality when sensitive files are accessed or revisited.',
      },
      {
        title: 'Operating with stronger governance signals',
        body: 'Instead of ad hoc sharing decisions, organizations get a repeatable external-sharing workflow that better aligns security and business execution needs.',
      },
    ],
    keywords: ['secure external sharing', 'controlled document access', 'enterprise document governance'],
    relatedSlugs: ['deal-visibility', 'engagement-visibility'],
    selfHostedWhy: 'External sharing workflows can run under your deployment model and infrastructure control requirements.',
    workflowSteps: [
      'Apply policy-oriented controls to external links.',
      'Share sensitive files through controlled distribution paths.',
      'Monitor external engagement context for governance decisions.',
      'Route critical events to legal, security, or operations teams.',
    ],
    proof: {
      src: '/screenshots/feat-sharing.png',
      alt: 'Secure sharing controls and external access workflow',
      caption: 'Controlled sharing settings reduce risk in sensitive external workflows.',
    },
    docsUrl: 'https://docs.coneshare.com/en/',
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Problem</h3>
        <p className="mb-4">{'Sensitive external sharing often relies on plain links that lack consistent controls and visibility.'}</p>
        <h3 className="text-xl font-semibold mb-4">Trigger → Action</h3>
        <p className="mb-4">{'Coneshare enforces stronger sharing controls and surfaces engagement context so internal teams can respond with better governance.'}</p>
        <h3 className="text-xl font-semibold mb-4">Outcome</h3>
        <p>{'Operate external document sharing with more control, visibility, and confidence.'}</p>
      </div>
    )
  },
  {
    slug: 'real-estate-diligence',
    name: 'Real Estate Due Diligence',
    seoTitle: 'Real Estate Virtual Data Room (Self-Hosted) | Coneshare',
    seoDescription:
      'Self-hosted real estate virtual data room for rent rolls, deeds, and property diligence. Dynamic PDF watermarks, NDA gates, and bidder page analytics.',
    menuName: 'Real Estate',
    description: 'Securely distribute property disclosures, rent rolls, and deeds to prospective buyers while tracking viewing behavior and page-level engagement.',
    icon: Landmark,
    quote: "Coneshare gives us modern VDR features with on-premise security. We can share highly sensitive tenancy rent rolls knowing exactly who viewed which page.",
    problem: 'Listing brokers struggle to safely distribute confidential property disclosures without risking leaks, and lack visibility on bidder interest.',
    trigger: 'A prospective buyer or broker views, downloads, or questions property records or buy-sell agreements.',
    action: 'Coneshare requires email verification for link access, tiles viewer-specific watermarks onto pages dynamically, and notifies the team of detailed viewing metrics.',
    outcome: 'Protect listing data from unauthorized leaks, trace distribution paths instantly, and prioritize high-intent bidders ahead of deadlines.',
    bestFor: 'Commercial real estate brokers, transaction teams, and listing agents',
    primarySignal: 'Dossier views, page-level reading times, and download actions',
    successMetric: 'Higher response rate and better negotiation leverage with top bidders',
    storyTags: ['Due diligence', 'Commercial listing', 'Real estate VDR', 'Watermark protection', 'Compliance'],
    resultHighlights: [
      { value: '100%', label: 'Traceability of shared PDF pages' },
      { value: '<2 min', label: 'Alert latency when buyer opens purchase draft' },
      { value: 'Zero', label: 'Emailed document Q&A clutter' },
    ],
    storySections: [
      {
        title: 'Safely distributing high-value property data',
        body: 'Due diligence in real estate transactions requires sharing massive folders of confidential files. Sending them via generic links exposes the seller to leaks, and brokers have no idea if a bidder has actually opened the package.',
      },
      {
        title: 'Watermarking and email gating on the fly',
        body: 'Coneshare secures every listing folder by requiring email verification. Dynamic watermarks embed the viewer\'s verified email and IP address on the fly across previews and downloads, deterring leaks of proprietary rent rolls.',
      },
      {
        title: 'Tracking buyer interest before the deadline',
        body: 'Instead of guessing which buyers are active, brokers get page-by-page viewing telemetry. Knowing a buyer spent an hour on structural inspection reports but bypassed tax records gives the broker key leverage during negotiation calls.',
      },
      {
        title: 'Centralizing buyer diligence Q&A',
        body: 'By allowing viewers to submit secure, document-bound questions directly on shared files, brokers eliminate scattered email chains and resolve disclosures directly inside the dataroom.',
      },
    ],
    keywords: ['real estate dataroom', 'real estate virtual data room', 'property due diligence sharing', 'deal room watermark tracking'],
    faqItems: [
      {
        question: 'Why use a self-hosted virtual data room for real estate due diligence?',
        answer:
          'Property deals involve sensitive rent rolls, leases, environmental reports, and appraisals. Self-hosting Coneshare keeps all records on your own server with unlimited brokers and bidders instead of paying per-deal or per-seat SaaS fees.',
      },
      {
        question: 'Can we share one property data room with multiple competing bidders safely?',
        answer:
          'Yes. Create separate share links for each bidder group with independent folder visibility, email verification, NDA gates, dynamic PDF watermarks, and isolated Q&A threads so bidders never see each other.',
      },
      {
        question: 'Do brokers need an IT team to deploy Coneshare?',
        answer:
          'No. Technical teams can self-host free with Docker Compose, or you can book our $299 one-time Done-For-You Setup or $199/mo Managed BYOC ongoing hosting.',
      },
    ],
    relatedSlugs: ['deal-visibility', 'timely-follow-ups'],
    selfHostedWhy: 'Confidential property, lease, and tenant records remain stored in your own secure cloud boundaries, satisfying strict client data privacy requirements.',
    workflowSteps: [
      'Create a dataroom for the property and import folders from Nextcloud or Google Drive.',
      'Enforce password protection, email verification, and dynamic viewer watermarking.',
      'Monitor bidder activity, page-level reading times, and video walkthrough views in real time.',
      'Respond to bidder inquiries directly using the integrated document Q&A board.',
    ],
    proof: {
      src: '/screenshots/feat-vdr-manage-perm.png',
      alt: 'Real Estate dataroom settings with document access control',
      caption: 'Broker controls visibility, downloads, and watermarks for every disclosure item.',
    },
    docsUrl: 'https://docs.coneshare.com/en/',
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Problem</h3>
        <p className="mb-4">{'Listing brokers struggle to safely distribute confidential property disclosures without risking leaks, and lack visibility on bidder interest.'}</p>
        <h3 className="text-xl font-semibold mb-4">Trigger → Action</h3>
        <p className="mb-4">{'Coneshare requires email verification for link access, tiles viewer-specific watermarks onto pages dynamically, and notifies the team of detailed viewing metrics.'}</p>
        <h3 className="text-xl font-semibold mb-4">Outcome</h3>
        <p>{'Protect listing data from unauthorized leaks, trace distribution paths instantly, and prioritize high-intent bidders ahead of deadlines.'}</p>
      </div>
    )
  },
  {
    slug: 'biotech-dataroom',
    name: 'Biotech & Pharma Data Rooms',
    seoTitle: 'Self-Hosted Biotech & Pharma Data Room | Coneshare',
    seoDescription:
      'Open-source, self-hosted virtual data room for biotech licensing, CRO reviews, and pharma diligence. Dynamic PDF watermarks, NDA gates, and zero seat fees.',
    menuName: 'Biotech & Pharma',
    description:
      'Share clinical study protocols, CMC packages, and licensing dossiers on your own servers with dynamic PDF watermarks, NDA gates, and isolated partner Q&A.',
    icon: FlaskConical,
    quote:
      'Licensing partners review hundreds of confidential preclinical and CMC documents. Keeping the data room on our own server with per-partner watermarks and isolated Q&A gives our team full control.',
    problem:
      'Biotech BD and R&D teams must share high-value IP, preclinical dossiers, and CMC documentation with pharma partners and CROs without exposing proprietary files to opaque third-party VDR clouds or per-page overage fees.',
    trigger:
      'Licensing partners, investors, or CRO reviewers open clinical protocols, regulatory packages, or patent folders inside a shared data room.',
    action:
      'Coneshare enforces NDA sign-off and email verification, burns viewer-specific dynamic watermarks into PDF previews and downloads, isolates Q&A per counterparty, and tracks page-by-page engagement.',
    outcome:
      'Protect core biotech IP under strict data residency policies, run parallel out-licensing diligence cleanly, and prioritize the most engaged pharma partners.',
    bestFor: 'Biotech business development, pharma licensing teams, CROs, and life-sciences investors',
    primarySignal: 'Partner diligence views, page-level reading duration, and link-scoped Q&A activity',
    successMetric: 'Faster partner diligence cycles with zero per-seat or per-page VDR fees',
    storyTags: ['Biotech BD', 'Pharma licensing', 'Clinical & CMC', 'Data residency', 'CRO diligence'],
    resultHighlights: [
      { value: 'Zero', label: 'per-seat or per-page VDR overage fees' },
      { value: '100%', label: 'files stored on your own server local disk' },
      { value: 'Isolated', label: 'Q&A threads per licensing counterparty' },
    ],
    storySections: [
      {
        title: 'Keeping licensing, CMC, and IP dossiers inside your infrastructure',
        body: 'Out-licensing and partnering deals require sharing preclinical data, CMC packages, clinical protocols, and patent filings across multiple external organizations. Coneshare runs on your own server local disk via Docker with zero third-party cloud lock-in, helping teams satisfy strict internal security and regional data residency policies.',
      },
      {
        title: 'Parallel partner diligence without duplicating folders',
        body: 'A single structured data room can serve multiple prospective pharma partners, CROs, and legal counsel simultaneously. Generate independent share links with per-folder visibility rules, email verification, and link-scoped Q&A threads so competing counterparties never see each other or access restricted sections before signing an NDA.',
      },
      {
        title: 'Server-burned dynamic PDF watermarks and NDA gates',
        body: 'Require NDA acceptance before sensitive folders unlock, disable downloads for view-only reviewers, or burn viewer-specific email, IP, and timestamp watermarks directly into downloaded PDFs on your server for full leak traceability.',
      },
      {
        title: 'Page-by-page partner insights and one-click version refresh',
        body: 'Track exactly which toxicology tables, clinical endpoints, or manufacturing sections a partner team spent time reviewing before your next licensing call. When source files update in Nextcloud, Google Drive, or Dropbox, pull the new version in one click while keeping active partner links intact.',
      },
    ],
    keywords: [
      'biotech virtual data room',
      'pharma due diligence data room',
      'life sciences virtual data room',
      'self hosted biotech data room',
      'open source virtual data room pharma',
      'clinical trial document sharing',
    ],
    faqItems: [
      {
        question: 'Why do biotech and pharma BD teams self-host their virtual data room?',
        answer:
          'Traditional life-sciences VDRs charge high per-deal or per-page fees and store sensitive IP on vendor clouds. Self-hosting Coneshare keeps licensing, clinical, and CMC files on your own server with unlimited team members and external reviewers.',
      },
      {
        question: 'Can multiple competing pharma partners review the same data room without seeing each other?',
        answer:
          'Yes. Coneshare lets you issue separate share links per counterparty with independent folder permissions, passwords, NDA sign-off gates, dynamic watermarks, and strictly isolated Q&A threads.',
      },
      {
        question: 'How quickly can a lean biotech team deploy Coneshare without dedicated DevOps?',
        answer:
          'Teams with an engineer can deploy the open-source edition free via Docker Compose in minutes. If you prefer turnkey delivery, our $299 one-time Done-For-You Setup gets your private instance live in 1 to 2 business days, and Managed BYOC ($199/mo or $1,999/yr) handles ongoing upgrades and backups.',
      },
    ],
    relatedSlugs: ['deal-visibility', 'secure-external-sharing'],
    selfHostedWhy:
      'Biotech IP, preclinical dossiers, and licensing documentation remain strictly on your own server or private cloud boundary, supporting internal GDPR and regional data residency policies with zero per-seat SaaS fees.',
    workflowSteps: [
      'Structure your licensing or CRO data room with hierarchical folder numbering.',
      'Import dossiers from Nextcloud, Google Drive, or Dropbox, or upload directly to local server storage.',
      'Issue separate NDA-gated, watermarked links for each prospective pharma partner.',
      'Review page-by-page diligence engagement and answer link-scoped Q&A threads from one dashboard.',
    ],
    proof: {
      src: '/screenshots/feat-vdr-viewer.png',
      alt: 'Biotech virtual data room folder hierarchy and secure document preview',
      caption:
        'Structured folders, hierarchical numbering, NDA gates, and isolated Q&A for biotech licensing and partner diligence.',
    },
    docsUrl: 'https://docs.coneshare.com/en/',
    content: (
      <div>
        <h3 className="text-xl font-semibold mb-4">Problem</h3>
        <p className="mb-4">
          {'Biotech BD and R&D teams need to share high-value IP, clinical protocols, and CMC dossiers externally without opaque per-page VDR fees or losing data residency.'}
        </p>
        <h3 className="text-xl font-semibold mb-4">Trigger → Action</h3>
        <p className="mb-4">
          {'Coneshare enforces NDA gates, server-burned dynamic PDF watermarks, isolated partner Q&A, and page-by-page engagement tracking on your own server.'}
        </p>
        <h3 className="text-xl font-semibold mb-4">Outcome</h3>
        <p>
          {'Run parallel licensing and CRO diligence cleanly with full data control and predictable zero-seat economics.'}
        </p>
      </div>
    ),
  },
];

export const integrations = [
  {
    slug: 'nextcloud',
    name: 'Nextcloud',
    menuName: 'Nextcloud',
    description: 'Use Nextcloud as part of your storage workflow while adding secure, trackable data room capabilities.',
  },
  {
    slug: 'google-drive',
    name: 'Google Drive',
    menuName: 'Google Drive',
    description: 'Add controlled sharing and engagement visibility to Google Drive document workflows.',
  },
  {
    slug: 'dropbox',
    name: 'Dropbox',
    menuName: 'Dropbox',
    description: 'Keep Dropbox in your workflow while adding secure distribution, tracking, and workflow automation.',
  },
];
