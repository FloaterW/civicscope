/** Keep the original source URL in the data. Add page navigation only in the viewer. */
export function trrebReportHref(source: string, page?: number): string | undefined {
  let url: URL;
  try { url = new URL(source); } catch { return; }
  if (url.protocol !== "https:" || !["trreb.ca", "www.trreb.ca", "public.trreb.ca"].includes(url.hostname)
      || url.port || url.username || url.password || !/\.pdf$/i.test(url.pathname)) return;
  if (page !== undefined) {
    if (!Number.isSafeInteger(page) || page < 1) return;
    url.hash = `page=${page}`;
  }
  return url.href;
}
