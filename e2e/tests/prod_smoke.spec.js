import fs from 'node:fs';
import { test, expect } from '@playwright/test';

/**
 * Build a minimal, spec-compliant single-page PDF 1.4 buffer with accurate xref
 * byte offsets so Poppler (pdftoppm/pdfinfo) and pypdf can render it cleanly.
 */
function buildMinimalPdf(text) {
  const escaped = text.replace(/\\/g, '\\\\').replace(/\(/g, '\\(').replace(/\)/g, '\\)');
  const streamContent = `BT\n/F1 18 Tf\n72 720 Td\n(${escaped}) Tj\nET\n`;
  const streamLen = Buffer.byteLength(streamContent, 'utf8');

  const objects = [
    '1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n',
    '2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n',
    '3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n',
    '4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n',
    `5 0 obj\n<< /Length ${streamLen} >>\nstream\n${streamContent}endstream\nendobj\n`,
  ];

  const header = '%PDF-1.4\n';
  const chunks = [Buffer.from(header, 'utf8')];
  const offsets = [0];
  let offset = chunks[0].length;

  for (const obj of objects) {
    offsets.push(offset);
    const buf = Buffer.from(obj, 'utf8');
    chunks.push(buf);
    offset += buf.length;
  }

  const xrefOffset = offset;
  const xrefLines = [`xref\n0 ${objects.length + 1}\n`, '0000000000 65535 f \n'];
  for (let i = 1; i <= objects.length; i += 1) {
    xrefLines.push(`${String(offsets[i]).padStart(10, '0')} 00000 n \n`);
  }
  const trailer = `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`;
  chunks.push(Buffer.from(xrefLines.join('') + trailer, 'utf8'));

  return Buffer.concat(chunks);
}

test.describe('Production Core Smoke', () => {
  test('should upload Chinese PDF, render preview via Poppler, view public link, and download without encoding errors', async ({ page, browser }) => {
    const pageErrors = [];
    const failedAssets = [];

    const attachGuards = (targetPage, label) => {
      targetPage.on('pageerror', (err) => {
        pageErrors.push(`[${label}] ${err.message}`);
      });
      targetPage.on('response', (res) => {
        const url = res.url();
        if (url.includes('/assets/') && res.status() >= 400) {
          failedAssets.push(`[${label}] ${res.status()} ${url}`);
        }
      });
    };

    attachGuards(page, 'owner');

    const timestamp = Date.now();
    const pdfName = `生产测试报告-${timestamp}.pdf`;
    const linkName = `Prod-Smoke-${timestamp}`;
    const pdfBuffer = buildMinimalPdf(`Coneshare Prod Smoke ${timestamp}`);

    // 1. Open authenticated documents library (verifies SPA production bundle + API)
    await page.goto('/documents');
    await expect(page.getByRole('heading', { level: 1, name: /documents/i })).toBeVisible({ timeout: 15000 });

    // 2. Upload real PDF with Chinese / non-ASCII filename (Nginx -> Gunicorn -> core-serv)
    const fileInput = page.locator('input[type="file"]:not([webkitdirectory])').first();
    await fileInput.setInputFiles({
      name: pdfName,
      mimeType: 'application/pdf',
      buffer: pdfBuffer,
    });

    const uploadedDocBtn = page.getByRole('button', { name: pdfName, exact: true });
    await expect(uploadedDocBtn).toBeVisible({ timeout: 30000 });
    await uploadedDocBtn.click();

    // 3. Wait for document detail page and processing completion, then create a public share link
    await expect(page).toHaveURL(/.*\/documents\/.+/);
    const getLinkBtn = page.getByRole('button', { name: /get link|create link/i });
    await expect(getLinkBtn).toBeEnabled({ timeout: 30000 });
    await getLinkBtn.click();

    await expect(page.getByText(/create new link/i)).toBeVisible();
    await page.getByLabel(/name link/i).fill(linkName);
    // Enable watermark so preview exercises Pillow + Noto CJK fonts and download
    // streams through Django/Gunicorn (verifying RFC 6266 Content-Disposition).
    await page.locator('#enable-watermark').click();
    const watermarkInput = page.locator('#watermark-text');
    await expect(watermarkInput).toBeVisible();
    await watermarkInput.fill('CONESHARE-PROD-SMOKE');
    await page.getByRole('button', { name: /save changes/i }).click();
    await expect(page.getByText(/link created successfully/i)).toBeVisible({ timeout: 15000 });

    const linkRow = page.getByRole('row', { name: new RegExp(linkName) });
    await expect(linkRow).toBeVisible({ timeout: 15000 });
    const shareLinkUrl = await linkRow.locator('[title*="/view/"]').first().getAttribute('title');
    expect(shareLinkUrl).toContain('/view/');

    // 4. Open public share link in clean incognito context (verifies lazy viewer chunks + Poppler rendering)
    const guestContext = await browser.newContext({ storageState: { cookies: [], origins: [] } });
    const guestPage = await guestContext.newPage();
    attachGuards(guestPage, 'guest');

    await guestPage.goto(shareLinkUrl);

    const renderedPageImg = guestPage.locator('img[alt="Page 1"]');
    await expect(renderedPageImg).toBeVisible({ timeout: 45000 });
    await expect.poll(
      async () => renderedPageImg.evaluate((img) => img.complete && img.naturalWidth > 0),
      { timeout: 15000, message: 'Expected rendered PDF Page 1 image to finish loading with non-zero width' }
    ).toBe(true);

    // 5. Download non-ASCII Chinese PDF through public share link (verifies Gunicorn RFC 6266 Content-Disposition)
    await guestPage.mouse.move(400, 400);
    const downloadBtn = guestPage.getByTitle(/download file/i);
    await expect(downloadBtn).toBeVisible({ timeout: 10000 });

    const downloadPromise = guestPage.waitForEvent('download');
    await downloadBtn.click();
    const download = await downloadPromise;

    expect(await download.failure()).toBeNull();
    expect(download.suggestedFilename()).toContain('生产测试报告');
    expect(download.suggestedFilename()).toMatch(/\.pdf$/i);

    const downloadedPath = await download.path();
    expect(downloadedPath).toBeTruthy();
    const downloadedBytes = fs.readFileSync(downloadedPath);
    expect(downloadedBytes.subarray(0, 5).toString('utf8')).toBe('%PDF-');

    await guestContext.close();

    // 6. Verify no uncaught JS errors or missing Vite production asset chunks occurred
    expect(pageErrors).toEqual([]);
    expect(failedAssets).toEqual([]);
  });
});
